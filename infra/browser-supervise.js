// What runs in a test run's two containers.
//
//   supervise.js server                         the Playwright server, on port 3005
//   supervise.js relay <port>=<host>:<port> ... forwards TCP to targets fixed at start
//
// The server answers only at a path that is a secret, new for every run. It comes as the first
// line of input, so it is on no command line, and it is taken out of what the server prints.
//
// Either ends when its input closes, which happens when whoever started it is gone, and after
// ten minutes whatever happens.
"use strict";
const net = require("node:net");
const { spawn } = require("node:child_process");
const { createInterface } = require("node:readline");

const LIFETIME_MS = 10 * 60 * 1000;
const end = () => process.exit(0);
process.stdin.on("end", end).on("close", end).on("error", end);
setTimeout(end, LIFETIME_MS);

const [role, ...routes] = process.argv.slice(2);

function serve(secret) {
  if (!/^[0-9a-f]{32}$/.test(secret)) process.exit(2);
  const cli = "/opt/rootproof/node_modules/playwright/cli.js";
  const args = [cli, "run-server", "--port", "3005", "--host", "0.0.0.0", "--path", `/${secret}`];
  const server = spawn(process.execPath, args, { stdio: ["ignore", "pipe", "pipe"] });
  for (const output of [server.stdout, server.stderr]) {
    // Whole lines, so that the secret is never split between two pieces.
    createInterface({ input: output }).on("line", (line) => {
      console.log(line.split(secret).join("<secret>"));
    });
  }
  server.on("exit", () => process.exit(1));
}

if (role === "server") {
  createInterface({ input: process.stdin }).once("line", serve);
} else if (role === "relay") {
  const listening = routes.map((route) => {
    const [, listen, host, port] = /^(\d+)=([^:]+):(\d+)$/.exec(route);
    const server = net.createServer((incoming) => {
      const onward = net.connect(Number(port), host);
      incoming.on("error", () => onward.destroy());
      onward.on("error", () => incoming.destroy());
      incoming.pipe(onward).pipe(incoming);
    });
    return new Promise((resolve) => server.listen(Number(listen), "0.0.0.0", resolve));
  });
  Promise.all(listening).then(() => console.log("ready"));
  process.stdin.resume();
} else {
  process.exit(2);
}
