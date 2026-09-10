import type { NextConfig } from "next";

/* # LOCAL_DEV — basePath removed for localhost:3000 */
const nextConfig: NextConfig = {
  output: "standalone",
  reactStrictMode: true,
  // The desktop browser uses 127.0.0.1 while the dev server advertises
  // localhost. Explicitly allowing both prevents Next from blocking dev
  // resources during hydration and leaving controls without event handlers.
  allowedDevOrigins: ["127.0.0.1", "localhost"],
  // Local development must always render the mounted source. Without this,
  // Chromium can reuse an older App Router/RSC response after a container
  // restart and show a previous workspace implementation.
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          {
            key: "Cache-Control",
            value: "no-store, no-cache, must-revalidate, max-age=0",
          },
        ],
      },
    ];
  },
  // Docker Desktop's bind-mounted filesystem makes webpack's persistent pack
  // cache both slow and memory-hungry (it was failing with ENOMEM). In local
  // development the source is mounted, so a small in-memory/no cache build is
  // more reliable than repeatedly compacting a gigabyte of cache files.
  webpack: (config, { dev }) => {
    if (dev) config.cache = false;
    return config;
  },
};

export default nextConfig;
