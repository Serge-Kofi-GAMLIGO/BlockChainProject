const assert = require("node:assert/strict");
const test = require("node:test");
const { destinationFor } = require("../auth-navigation.js");

test("authenticated users and administrators get role-appropriate defaults", () => {
  assert.equal(destinationFor({ role: "user" }, null), "/user");
  assert.equal(destinationFor({ role: "admin" }, null), "/admin");
});

test("valid next paths are honored only when the role allows them", () => {
  assert.equal(destinationFor({ role: "admin" }, "/explorer"), "/explorer");
  assert.equal(destinationFor({ role: "user" }, "/admin"), "/user");
  assert.equal(destinationFor({ role: "admin" }, "/admin"), "/admin");
});

test("external and non-canonical next paths are rejected", () => {
  for (const requested of ["https://example.test", "//example.test", "/admin?x=1", "/../admin"]) {
    assert.equal(destinationFor({ role: "admin" }, requested), "/admin");
  }
});
