import type { NextConfig } from "next";

// The browser talks to the Carotte API (FastAPI) through this app, so there is one origin
// and no CORS in production. CAROTTE_API points at the API server (default: local).
const api = process.env.CAROTTE_API ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  output: "standalone",
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${api}/api/:path*` }];
  },
};

export default nextConfig;
