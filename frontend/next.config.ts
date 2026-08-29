import type { NextConfig } from "next";

/* # ZAKAZ_SUBPATH_DEPLOYMENT_V1 */
const nextConfig: NextConfig = {
  output: "standalone",
  reactStrictMode: true,
  basePath: "/zakaz",
};

export default nextConfig;
