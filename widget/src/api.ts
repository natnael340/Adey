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

type Turn = { client_id: string; message: string; failed?: boolean };

export class Conversation {
  private socket?: WebSocket;
  private url: URL;
  private key: string;
  private attempts = 0;
  private reconnect?: number;
  private watchdog?: number;
  private heartbeat?: number;
  private poll?: number;
  private after = 0;
  private seen = false;
  readonly outbox: Turn[] = [];

  constructor(
    chatId: string,
    settings: Settings,
    private onFrame: (frame: Frame) => void,
    private onStatus: (online: boolean) => void
  ) {
    this.url = new URL(`/rag/${encodeURIComponent(chatId)}/messages/`, API_URL);
    this.url.protocol = this.url.protocol.replace("http", "ws");
    this.url.searchParams.set("session_id", settings.session_id);
    this.url.searchParams.set("resume", "1");
    this.after = settings.messages.at(-1)?.id ?? 0;
    this.key = `adey_pending_${chatId}_${settings.session_id}`;
    try {
      const saved = JSON.parse(sessionStorage.getItem(this.key) ?? "[]");
      for (const { client_id, message, failed } of saved) {
        if (typeof client_id === "string" && typeof message === "string") {
          this.outbox.push({ client_id, message, failed });
        }
      }
    } catch {
      // Keep the queue in memory when the host blocks storage.
    }
  }

  setLanguage(language: string) {
    this.url.searchParams.set("lang", language);
    this.send({ type: "language", lang: language });
  }

  connect() {
    if (this.socket && this.socket.readyState <= WebSocket.OPEN) return;
    clearTimeout(this.reconnect);
    const socket = (this.socket = new WebSocket(this.url));
    const asked = this.url.searchParams.get("lang");
    const watch = () => {
      clearTimeout(this.watchdog);
      this.watchdog = window.setTimeout(() => {
        socket.close();
        disconnected();
      }, 45000);
    };
    const sync = () => this.send({ type: "sync", after: this.after });
    const disconnected = () => {
      if (this.socket !== socket) return;
      this.socket = undefined;
      clearTimeout(this.watchdog);
      clearInterval(this.heartbeat);
      clearTimeout(this.poll);
      this.onStatus(false);
      const delay = Math.min(30000, 500 * 2 ** this.attempts++);
      this.reconnect = window.setTimeout(() => this.connect(), delay);
    };
    watch();
    socket.onopen = () => {
      if (this.socket !== socket) return;
      this.onStatus(true);
      sync();
      const lang = this.url.searchParams.get("lang");
      if (lang !== asked) this.send({ type: "language", lang });
      this.heartbeat = window.setInterval(sync, 25000);
      this.flush();
      if (this.seen) this.markSeen();
    };
    socket.onclose = disconnected;
    socket.onmessage = (event) => {
      if (this.socket !== socket) return;
      watch();
      this.attempts = 0;
      const frame: Frame = JSON.parse(event.data);
      if (frame.type === "snapshot") {
        for (const row of frame.messages ?? []) {
          this.after = row.id ?? this.after;
          this.receive({ ...row, type: "history" });
        }
      } else this.receive(frame);
    };
  }

  private receive(frame: Frame) {
    const index = this.outbox.findIndex(t => t.client_id === frame.client_id);
    if (index >= 0) {
      const turn = this.outbox[index];
      if (frame.type === "pending") {
        clearTimeout(this.poll);
        this.poll = window.setTimeout(() => this.flush(), 2000);
      } else if (frame.type === "error") {
        turn.failed = true;
        this.persist();
      } else if (frame.type === "done" || frame.sender === "AI") {
        this.outbox.splice(index, 1);
        this.persist();
        // Catch-up may contain the answer even when we never received its ack.
        if (frame.sender === "AI") this.onFrame({ type: "done", client_id: turn.client_id });
      }
    }
    this.onFrame(frame);
  }

  sendMessage(message: string, client_id = Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-")) {
    const turn = this.outbox.find(t => t.client_id === client_id);
    if (turn) delete turn.failed;
    else this.outbox.push({ client_id, message });
    this.persist();
    this.onFrame({ type: "sending", message, client_id });
    if (this.socket?.readyState === WebSocket.OPEN) this.send({ type: "message", client_id, message });
    else this.connect();
  }

  private flush() {
    for (const { client_id, message, failed } of this.outbox) {
      if (!failed) this.send({ type: "message", client_id, message });
    }
  }

  private persist() {
    try {
      if (this.outbox.length) sessionStorage.setItem(this.key, JSON.stringify(this.outbox));
      else sessionStorage.removeItem(this.key);
    } catch {
      // Storage may also be full.
    }
  }

  markSeen() {
    this.seen = !this.send({ type: "instruction", action: "message_seen" });
  }

  private send(frame: object) {
    if (this.socket?.readyState !== WebSocket.OPEN) return false;
    this.socket.send(JSON.stringify(frame));
    return true;
  }
}
