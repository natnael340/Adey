import { Access, WorkspaceType } from "../types/types";

export const WORKSPACE_COOKIE = "adey_workspace";
export const INVITE_COOKIE = "adey_invite";

const setCookie = (name: string, value = "", maxAge = 0) => {
  document.cookie = `${name}=${value}; path=/; max-age=${maxAge}; samesite=lax`;
};

// Brings someone back to the invite after they sign up or sign in; see middleware.ts.
export const rememberInvite = (identifier: string) =>
  setCookie(INVITE_COOKIE, identifier, 604800);

export const forgetInvite = () => setCookie(INVITE_COOKIE);

export const isInviteId = (value = "") =>
  /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(value);

// Only a UUID: the server ignores a cookie it can't decode, and the two must agree.
export const browserWorkspace = (): string | undefined =>
  typeof document === "undefined"
    ? undefined
    : document.cookie.match(`(?:^|; )${WORKSPACE_COOKIE}=([0-9a-f-]+)(?:;|$)`)?.[1];

// Read once, so a page keeps its workspace when another tab switches.
export const pageWorkspace = browserWorkspace();

export const selectWorkspace = (identifier?: string) => {
  setCookie(WORKSPACE_COOKIE, identifier, identifier ? 31536000 : 0);
  window.location.assign("/dashboard");
};

// Without a choice the API uses the oldest workspace, which comes first.
export const currentWorkspace = (
  workspaces: WorkspaceType[],
  selected?: string
) =>
  selected
    ? workspaces.find(({ identifier }) => identifier === selected)
    : workspaces[0];

// A backend that doesn't send the field yet allows everything; the API still decides.
export const allows = (
  workspace: WorkspaceType | undefined,
  access: Access
): boolean => workspace?.[access] !== false;

export const workspaceName = (workspace: WorkspaceType) =>
  workspace.name || "My workspace";
