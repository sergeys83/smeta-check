import type { NextConfig } from "next";

const config: NextConfig = {
  // Проксирование API-запросов к FastAPI-бэкенду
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
