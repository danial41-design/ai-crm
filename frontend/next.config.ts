import type { NextConfig } from "next";

/* # LOCAL_DEV — basePath removed for localhost:3000 */
const nextConfig: NextConfig = {
  output: "standalone",
  reactStrictMode: true,
  allowedDevOrigins: ["127.0.0.1", "localhost"],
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
  turbopack: {},
  // Docker Desktop's bind-mounted filesystem makes webpack's persistent pack
  // cache both slow and memory-hungry (it was failing with ENOMEM). In local
  // development the source is mounted, so a small in-memory/no cache build is
  // more reliable than repeatedly compacting a gigabyte of cache files.
  //
  // Guarded on `dev` and therefore never reached by a production build, which is
  // why handing that build to Turbopack changes nothing.
  webpack: (config, { dev }) => {
    if (dev) config.cache = false;
    return config;
  },
};

export default nextConfig;
