import type { Frame, Settings } from "./types";

const API_URL: string = import.meta.env.VITE_API_URL ?? "https://api.getadey.com";

// Browsers block our cookie on customer sites, so the visitor's session id lives in the site's own storage.
const sessionKey = (chatId: string) => `adey_session_${chatId}`;

function savedSession(chatId: string): string | null {
  try {
    return localStorage.getItem(sessionKey(chatId));
  } catch {
    return null;
  }
}

function saveSession(chatId: string, sessionId: string) {
  try {
    localStorage.setItem(sessionKey(chatId), sessionId);
  } catch {
    // storage is blocked: the conversation lasts until the page is closed
  }
}

export async function loadSettings(chatId: string): Promise<Settings> {
  const url = new URL(`/api/v1/rag/chat_bot/${encodeURIComponent(chatId)}/`, API_URL);
  const session = savedSession(chatId);
  if (session) url.searchParams.set("session_id", session);
  const response = await fetch(url, { credentials: "omit" });
  if (!response.ok) throw new Error(`settings request failed (${response.status})`);
  const settings: Settings = await response.json();
  saveSession(chatId, settings.session_id);
  return settings;
}

/** The visitor's socket. Opens on demand, so an idle one that nginx has closed comes back with the next message. */
export class Conversation {
  private socket?: WebSocket;
  private queue: string[] = [];
  private url: URL;

  constructor(
    chatId: string,
    sessionId: string,
    private onFrame: (frame: Frame) => void,
    private onStatus: (online: boolean) => void
  ) {
    this.url = new URL(`/rag/${encodeURIComponent(chatId)}/messages/`, API_URL);
    this.url.protocol = this.url.protocol.replace("http", "ws");
    this.url.searchParams.set("session_id", sessionId);
  }

  connect() {
    if (this.socket && this.socket.readyState <= WebSocket.OPEN) return;
    const socket = (this.socket = new WebSocket(this.url));
    socket.onopen = () => {
      this.onStatus(true);
      this.flush();
    };
    socket.onclose = () => {
      if (this.socket === socket) this.onStatus(false);
    };
    socket.onmessage = (event) => this.onFrame(JSON.parse(event.data));
  }

  sendMessage(message: string) {
    this.send({ type: "message", message });
  }

  markSeen() {
    this.send({ type: "instruction", action: "message_seen" });
  }

  private send(frame: object) {
    this.queue.push(JSON.stringify(frame));
    this.connect();
    this.flush();
  }

  private flush() {
    while (this.queue.length && this.socket?.readyState === WebSocket.OPEN) {
      this.socket.send(this.queue.shift()!);
    }
  }
}
