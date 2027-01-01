import { WorkspaceType } from "../types/types";

export const WORKSPACE_COOKIE = "adey_workspace";

export const browserWorkspace = (): string | undefined =>
  typeof document === "undefined"
    ? undefined
    : document.cookie.match(`(?:^|; )${WORKSPACE_COOKIE}=([^;]+)`)?.[1];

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

export const workspaceName = (workspace: WorkspaceType) =>
  workspace.name || "My workspace";
