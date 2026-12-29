// Every flag read in the frontend has one fixed shape, so that a script can strip the branch.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

import ts from "typescript";

const ROOT = join(import.meta.dirname, "..");

/** Fail unless every `isOn` in `source` is the whole condition of a plain if/else. */
function check(source: string, file: string) {
  const tree = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);

  function visit(node: ts.Node) {
    if (ts.isImportSpecifier(node) && node.propertyName?.getText() === "isOn") {
      assert.fail(`${file}: isOn is imported under another name`);
    }
    if (ts.isIdentifier(node) && node.text === "isOn" && !ts.isImportSpecifier(node.parent)) {
      const call = node.parent;
      assert.ok(ts.isCallExpression(call) && call.expression === node, `${file}: not a call`);
      const [id, ...rest] = call.arguments;
      assert.ok(id && ts.isStringLiteral(id) && rest.length === 0, `${file}: not a plain ID`);
      const condition = ts.isAwaitExpression(call.parent) ? call.parent : call;
      const branch = condition.parent;
      assert.ok(
        ts.isIfStatement(branch) && branch.expression === condition,
        `${file}: the flag read is not the whole condition of an if`,
      );
      assert.ok(!ts.isIfStatement(branch.parent), `${file}: a flag read in an else if`);
      assert.ok(ts.isBlock(branch.thenStatement), `${file}: no block`);
      assert.ok(branch.elseStatement && ts.isBlock(branch.elseStatement), `${file}: no else block`);
    }
    ts.forEachChild(node, visit);
  }

  visit(tree);
}

test("every flag read is a plain if/else", () => {
  for (const folder of ["app", "components", "lib"]) {
    for (const name of readdirSync(join(ROOT, folder), { recursive: true, encoding: "utf8" })) {
      const file = join(folder, name);
      if (!/\.tsx?$/.test(file) || file === join("lib", "flags.ts")) continue;
      check(readFileSync(join(ROOT, file), "utf8"), file);
    }
  }
});

test("other shapes are refused", () => {
  for (const source of [
    'const x = (await isOn("B999")) ? 1 : 2;',
    'if (await isOn("B999")) { x(); }',
    'if (!(await isOn("B999"))) { x(); } else { y(); }',
    'if ((await isOn("B999")) && z) { x(); } else { y(); }',
    'if (z) {} else if (await isOn("B999")) { x(); } else { y(); }',
    'if (await isOn("B999")) { x(); } else if (z) { y(); }',
    "if (await isOn(name)) { x(); } else { y(); }",
    'import { isOn as on } from "@/lib/flags";',
  ]) {
    assert.throws(() => check(source, "sample.tsx"), assert.AssertionError, source);
  }
  check('if (await isOn("B999")) { x(); } else { y(); }', "sample.tsx");
});
