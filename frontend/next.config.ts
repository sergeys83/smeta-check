import type { NextConfig } from "next";

const config: NextConfig = {
  allowedDevOrigins: ["127.0.0.1", "localhost", "10.0.15.*", "192.168.*.*", "smeta.local"],
  typescript: {
    ignoreBuildErrors: true,
  },
  experimental: {
	proxyClientMaxBodySize: "1024mb",
    proxyTimeout: 600_000,
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000"}/api/:path*`,
      },
    ];
  },
};

export default config;

