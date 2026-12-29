import assert from "node:assert/strict";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";

test("a failed flag read raises one neutral error", async (t) => {
  let answer = { status: 500, body: "" };
  const server = createServer((_, response) => response.writeHead(answer.status).end(answer.body));
  await new Promise<void>((ready) => server.listen(0, "127.0.0.1", ready));
  const stop = () => {
    server.closeAllConnections();
    server.close();
  };
  t.after(stop); // also when an assertion fails, so that the run can end
  process.env.FLAGS_URL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  const { isOn } = await import("../lib/flags.ts");

  const neutral = (error: Error) =>
    error.message === "configuration service unavailable" && error.cause === undefined;
  for (const [status, body] of [
    [500, ""],
    [200, "not json"],
    [200, "{}"],
  ] as const) {
    answer = { status, body };
    await assert.rejects(isOn("B999"), neutral);
  }
  answer = { status: 200, body: '{"enabled": true}' };
  assert.equal(await isOn("B999"), true);

  stop();
  await assert.rejects(isOn("B999"), neutral);
});
