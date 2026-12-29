import type { Metadata } from "next";
import { Geist } from "next/font/google";
import "./globals.css";
import { Providers } from "./providers";
import { AuthProvider } from "@/components/AuthProvider";

const geist = Geist({ variable: "--font-geist-sans", subsets: ["latin", "cyrillic"] });

export const metadata: Metadata = {
  title: "СметаЭксперт — комплексная проверка сметной документации",
  description: "Пакетная загрузка GGE/GSFX/XML, движок проверок по XSD-схемам Минстроя и перекрёстным правилам",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ru" suppressHydrationWarning>
      <body className={`${geist.variable} antialiased bg-slate-50 text-slate-900`}>
        <Providers>
          <AuthProvider>{children}</AuthProvider>
        </Providers>
      </body>
    </html>
  );
}
