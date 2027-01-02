import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { Answer } from "./Answer";
import { Conversation } from "./api";
import { translate } from "./i18n";
import { pickLanguage, watchLanguage } from "./language";
import { DEFAULT_THEME, themeVars } from "./theme";
import type { Frame, Message, Settings } from "./types";

const ChatIcon = () => (
  <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true">
    <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
  </svg>
);
const CloseIcon = () => (
  <svg width="26" height="26" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
    <path d="M18 6 6 18M6 6l12 12" />
  </svg>
);
const SendIcon = () => (
  <svg width="24" height="24" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d="M2 21 23 12 2 3v7l15 2-15 2z" />
  </svg>
);

export function App({ chatId, settings }: { chatId: string; settings: Settings }) {
  const [language, setLanguage] = useState(() => pickLanguage(settings));
  const [open, setOpen] = useState(false);
  const [connected, setConnected] = useState(false);
  const [unread, setUnread] = useState(settings.unread_messages_count);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState("");
  const root = useRef<HTMLDivElement>(null);
  const launcher = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);

  const onFrame = useRef<(frame: Frame) => void>(() => {});
  const conversation = useMemo(
    () => new Conversation(chatId, settings, (frame) => onFrame.current(frame), setConnected),
    []
  );
  const greet = (rows: Message[]) => {
    const message = settings.greetings?.[language];
    return message && rows.length === 1 && rows[0].sender === "AI" ? [{ ...rows[0], message }] : rows;
  };
  const [messages, setMessages] = useState<Message[]>(() => {
    const rows = settings.messages.map(row => ({ ...row }));
    if (!rows.length) rows.push({ message: settings.intro_text, sender: "AI" });
    for (const turn of conversation.outbox) {
      const row = rows.find(m => m.client_id === turn.client_id && m.sender === "HUMAN");
      const status = turn.failed ? "failed" : "sending";
      if (row) row.status = status;
      else rows.push({ ...turn, sender: "HUMAN", status });
    }
    return greet(rows);
  });
  const known = useRef(new Set(settings.messages.map(m => m.id)));
  const typing = messages.some(m => m.status === "sent" && conversation.outbox.some(t => t.client_id === m.client_id));
  onFrame.current = (frame) => {
    const { type, message, client_id, id } = frame;
    if (type === "error") setError(message ?? "");
    if (!type) {
      conversation.markSeen();
      return;
    }
    if (type === "message" || type === "history") {
      if (id && known.current.has(id)) return;
      if (id) known.current.add(id);
      const sender = frame.sender ?? "AI";
      const row: Message = { ...frame, message: message ?? "", sender, animate: type === "message" && sender === "AI" && open };
      const greeting = type === "history" && !settings.messages.length && sender === "AI" && !client_id;
      setMessages(current => {
        if (greeting && !current[0].id) return [{ ...row, message: current[0].message }, ...current.slice(1)];
        const local = sender === "HUMAN" && client_id && current.find(m => m.sender === sender && m.client_id === client_id);
        if (local) return current.map(m => m === local ? { ...m, id } : m);
        // Keep the local greeting first and unsaved questions after persisted messages.
        const position = (m: Message) => m.id ?? (m.sender === "HUMAN" ? Infinity : 0);
        return [...current, row].sort((a, b) => position(a) - position(b));
      });
      if (sender !== "HUMAN") {
        if (open) conversation.markSeen();
        else if (!greeting) setUnread(count => count + 1);
      }
    } else if (client_id) {
      if (id) known.current.add(id);
      const status = type === "error" ? "failed" : type === "sending" ? "sending" : "sent";
      setMessages(current => {
        const local = current.find(m => m.sender === "HUMAN" && m.client_id === client_id);
        if (!local) return [...current, { sender: "HUMAN", client_id, message: message ?? "", status }];
        return current.map(m => m === local ? { ...m, id: id ?? m.id, status } : m);
      });
    }
  };

  useEffect(() => watchLanguage(settings, setLanguage), []);
  useEffect(() => {
    conversation.setLanguage(language);
    setMessages(greet);
  }, [language]);

  useEffect(() => {
    // someone who has chatted before may get a reply from the team while the chat is closed
    if (settings.messages.length || conversation.outbox.length) conversation.connect();
  }, []);

  useEffect(() => {
    if (!open) return;
    conversation.connect();
    if (unread) conversation.markSeen();
    setUnread(0);
    input.current?.focus();

    // on a phone the keyboard covers the page instead of resizing it
    const viewport = window.visualViewport;
    const fit = () => {
      if (!viewport) return;
      root.current?.style.setProperty("--viewport-height", `${viewport.height}px`);
      root.current?.style.setProperty("--viewport-top", `${viewport.offsetTop}px`);
    };
    fit();
    viewport?.addEventListener("resize", fit);
    viewport?.addEventListener("scroll", fit);
    return () => {
      setMessages(rows => rows.map(row => row.animate ? { ...row, animate: false } : row));
      viewport?.removeEventListener("resize", fit);
      viewport?.removeEventListener("scroll", fit);
      // here, not on click: removing the panel would take the focus away again
      launcher.current?.focus();
    };
  }, [open]);

  const scroll = () => log.current?.scrollTo?.(0, log.current.scrollHeight);
  useEffect(scroll, [messages, open]);

  const send = () => {
    const message = draft.trim();
    if (!message) return;
    setDraft("");
    setError("");
    conversation.sendMessage(message);
    input.current?.focus();
  };

  // The customer's site sees keys typed in here as typed on the page, which would trigger its shortcuts.
  const keepKeys = (event: KeyboardEvent) => {
    event.stopPropagation();
    if (event.type === "keydown" && event.key === "Escape" && open) setOpen(false);
  };

  const t = translate(language);
  const theme = settings.preference?.preferences ?? DEFAULT_THEME;
  const placeholder = language === "en" ? theme.chatBox.inputPlaceholderText : t.placeholder;

  return (
    <div
      ref={root}
      class={`root ${settings.position} ${open ? "open" : ""}`}
      style={themeVars(theme)}
      lang={language}
      dir={language === "ar" ? "rtl" : "ltr"}
      onKeyDown={keepKeys}
      onKeyUp={keepKeys}
      onKeyPress={keepKeys}
    >
      {open && (
        <section class="panel" role="dialog" aria-label={settings.assistant_name}>
          <header class="header">
            {settings.assistant_pic ? (
              <img class="avatar" src={settings.assistant_pic} alt="" />
            ) : (
              <span class="avatar" aria-hidden="true">
                {settings.assistant_name.charAt(0).toUpperCase()}
              </span>
            )}
            <div class="who">
              <div class="name">{settings.assistant_name}</div>
              <div class="status" role="status">
                {connected ? t.connected : t.disconnected}
              </div>
            </div>
            <button type="button" class="close" aria-label={t.close} onClick={() => setOpen(false)}>
              <CloseIcon />
            </button>
          </header>
          <div class="messages" role="log" aria-label={settings.assistant_name} tabIndex={0} ref={log}>
            {messages.map(({ message, sender, id, client_id, status, sources, animate }, index) => (
              <div key={client_id ? sender + client_id : id ?? `local-${index}`} class={`message ${sender.toLowerCase()}`} dir="auto">
                {sender === "HUMAN" && <span class="sr-only">{t.you} </span>}
                {sender === "AGENT" && <bdi>{t.team} </bdi>}
                {sender === "HUMAN" ? message : (
                  <Answer message={message} sources={sources} animate={animate} onGrow={scroll} sourceLabel={t.sources} />
                )}
                {status && <small class="delivery">{t[status]}</small>}
                {status === "failed" && (
                  <button type="button" class="action" onClick={() => {
                    setError("");
                    conversation.sendMessage(message, client_id);
                    input.current?.focus();
                  }}>{t.retry}</button>
                )}
              </div>
            ))}
            {typing && <div class="message ai">{t.typing}</div>}
          </div>
          {error && (
            <div class="error" role="alert">
              {error}
            </div>
          )}
          <div key="composer" class="composer">
            <textarea
              ref={input}
              rows={1}
              dir="auto"
              aria-label={placeholder}
              placeholder={placeholder}
              value={draft}
              onInput={(event) => setDraft(event.currentTarget.value)}
              onKeyDown={(event) => {
                if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
                event.preventDefault();
                send();
              }}
            />
            <button type="button" class="send" aria-label={t.send} disabled={!draft.trim()} onClick={send}>
              <SendIcon />
            </button>
          </div>
        </section>
      )}
      <button
        type="button"
        ref={launcher}
        class="launcher"
        aria-expanded={open}
        aria-label={open ? t.close : unread ? `${t.open}. ${t.unread} ${unread}` : t.open}
        onClick={() => setOpen(!open)}
      >
        {open ? <CloseIcon /> : <ChatIcon />}
        {unread > 0 && <span class="badge">{unread}</span>}
      </button>
    </div>
  );
}
