import assert from "node:assert/strict";
import { test } from "node:test";

import { safeNextPath } from "./next-path.ts";

test("paths on this site are kept", () => {
  assert.equal(safeNextPath("/products/p_mug"), "/products/p_mug");
  assert.equal(safeNextPath("/?q=mug"), "/?q=mug");
});

test("anything else goes to the home page", () => {
  for (const next of [
    null,
    "",
    "cart",
    "https://evil.test/",
    "//evil.test",
    "/\\evil.test",
    "/\t/evil.test",
    "javascript:alert(1)",
  ]) {
    assert.equal(safeNextPath(next), "/", String(next));
  }
});
