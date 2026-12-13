"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";

/**
 * Провайдеры приложения.
 *
 * next-themes (ThemeProvider) удалён: приложение использует только
 * светлую тему, а next-themes при тёмной теме ОС/браузера вешал на <html>
 * class="dark" и style="color-scheme: dark", из-за чего браузер менял
 * дефолтные цвета и текст на белых карточках становился бледным.
 * useTheme в коде нигде не использовался — удаление безопасно.
 */
export function Providers({ children }: { children: React.ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: { queries: { refetchOnWindowFocus: false, staleTime: 30_000, retry: 1 } },
      }),
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
