import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypeScript from "eslint-config-next/typescript";

export default defineConfig([
  ...nextVitals,
  ...nextTypeScript,
  globalIgnores([".next/**", "node_modules/**", "next-env.d.ts"]),
  {
    // The landing composites pre-built, exactly-sized WebP layers with baked
    // alpha. next/image would re-encode them through a runtime optimizer the
    // standalone image does not ship, for no gain — plain <img> is correct here.
    files: ["src/components/landing/**/*.tsx"],
    rules: { "@next/next/no-img-element": "off" },
  },
]);
