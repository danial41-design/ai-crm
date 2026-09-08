import type { NextConfig } from "next";

/* # LOCAL_DEV — basePath removed for localhost:3000 */
const nextConfig: NextConfig = {
  output: "standalone",
  reactStrictMode: true,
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
