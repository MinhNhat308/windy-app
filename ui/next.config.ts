import type { NextConfig } from "next";
import path from "path";

// When WINDY_STATIC=1 we build a fully static bundle (output:"export") that
// the FastAPI server hosts from ui/out — no Node needed on the end-user
// machine, everything served from the single self-contained .exe.
// In normal dev we keep the /api rewrite so `next dev` proxies to the API.
const isStatic = process.env.WINDY_STATIC === "1";

const nextConfig: NextConfig = {
  outputFileTracingRoot: path.join(__dirname),
  ...(isStatic
    ? {
        output: "export" as const,
        images: { unoptimized: true },
      }
    : {
        async rewrites() {
          return [
            {
              source: "/api/:path*",
              destination: "http://127.0.0.1:8787/api/:path*",
            },
          ];
        },
      }),
};

export default nextConfig;
