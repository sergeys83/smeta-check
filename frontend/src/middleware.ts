/**
 * Edge-middleware: только UX-редиректы, реальная проверка прав — на бэкенде.
 *
 * Сайт доступен без входа: анонимному посетителю бэкенд выдаёт гостевую
 * сессию (POST /api/auth/guest из AuthProvider), поэтому /, /project,
 * /reference, /rules открыты для всех.
 * - /admin — только для вошедших (роль admin дополнительно проверяет
 *   бэкенд и сама страница);
 * - /login не показываем тем, кто уже вошёл как администратор/пользователь
 *   (гостям вход доступен — они могут ввести учётные данные).
 */
import { NextResponse, type NextRequest } from "next/server";

const COOKIE_NAME = "smeta_session";

/**
 * Роль из payload JWT без проверки подписи (нужна только для UX-редиректов,
 * безопасность обеспечивает бэкенд). PyJWT кодирует payload в base64url.
 */
function roleFromToken(token?: string): string | null {
  if (!token) return null;
  const parts = token.split(".");
  if (parts.length !== 3) return null;
  try {
    let payload = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    while (payload.length % 4) payload += "=";
    const json = JSON.parse(atob(payload));
    return typeof json.role === "string" ? json.role : null;
  } catch {
    return null;
  }
}

export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const role = roleFromToken(request.cookies.get(COOKIE_NAME)?.value);

  if (pathname === "/admin" && role !== "admin") {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    url.search = "";
    return NextResponse.redirect(url);
  }
  if (pathname === "/login" && role && role !== "guest") {
    const url = request.nextUrl.clone();
    url.pathname = "/";
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/", "/login", "/admin", "/admin/:path*", "/project/:path*", "/reference/:path*", "/rules/:path*"],
};
