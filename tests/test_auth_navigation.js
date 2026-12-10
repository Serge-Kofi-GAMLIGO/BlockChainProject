"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const { destinationFor } = require("../auth-navigation.js");

const adminDestinations = [
  "/admin",
  "/admin/blockchain",
  "/admin/transactions",
  "/admin/mempool",
  "/admin/validation",
  "/admin/nodes",
  "/admin/users",
];

test("administrators return to each requested admin page", () => {
  for (const destination of adminDestinations) {
    assert.equal(destinationFor({ role: "admin" }, destination), destination);
  }
});

test("ordinary users are redirected away from every admin page", () => {
  for (const destination of adminDestinations) {
    assert.equal(destinationFor({ role: "user" }, destination), "/user");
  }
});

test("external and malformed destinations are rejected", () => {
  for (const destination of [
    "https://evil.example",
    "//evil.example",
    "javascript:alert(1)",
    "/\\evil.example",
    "/admin/../user",
    "/admin?next=https://evil.example",
  ]) {
    assert.equal(destinationFor({ role: "admin" }, destination), "/admin");
  }
});
