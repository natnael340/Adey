import React from "react";
import { SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import { DashboardSidebar } from "@/components/ui/dashboard-sidebar";
import { cookies } from "next/headers";
import Api from "../components/Api";
import { authToken } from "../components/protected_api";
import { WORKSPACE_COOKIE } from "../components/workspace";

type Props = {
  children: React.ReactElement;
};
async function layout({ children }: Props) {
  const token = await authToken();
  // Sent without a workspace, so a bad cookie can't hide the list needed to recover from it.
  const user = await new Api(token).get_user_info().catch(() => null);

  return (
    <SidebarProvider>
      <DashboardSidebar
        username={user?.email || "Account"}
        workspaces={user?.workspaces}
        selectedWorkspace={cookies().get(WORKSPACE_COOKIE)?.value || undefined}
        suggestedWorkspaceName={user?.suggested_workspace_name}
        token={token}
      />
      <main className="flex-1 min-h-screen bg-gray-50/80 overflow-x-hidden">
        <div className="max-w-7xl mx-auto p-6 lg:p-8">
          <SidebarTrigger className="mb-3 md:hidden" />
          {!user && <p role="alert">Could not load your account. Refresh or sign in again.</p>}
          {children}
        </div>
      </main>
    </SidebarProvider>
  );
}

export default layout;
