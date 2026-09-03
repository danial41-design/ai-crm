import type { NextConfig } from "next";

/* # LOCAL_DEV — basePath removed for localhost:3000 */
const nextConfig: NextConfig = {
  output: "standalone",
  reactStrictMode: true,
};

export default nextConfig;
