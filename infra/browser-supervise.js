// What runs in a test run's two containers.
//
//   supervise.js server                         the Playwright server, on port 3005
//   supervise.js relay <port>=<host>:<port> ... forwards TCP to targets fixed at start
//
// Either ends when its input closes, which happens when whoever started it is gone, and after
// ten minutes whatever happens.
"use strict";
const net = require("node:net");
const { spawn } = require("node:child_process");

const LIFETIME_MS = 10 * 60 * 1000;
const end = () => process.exit(0);
process.stdin.on("end", end).on("close", end).on("error", end).resume();
setTimeout(end, LIFETIME_MS);

const [role, ...routes] = process.argv.slice(2);

if (role === "server") {
  const cli = "/opt/rootproof/node_modules/playwright/cli.js";
  const args = [cli, "run-server", "--port", "3005", "--host", "0.0.0.0"];
  const server = spawn(process.execPath, args, { stdio: ["ignore", "inherit", "inherit"] });
  server.on("exit", () => process.exit(1));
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
} else {
  process.exit(2);
}
