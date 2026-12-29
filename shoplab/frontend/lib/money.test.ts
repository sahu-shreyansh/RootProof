import assert from "node:assert/strict";
import { test } from "node:test";

import { formatPaise } from "./money.ts";

test("whole rupees have no decimals", () => {
  assert.equal(formatPaise(44900), "₹449");
  assert.equal(formatPaise(0), "₹0");
});

test("paise are kept when there are any", () => {
  assert.equal(formatPaise(40410), "₹404.10");
  assert.equal(formatPaise(5), "₹0.05");
});

test("large amounts use Indian digit grouping", () => {
  assert.equal(formatPaise(12345600), "₹1,23,456");
});
