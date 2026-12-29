import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { Conversation } from "./api";
import { translate } from "./i18n";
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
  const [open, setOpen] = useState(false);
  const [connected, setConnected] = useState(false);
  const [unread, setUnread] = useState(settings.unread_messages_count);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState("");
  const [messages, setMessages] = useState<Message[]>(
    settings.messages.length ? settings.messages : [{ message: settings.intro_text, sender: "AI" }]
  );
  const root = useRef<HTMLDivElement>(null);
  const launcher = useRef<HTMLButtonElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);

  const onFrame = useRef<(frame: Frame) => void>(() => {});
  onFrame.current = (frame) => {
    if (frame.type === "error") {
      setError(frame.message ?? "");
    } else if (!frame.type) {
      // the greeting, saved when the chat first opens; it is already on screen from the settings
      conversation.markSeen();
    } else if (frame.type === "message" && frame.message) {
      const message: Message = { message: frame.message, sender: frame.sender ?? "AI" };
      setMessages((current) => [...current, message]);
      if (open) conversation.markSeen();
      else setUnread((count) => count + 1);
    }
  };
  const conversation = useMemo(
    () => new Conversation(chatId, settings.session_id, (frame) => onFrame.current(frame), setConnected),
    []
  );

  useEffect(() => {
    // someone who has chatted before may get a reply from the team while the chat is closed
    if (settings.messages.length) conversation.connect();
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
      viewport?.removeEventListener("resize", fit);
      viewport?.removeEventListener("scroll", fit);
      // here, not on click: removing the panel would take the focus away again
      launcher.current?.focus();
    };
  }, [open]);

  useEffect(() => {
    log.current?.scrollTo?.(0, log.current.scrollHeight);
  }, [messages, open]);

  const send = () => {
    const message = draft.trim();
    if (!message) return;
    setMessages((current) => [...current, { message, sender: "HUMAN" }]);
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

  const t = translate(settings.language);
  const theme = settings.preference?.preferences ?? DEFAULT_THEME;
  const placeholder = settings.language === "en" ? theme.chatBox.inputPlaceholderText : t.placeholder;

  return (
    <div
      ref={root}
      class={`root ${settings.position} ${open ? "open" : ""}`}
      style={themeVars(theme)}
      lang={settings.language}
      dir={settings.language === "ar" ? "rtl" : "ltr"}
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
            {messages.map(({ message, sender }, index) => (
              <div key={index} class={`message ${sender.toLowerCase()}`} dir="auto">
                {sender === "HUMAN" && <span class="sr-only">{t.you} </span>}
                {sender === "AGENT" && <bdi>{t.team} </bdi>}
                {message}
              </div>
            ))}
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
