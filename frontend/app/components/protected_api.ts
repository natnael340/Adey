import { authOptions } from "@/pages/api/auth/[...nextauth]";
import { getServerSession } from "next-auth";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";
import { Access } from "../types/types";
import Api from "./Api";
import { WORKSPACE_COOKIE, allows, currentWorkspace } from "./workspace";

export const authToken = async (redirect_url?: string) => {
  const session = await getServerSession(authOptions);
  if (!session) {
    let path = "/auth/login";
    if (redirect_url) {
      path += "?redirect_url=" + redirect_url;
    }
    redirect(path);
  }
  // @ts-ignore
  return session?.accessToken;
};

export const authApi = async (redirect_url?: string) => {
  let token = await authToken();

  return new Api(token, cookies().get(WORKSPACE_COOKIE)?.value);
};

// Sent without a workspace, so a bad cookie can't hide the list needed to recover from it.
export const currentUser = cache(async () =>
  new Api(await authToken()).get_user_info().catch(() => null)
);

export const userWorkspace = async () =>
  currentWorkspace(
    (await currentUser())?.workspaces ?? [],
    cookies().get(WORKSPACE_COOKIE)?.value
  );

// An unknown workspace passes: the sidebar recovers from a bad cookie.
export const requireAccess = async (access: Access): Promise<void> => {
  const workspace = await userWorkspace();
  if (!allows(workspace, access))
    redirect(
      allows(workspace, "can_chat") ? "/dashboard/messages" : "/dashboard"
    );
};
