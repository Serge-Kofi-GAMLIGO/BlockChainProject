"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const scriptPath = require.resolve("../admin-validation.js");

function makeElement() {
  const listeners = new Map();
  return {
    children: [],
    dataset: {},
    textContent: "",
    addEventListener(type, listener) {
      listeners.set(type, listener);
    },
    append(...children) {
      this.children.push(...children);
    },
    replaceChildren(...children) {
      this.children = children;
    },
  };
}

test("reported validation errors override a contradictory valid flag", async (context) => {
  const elements = new Map([
    ["#admin-refresh", makeElement()],
    ["#admin-validation-details", makeElement()],
    ["#admin-validation-kpi", makeElement()],
    ["#admin-checked-block-count", makeElement()],
    ["#admin-validation-error-count", makeElement()],
    ["#admin-validation-state", makeElement()],
    ["#admin-validation-errors", makeElement()],
  ]);
  const previousDocument = globalThis.document;
  const previousWindow = globalThis.window;
  globalThis.document = {
    querySelector(selector) {
      const element = elements.get(selector);
      assert.ok(element, `Unexpected selector: ${selector}`);
      return element;
    },
    createElement() {
      return { textContent: "" };
    },
  };
  globalThis.window = {
    StrateAdmin: {
      async json(path) {
        return path === "/api/explorer/summary"
          ? { block_count: 2, difficulty: 1 }
          : {
            difficulty: 1,
            errors: ["Hash invalide."],
            pending_count: 0,
            total_work: 2,
            valid: true,
          };
      },
      requireArray(payload, key) {
        assert.ok(Array.isArray(payload[key]));
        return payload[key];
      },
      run(loader) {
        globalThis.initialValidationLoad = loader();
        return globalThis.initialValidationLoad;
      },
      showMessage() {},
    },
  };

  context.after(() => {
    delete require.cache[scriptPath];
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
    delete globalThis.initialValidationLoad;
  });

  require(scriptPath);
  await globalThis.initialValidationLoad;
  assert.equal(elements.get("#admin-validation-kpi").textContent, "Invalide");
  assert.equal(elements.get("#admin-validation-kpi").dataset.state, "error");
  assert.equal(elements.get("#admin-validation-state").dataset.state, "error");
  assert.equal(elements.get("#admin-validation-error-count").textContent, "1");
});
