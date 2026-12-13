import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  allowedDevOrigins: ["localhost", "127.0.0.1"],
  turbopack: {
    root: __dirname,
  },
  env: {
    RESTART_TRIGGER: "2"
  },
  devIndicators: false
};

export default nextConfig;
