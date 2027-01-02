import React from "react";
import ChatContext from "@/app/hooks/ChatContext";
import {
  authApi,
  authToken,
  requireAccess,
  userWorkspace,
} from "@/app/components/protected_api";
import { allows } from "@/app/components/workspace";
import MessagesPage from "./MessagesPage";
import { MessageCircle } from "lucide-react";

interface Props {
  searchParams: { bot?: string; session?: string };
}

const MessagesPageRoot = async ({ searchParams }: Props) => {
  await requireAccess("can_chat");
  const { bot, session } = searchParams;
  const token = await authToken();
  const api = await authApi();
  const data = await api.get_messages();
  const bots = await api.get_chatbots();

  return (
    <ChatContext token={token}>
      <div className="flex flex-col h-[calc(100vh-8rem)]">
        {/* Header */}
        <div className="flex items-center gap-3 mb-6">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-violet-400 to-violet-500 text-white shadow-sm">
            <MessageCircle className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-2xl font-semibold text-slate-800">Messages</h1>
            <p className="text-sm text-slate-500">
              View and manage customer conversations
            </p>
          </div>
        </div>

        {/* Main content */}
        {data.results.length ? (
          <MessagesPage
            initialData={data}
            token={token}
            bots={bots}
            initialSelected={
              bot && session ? { botSlug: bot, sessionId: session } : null
            }
          />
        ) : (
          <div className="rounded-xl bg-white p-8 text-center">
            <h2 className="font-semibold">No messages yet</h2>
            <p className="mb-3">Conversations will appear here when someone chats with your bot.</p>
            {allows(await userWorkspace(), "can_manage_bots") && (
              <a className="text-blue-700 underline" href="/dashboard/bots">
                {bots.length ? "Open a bot to get installation instructions" : "Create your first bot"}
              </a>
            )}
          </div>
        )}
      </div>
    </ChatContext>
  );
};

export default MessagesPageRoot;
