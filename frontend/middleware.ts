import { NextRequest, NextResponse } from "next/server";
import { INVITE_COOKIE, WORKSPACE_COOKIE, isInviteId } from "./app/components/workspace";

export function middleware(request: NextRequest) {
  const url = request.nextUrl.clone();
  // Alert emails link to a conversation in one workspace.
  const workspace = url.searchParams.get("workspace");
  if (!workspace) {
    // The invite page removes this cookie for anyone signed in, so it can't keep them from the dashboard.
    const invite = request.cookies.get(INVITE_COOKIE)?.value;
    return isInviteId(invite)
      ? NextResponse.redirect(new URL(`/invite/${invite}`, request.url))
      : NextResponse.next();
  }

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
