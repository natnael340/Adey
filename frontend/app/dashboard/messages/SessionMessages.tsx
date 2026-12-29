"use client";

import React, { useEffect, useRef, useState } from "react";
import Api from "@/app/components/Api";
import { Switch } from "@/components/ui/switch";
import { Button } from "@/components/ui/button";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { ConversationRef } from "@/app/types/types";
import { Send, Loader2, Bot, User, Headphones } from "lucide-react";
import { cn } from "@/lib/utils";
import useAgentSocket, { freshToken } from "./useAgentSocket";

interface Props extends ConversationRef {
  pictureUrl?: string;
  live: ReturnType<typeof useAgentSocket>;
}

export default function SessionMessages({
  botSlug,
  sessionId,
  pictureUrl,
  live,
}: Props) {
  const { messages, isHandoff: takeover, loading, status } = live;
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [hasMounted, setHasMounted] = useState(false);

  useEffect(() => {
    setHasMounted(true);
  }, []);

  const scrollRef = useRef<HTMLDivElement | null>(null);
  const atBottom = useRef(true);
  const lastId = messages[messages.length - 1]?.id;
  useEffect(() => {
    const el = scrollRef.current;
    if (el && atBottom.current) el.scrollTop = el.scrollHeight;
  }, [lastId]);

  const onScroll = (e: React.UIEvent<HTMLDivElement>) => {
    const el = e.currentTarget;
    atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  };

  const alert =
    error ||
    {
      connecting: "",
      ready: "",
      reconnecting: "Live updates stopped. Reconnecting…",
      loggedOut: "Live updates stopped. Refresh the page to reconnect.",
    }[status];

  const fmtTime = (iso: string) =>
    new Date(iso)
      .toLocaleTimeString("en-US", {
        hour: "2-digit",
        minute: "2-digit",
        ...(hasMounted ? {} : { timeZone: "UTC" }),
      })
      .replace("AM", "am")
      .replace("PM", "pm");

  const onTakeoverChange = async (checked: boolean) => {
    setBusy(true);
    setError("");
    try {
      const api = new Api((await freshToken()) ?? "");
      await api.send_human_handoff(botSlug, sessionId, { is_handoff: checked });
      live.setHandoff(checked);
    } catch (e) {
      setError("Could not change takeover. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const onSend = async () => {
    const message = text.trim();
    if (!takeover || busy || !message) return;
    setBusy(true);
    setError("");
    setText("");
    try {
      const api = new Api((await freshToken()) ?? "");
      const saved = await api.send_agent_reply(botSlug, sessionId, message);
      atBottom.current = true;
      live.addMessage(saved);
    } catch (e) {
      setText(message);
      setError("Message not sent. Try again.");
    } finally {
      setBusy(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSend();
    }
  };

  return (
    <div className="h-full flex flex-col bg-white rounded-2xl border border-slate-200/60 overflow-hidden">
      {/* Header */}
      <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-100">
            <Headphones className="h-5 w-5 text-slate-600" />
          </div>
          <div>
            <h3 className="font-semibold text-slate-800">Conversation</h3>
            <p className="text-xs text-slate-500">
              Session: {sessionId.slice(0, 8)}...
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div
            className={cn(
              "flex items-center gap-2 px-3 py-1.5 rounded-full text-xs font-medium transition-colors",
              takeover
                ? "bg-emerald-100 text-emerald-700"
                : "bg-slate-100 text-slate-600"
            )}
          >
            {takeover ? (
              <>
                <User className="h-3.5 w-3.5" />
                You&apos;re responding
              </>
            ) : (
              <>
                <Bot className="h-3.5 w-3.5" />
                AI handling
              </>
            )}
          </div>
          <Switch
            id="takeover"
            aria-label="Take over conversation"
            checked={takeover}
            disabled={loading || busy}
            onCheckedChange={(v) => onTakeoverChange(Boolean(v))}
          />
        </div>
      </div>

      {alert && (
        <p
          role="alert"
          className="px-5 py-2 text-sm bg-amber-50 text-amber-800 border-b border-amber-100"
        >
          {alert}
        </p>
      )}

      {/* Messages area */}
      <div
        ref={scrollRef}
        onScroll={onScroll}
        className="flex-1 overflow-y-auto p-5 space-y-4 bg-slate-50/50"
      >
        {loading && (
          <div className="flex items-center justify-center py-8">
            <Loader2 className="h-6 w-6 animate-spin text-slate-400" />
          </div>
        )}

        {!loading && messages.length === 0 && (
          <div className="flex flex-col items-center justify-center py-12">
            <p className="text-sm text-slate-500">No messages in this conversation</p>
          </div>
        )}

        {!loading &&
          messages.map((m) => {
            if (m.message_type === "SYSTEM") {
              return (
                <p key={m.id} className="text-center text-xs text-slate-500">
                  {m.message}
                </p>
              );
            }
            const isHuman = m.message_type === "HUMAN";
            const isAgent = m.message_type === "AGENT";
            return (
              <div
                key={m.id}
                className={cn("flex gap-3", isHuman ? "flex-row-reverse" : "")}
              >
                <Avatar
                  className={cn(
                    "h-8 w-8 shrink-0",
                    isHuman && "ring-2 ring-slate-200",
                    isAgent && "ring-2 ring-blue-200",
                    !isHuman && !isAgent && "ring-2 ring-emerald-200"
                  )}
                >
                  {!isHuman && !isAgent && pictureUrl ? (
                    <AvatarImage src={pictureUrl} />
                  ) : null}
                  <AvatarFallback
                    className={cn(
                      isHuman && "bg-slate-700 text-white",
                      isAgent && "bg-blue-100 text-blue-700",
                      !isHuman && !isAgent && "bg-emerald-100 text-emerald-700"
                    )}
                  >
                    {isHuman ? (
                      <User className="h-4 w-4" />
                    ) : isAgent ? (
                      <Headphones className="h-4 w-4" />
                    ) : (
                      <Bot className="h-4 w-4" />
                    )}
                  </AvatarFallback>
                </Avatar>

                <div
                  className={cn(
                    "max-w-[70%] rounded-2xl px-4 py-2.5",
                    isHuman && "bg-slate-900 text-white rounded-tr-md",
                    isAgent &&
                      "bg-blue-50 border border-blue-200 text-slate-800 rounded-tl-md",
                    !isHuman &&
                      !isAgent &&
                      "bg-white border border-slate-200 text-slate-800 rounded-tl-md"
                  )}
                >
                  {isAgent && (
                    <p className="text-[10px] font-medium text-blue-700 mb-0.5">
                      Team
                    </p>
                  )}
                  <p className="text-sm whitespace-pre-wrap leading-relaxed">
                    {m.message}
                  </p>
                  <p
                    className={cn(
                      "text-[10px] mt-1.5",
                      isHuman ? "text-slate-400" : "text-slate-400"
                    )}
                  >
                    {fmtTime(m.created)}
                  </p>
                </div>
              </div>
            );
          })}
      </div>

      {/* Composer */}
      <div className="p-4 border-t border-slate-100 bg-white">
        <div className="flex gap-3">
          <div className="flex-1 relative">
            <textarea
              value={text}
              disabled={!takeover}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder={
                takeover
                  ? "Type your message... (Enter to send)"
                  : "Enable takeover to respond"
              }
              rows={1}
              className={cn(
                "w-full resize-none rounded-xl border border-slate-200 px-4 py-3 text-sm focus:outline-none focus:ring-2 focus:ring-slate-900 focus:border-transparent transition-all",
                !takeover && "bg-slate-50 cursor-not-allowed"
              )}
            />
          </div>
          <Button
            onClick={onSend}
            aria-label="Send"
            disabled={!takeover || busy || !text.trim()}
            className="h-[46px] px-4 bg-slate-900 hover:bg-slate-800 text-white rounded-xl disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
          </Button>
        </div>
        {!takeover && (
          <p className="text-xs text-slate-400 mt-2 text-center">
            Toggle the switch above to take over this conversation
          </p>
        )}
      </div>
    </div>
  );
}
