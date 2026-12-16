import type { NextConfig } from "next";

const config: NextConfig = {
  allowedDevOrigins: ["127.0.0.1", "localhost", "10.0.15.34", "smeta.local"],
  experimental: {
    // Лимит тела запроса для прокси к FastAPI — до 100 МБ (большие .gge/.gsfx).
    // Без этой настройки Next.js читает только первые 10 МБ и рвёт соединение
    // (socket hang up / ECONNRESET) при загрузке смет.
    proxyClientMaxBodySize: "100mb",
  },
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

