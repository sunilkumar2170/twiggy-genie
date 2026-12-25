import type { NextConfig } from "next";
const config: NextConfig = {
  outputFileTracingRoot: process.cwd(),
  distDir: process.env.TWIGGY_VERIFY === "1" ? ".next-verify" : ".next",
  poweredByHeader: false,
};
export default config;
