import { NextResponse, type NextRequest } from "next/server";

/**
 * The reverse proxy sends admin.<domain> to the same Next container. This
 * middleware presents the isolated operator surface at that host's root while
 * the API independently enforces the platform-admin email allow-list.
 */
export function proxy(request: NextRequest) {
  const adminHost = process.env.ADMIN_HOST?.toLowerCase();
  const host = request.headers.get("host")?.split(":")[0].toLowerCase();
  if (adminHost && host === adminHost && request.nextUrl.pathname === "/") {
    return NextResponse.rewrite(new URL("/admin", request.url));
  }
  return NextResponse.next();
}

export const config = { matcher: ["/"] };
