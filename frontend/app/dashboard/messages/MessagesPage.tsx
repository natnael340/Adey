"use client";

import React, { useEffect, useState } from "react";
import Messages from "./Messages";
import SessionMessages from "./SessionMessages";
import useAgentSocket from "./useAgentSocket";
import { ChatType, ConversationRef, UserMessageDataWithPagination } from "@/app/types/types";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Bot, Headphones, Inbox } from "lucide-react";

interface Props {
  initialData: UserMessageDataWithPagination;
  bots: ChatType[];
  token: string;
  initialSelected: ConversationRef | null;
}

const isSame = (a: ConversationRef | null, b: ConversationRef) =>
  a?.botSlug === b.botSlug && a?.sessionId === b.sessionId;

const MessagesPage = ({ initialData, token, bots, initialSelected }: Props) => {
  const [selected, setSelected] = useState(initialSelected);
  const [bot, setBot] = useState<string>("ALL");
  const [waiting, setWaiting] = useState<ConversationRef | null>(null);
  const [refresh, setRefresh] = useState(0);
  const live = useAgentSocket(selected, (conversation, isWaiting) => {
    setWaiting((prev) =>
      isWaiting ? conversation : isSame(prev, conversation) ? null : prev
    );
    setRefresh((n) => n + 1);
  });

  // customers who asked while the socket was down only show up in the list
  useEffect(() => {
    if (live.status === "ready") setRefresh((n) => n + 1);
  }, [live.status]);

  const open = (conversation: ConversationRef) => {
    setSelected(conversation);
    setWaiting((prev) => (isSame(prev, conversation) ? null : prev));
  };

  return (
    <div className="flex gap-4 flex-1 min-h-0">
      {/* Sidebar - Conversation list */}
      <div className="w-[380px] flex flex-col bg-white rounded-2xl border border-slate-200/60 overflow-hidden">
        <div role="alert">
          {waiting && (
            <div className="flex items-center gap-2 border-b border-amber-200 bg-amber-50 px-4 py-2.5 text-sm font-medium text-amber-900">
              <Headphones className="h-4 w-4 shrink-0" />
              <span className="flex-1">A customer is waiting for a person</span>
              <Button size="sm" onClick={() => open(waiting)}>
                Open
              </Button>
            </div>
          )}
        </div>

        {/* Filter header */}
        <div className="p-4 border-b border-slate-100">
          <div className="flex items-center gap-2">
            <Bot className="h-4 w-4 text-slate-400" />
            <Select value={bot} onValueChange={setBot}>
              <SelectTrigger className="flex-1 h-9 bg-slate-50 border-slate-200">
                <SelectValue placeholder="All bots" />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="ALL">All bots</SelectItem>
                {bots.map((b) => (
                  <SelectItem key={b.slug} value={b.slug}>
                    {b.assistant_name || b.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>

        {/* Messages list */}
        <div className="flex-1 overflow-y-auto">
          <Messages
            initialData={initialData}
            token={token}
            onSelect={open}
            botFilter={bot}
            refresh={refresh}
            selectedId={selected}
          />
        </div>
      </div>

      {/* Main content - Chat view */}
      <div className="flex-1 min-w-0">
        {selected ? (
          <SessionMessages
            // remounts per conversation, so a half-typed reply can't go to another customer
            key={`${selected.botSlug}/${selected.sessionId}`}
            sessionId={selected.sessionId}
            botSlug={selected.botSlug}
            pictureUrl={
              bots.find((b) => b.slug === selected.botSlug)
                ?.assistant_picture_url
            }
            live={live}
          />
        ) : (
          <div className="h-full flex flex-col items-center justify-center bg-white rounded-2xl border border-slate-200/60">
            <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-slate-100 mb-4">
              <Inbox className="h-8 w-8 text-slate-400" />
            </div>
            <h3 className="text-lg font-semibold text-slate-800 mb-1">
              No conversation selected
            </h3>
            <p className="text-sm text-slate-500 text-center max-w-sm">
              Select a conversation from the list to view messages and respond to customers.
            </p>
          </div>
        )}
      </div>
    </div>
  );
};

export default MessagesPage;
