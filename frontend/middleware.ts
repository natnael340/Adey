import { NextRequest, NextResponse } from "next/server";
import { WORKSPACE_COOKIE } from "./app/components/workspace";

// Alert emails link to a conversation in one workspace.
export function middleware(request: NextRequest) {
  const url = request.nextUrl.clone();
  const workspace = url.searchParams.get("workspace");
  if (!workspace) return NextResponse.next();

  url.searchParams.delete("workspace");
  const response = NextResponse.redirect(url);
  response.cookies.set(WORKSPACE_COOKIE, workspace, {
    path: "/",
    maxAge: 31536000,
    sameSite: "lax",
  });
  return response;
}

export const config = { matcher: "/dashboard/:path*" };
