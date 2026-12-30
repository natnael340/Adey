import React from "react";
import { SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import { DashboardSidebar } from "@/components/ui/dashboard-sidebar";
import { authApi } from "../components/protected_api";

type Props = {
  children: React.ReactElement;
};
async function layout({ children }: Props) {
  const api = await authApi();
  const user = await api.get_user_info().catch(() => null);

  return (
    <SidebarProvider>
      <DashboardSidebar username={user?.email || "Account"} />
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
