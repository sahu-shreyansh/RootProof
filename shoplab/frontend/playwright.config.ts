import { defineConfig } from "@playwright/test";

// Runs against the running stack: `make up`, then `make e2e`.
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  workers: 4,
  reporter: "list",
  projects: [
    { name: "shop", testIgnore: ["payment.spec.ts", "bugs.spec.ts"] },
    // The payment mode is shared by the whole shop, so these run last and one at a time.
    { name: "payment", testMatch: "payment.spec.ts", dependencies: ["shop"], fullyParallel: false },
    // Flags are shared too.
    { name: "flags", testMatch: "bugs.spec.ts", dependencies: ["payment"], fullyParallel: false },
  ],
  use: {
    baseURL: process.env.BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
  },
});
