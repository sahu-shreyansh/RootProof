import type { NextConfig } from "next";

// Read when the app is built, because Next fixes rewrites at that point.
const API_URL = process.env.API_URL ?? "http://api:8000";

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  // The session is an HttpOnly cookie, so the browser must see the API on this origin.
  rewrites: async () => [{ source: "/api/:path*", destination: `${API_URL}/:path*` }],
};

export default config;
