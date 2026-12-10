"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const scriptPath = require.resolve("../admin-transactions.js");

function makeElement() {
  const listeners = new Map();
  return {
    classList: { add() {} },
    dataset: {},
    disabled: false,
    hidden: false,
    rows: [],
    textContent: "",
    value: "",
    get childElementCount() {
      return this.rows.length;
    },
    addEventListener(type, listener) {
      listeners.set(type, listener);
    },
    insertRow() {
      const row = { cells: [] };
      this.rows.push(row);
      return row;
    },
    querySelector() {
      return null;
    },
    replaceChildren() {
      this.rows = [];
    },
    listener(type) {
      return listeners.get(type);
    },
  };
}

test("transaction counter accumulates rows across cursor pages", async (context) => {
  const elements = new Map([
    ["#admin-transaction-rows", makeElement()],
    ["#admin-load-more", makeElement()],
    ["#admin-search-results", makeElement()],
    ["#admin-refresh", makeElement()],
    ["#admin-transaction-search", makeElement()],
    ["#admin-clear-search", makeElement()],
    ["#transaction-query", makeElement()],
    ["#admin-transaction-count", makeElement()],
  ]);
  const previousDocument = globalThis.document;
  const previousWindow = globalThis.window;
  let pageNumber = 0;
  globalThis.document = {
    querySelector(selector) {
      const element = elements.get(selector);
      assert.ok(element, `Unexpected selector: ${selector}`);
      return element;
    },
  };
  globalThis.window = {
    StrateAdmin: {
      addCell(row, value) {
        const cell = { classList: { add() {} }, dataset: {}, textContent: String(value) };
        row.cells.push(cell);
        return cell;
      },
      addLinkCell() {},
      formatDateTime: () => "date",
      formatHash: (value) => value,
      async json(path) {
        if (path === "/api/explorer/summary") return { transaction_count: 30 };
        if (path === "/api/state") {
          return {
            pending_count: 2,
            mempool: [
              {
                operation: "transfer",
                sender: "pending-sender",
                receiver: "pending-receiver",
                amount: "3.00",
                currency: "EUR",
              },
              {
                operation: "faucet",
                sender: "faucet-wallet",
                receiver: "faucet-wallet",
                amount: "100.00",
                currency: "EUR",
              },
            ],
          };
        }
        pageNumber += 1;
        const count = pageNumber === 1 ? 25 : 5;
        return {
          transactions: Array.from({ length: count }, (_, index) => ({
            block_index: 1,
            timestamp: 1,
            transaction: { amount: 1, currency: "EUR", operation: "payment" },
            txid: `transaction-${pageNumber}-${index}`,
          })),
          next_cursor: pageNumber === 1 ? "1:0" : null,
        };
      },
      requireArray(payload, key) {
        assert.ok(Array.isArray(payload[key]));
        return payload[key];
      },
      run(loader) {
        globalThis.initialTransactionLoad = loader();
        return globalThis.initialTransactionLoad;
      },
      showEmptyRow() {},
      showMessage() {},
    },
  };

  context.after(() => {
    delete require.cache[scriptPath];
    if (previousDocument === undefined) delete globalThis.document;
    else globalThis.document = previousDocument;
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
    delete globalThis.initialTransactionLoad;
  });

  require(scriptPath);
  await globalThis.initialTransactionLoad;
  assert.equal(elements.get("#admin-transaction-rows").rows.length, 27);
  assert.equal(
    elements.get("#admin-transaction-rows").rows[0].cells[0].textContent,
    "—"
  );
  assert.equal(
    elements.get("#admin-transaction-rows").rows[0].cells[5].textContent,
    "En attente"
  );
  assert.equal(
    elements.get("#admin-transaction-rows").rows[0].cells[6].textContent,
    "—"
  );
  assert.equal(
    elements.get("#admin-transaction-rows").rows[0].cells[7].textContent,
    "—"
  );
  assert.equal(
    elements.get("#admin-transaction-count").textContent,
    "2 en attente · 25 confirmée(s) affichée(s) sur 30"
  );

  await elements.get("#admin-load-more").listener("click")({
    currentTarget: elements.get("#admin-load-more"),
  });
  assert.equal(elements.get("#admin-transaction-rows").rows.length, 32);
  assert.equal(
    elements.get("#admin-transaction-count").textContent,
    "2 en attente · 30 confirmée(s) affichée(s) sur 30"
  );
});
