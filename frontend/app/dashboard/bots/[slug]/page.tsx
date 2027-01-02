import React from "react";

import ChatBox from "../../components/ChatBox";
import EmbedInstruction from "../../components/EmbedInstruction";
import AllowedURLList from "./AllowedURLList";
import ChatDetailContext from "./ChatDetailContext";
import ChatDetail from "./ChatDetail";
import { authApi, authToken, requireAccess } from "@/app/components/protected_api";
import Resources from "./Resources";
import Preferences from "./Preferences";

type PropType = {
  params: {
    slug: string;
  };
};

const BotDetailPage = async ({ params: { slug } }: PropType) => {
  await requireAccess("can_manage_bots");
  const token = await authToken();
  const api = await authApi();
  const chat = await api.get_chatbot(slug).catch(() => null);
  if (!chat) {
    return (
      <div role="alert">
        <p>Could not open this bot. Refresh the page or choose another bot.</p>
        <a className="text-blue-700 underline" href="/dashboard/bots">Back to Bots</a>
      </div>
    );
  }
  const preferences = await api.get_preferences().catch(() => null);

  return (
    <ChatDetailContext bot={chat} identifier={slug} token={token}>
      <div className="flex flex-col gap-6 min-w-0">
        <ChatDetail />

        <EmbedInstruction identifier={chat.identifier} />
        <AllowedURLList />

        <div className="bg-white rounded-2xl border border-slate-200/60 overflow-hidden">
          <Resources initialData={chat.resources} />
        </div>

        <Preferences preferences={preferences} />

        {chat.identifier ? <ChatBox chat_id={chat.identifier} /> : null}
      </div>
    </ChatDetailContext>
  );
};

export default BotDetailPage;
