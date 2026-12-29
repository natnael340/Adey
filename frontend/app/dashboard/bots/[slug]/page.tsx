import React from "react";

import Api from "@/app/components/Api";
import ChatBox from "../../components/ChatBox";
import EmbedInstruction from "../../components/EmbedInstruction";
import AllowedURLList from "./AllowedURLList";
import ChatDetailContext from "./ChatDetailContext";
import ChatDetail from "./ChatDetail";
import { authToken } from "@/app/components/protected_api";
import Tools from "./Tools";
import Preferences from "./Preferences";

type PropType = {
  params: {
    slug: string;
  };
};

const BotDetailPage = async ({ params: { slug } }: PropType) => {
  const token = await authToken();
  const api = new Api(token);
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

        {(chat.tools.length > 0 || chat.available_tools.length > 0) && (
          <div className="bg-white rounded-2xl border border-slate-200/60 overflow-hidden">
            <Tools initialData={chat.resources} tools={chat.tools} available={chat.available_tools} />
          </div>
        )}

        <Preferences preferences={preferences} />

        {chat.identifier ? <ChatBox chat_id={chat.identifier} /> : null}
      </div>
    </ChatDetailContext>
  );
};

export default BotDetailPage;
