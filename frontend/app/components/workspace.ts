import { Access, WorkspaceType } from "../types/types";

export const WORKSPACE_COOKIE = "adey_workspace";

// Only a UUID: the server ignores a cookie it can't decode, and the two must agree.
export const browserWorkspace = (): string | undefined =>
  typeof document === "undefined"
    ? undefined
    : document.cookie.match(`(?:^|; )${WORKSPACE_COOKIE}=([0-9a-f-]+)(?:;|$)`)?.[1];

// Read once, so a page keeps its workspace when another tab switches.
export const pageWorkspace = browserWorkspace();

export const selectWorkspace = (identifier?: string) => {
  document.cookie = `${WORKSPACE_COOKIE}=${identifier ?? ""}; path=/; max-age=${
    identifier ? 31536000 : 0
  }; samesite=lax`;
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
