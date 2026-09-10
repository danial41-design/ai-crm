import type { NextConfig } from "next";

/* # LOCAL_DEV — basePath removed for localhost:3000 */
const nextConfig: NextConfig = {
  output: "standalone",
  reactStrictMode: true,
  // Two bundlers on purpose, because the two commands use different ones:
  //
  //   `npm run dev`   -> `next dev --webpack`  (the `webpack` hook below applies)
  //   `npm run build` -> Turbopack, the Next 16 default
  //
  // Next refuses to start a Turbopack build when a `webpack` config is present
  // and no `turbopack` config is, on the assumption that the webpack settings
  // were meant to apply and would be silently dropped. Here they genuinely are
  // dev-only, so an empty object is the whole answer: it says the Turbopack
  // build is deliberate. Without it `next build` fails outright — which also
  // breaks the `builder` stage of the frontend Dockerfile.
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
