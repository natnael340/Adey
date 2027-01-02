"use client";

import { useEffect, useState } from "react";
import { getSession } from "next-auth/react";
import useWebSocket from "react-use-websocket";
import { pageWorkspace } from "@/app/components/workspace";
import {
  AuthenticatedUserSession,
  ConversationRef,
  SessionMessageType,
} from "@/app/types/types";

const LOGIN_FAILED = 4401;
const ACCESS_REMOVED = 4403;
const EMPTY = {
  key: "",
  messages: [] as SessionMessageType[],
  isHandoff: false,
  loading: true,
};

export type AgentSocketStatus =
  | "connecting"
  | "ready"
  | "reconnecting"
  | "loggedOut";

// Unlike the token rendered into the page, this one is refreshed when it expires.
export const freshToken = async () => {
  const session = (await getSession()) as AuthenticatedUserSession | null;
  return session?.accessToken;
};

export default function useAgentSocket(
  selected: ConversationRef | null,
  onWaiting?: (conversation: ConversationRef, waiting: boolean) => void
) {
  const { botSlug, sessionId } = selected ?? {};
  const key = `${botSlug}/${sessionId}`;
  const [conversation, setConversation] = useState(EMPTY);
  const [status, setStatus] = useState<AgentSocketStatus>("connecting");
  const ready = status === "ready";

  // The key check drops results of requests that finish after the agent moved to another conversation.
  const addMessage = (message: SessionMessageType) =>
    setConversation((prev) =>
      prev.key !== key || prev.messages.some((m) => m.id === message.id)
        ? prev
        : {
            ...prev,
            messages: [...prev.messages, message].sort((a, b) => a.id - b.id),
          }
    );
  const setHandoff = (isHandoff: boolean) =>
    setConversation((prev) => (prev.key === key ? { ...prev, isHandoff } : prev));

  // Every send passes keep=false: a queued message would go out before the login and get the socket closed.
  const { sendJsonMessage, getWebSocket } = useWebSocket(
    `${process.env.NEXT_PUBLIC_BACKEND_WS_PROTOCOL}://${process.env.NEXT_PUBLIC_BACKEND_DOMAIN}/rag/agent/`,
    {
      onOpen: async () => {
        const token = await freshToken();
        // no token can be a brief hiccup, so close and let the reconnect try again
        if (token)
          sendJsonMessage(
            { type: "login", token, workspace: pageWorkspace },
            false
          );
        else getWebSocket()?.close();
      },
      onClose: (event) => {
        if (event.code === ACCESS_REMOVED) window.location.assign("/dashboard");
        setStatus(event.code === LOGIN_FAILED ? "loggedOut" : "reconnecting");
      },
      shouldReconnect: (event) =>
        event.code !== LOGIN_FAILED && event.code !== ACCESS_REMOVED,
      reconnectInterval: 3000,
      reconnectAttempts: Infinity,
      onMessage: (event) => {
        const frame = JSON.parse(event.data);
        if (frame.type === "ready") {
          setStatus("ready");
          return;
        }
        if (frame.type === "waiting") {
          onWaiting?.(
            { botSlug: frame.bot_slug, sessionId: frame.session_id },
            frame.waiting
          );
          return;
        }
        if (frame.bot_slug !== botSlug || frame.session_id !== sessionId) return;
        if (frame.type === "snapshot") {
          setConversation({
            key,
            messages: frame.messages,
            isHandoff: frame.is_handoff,
            loading: false,
          });
        } else if (frame.type === "message") {
          addMessage(frame.message);
        } else if (frame.type === "handoff") {
          setHandoff(frame.is_handoff);
        } else if (frame.type === "not_found") {
          setConversation({ ...EMPTY, key, loading: false });
        }
      },
    }
  );

  useEffect(() => {
    if (!ready || !botSlug || !sessionId) return;
    const ref = { bot_slug: botSlug, session_id: sessionId };
    sendJsonMessage({ type: "subscribe", ...ref }, false);
    return () => sendJsonMessage({ type: "unsubscribe", ...ref }, false);
  }, [ready, botSlug, sessionId, sendJsonMessage]);

  const current = conversation.key === key ? conversation : EMPTY;
  return { ...current, status, addMessage, setHandoff };
}
