import { fireEvent, waitFor, within } from "@testing-library/preact";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { Settings } from "../src/types";

const SESSION = "0123456789abcdef0123456789abcdef";
const SETTINGS: Settings = {
  session_id: SESSION,
  assistant_name: "Helen",
  assistant_pic: "",
  intro_text: "Welcome!",
  language: "en",
  position: "right",
  preference: null,
  messages: [],
  unread_messages_count: 0,
};

class FakeSocket {
  static OPEN = 1;
  static all: FakeSocket[] = [];
  readyState = 0;
  sent: any[] = [];
  onopen = () => {};
  onclose = () => {};
  onmessage = (_: { data: string }) => {};
  constructor(public url: URL) {
    FakeSocket.all.push(this);
  }
  send(data: string) {
    this.sent.push(JSON.parse(data));
  }
  accept() {
    this.readyState = 1;
    this.onopen();
  }
  drop() {
    this.readyState = 3;
    this.onclose();
  }
  push(frame: object) {
    this.onmessage({ data: JSON.stringify(frame) });
  }
}

const fetchMock = vi.fn();
const socket = () => FakeSocket.all[FakeSocket.all.length - 1];
const host = () => document.querySelector("adey-widget");

async function load(settings: Partial<Settings> = {}) {
  fetchMock.mockResolvedValue({ ok: true, json: async () => ({ ...SETTINGS, ...settings }) });
  vi.resetModules();
  await import("../src/main");
  await waitFor(() => expect(host()?.shadowRoot?.querySelector(".root")).toBeTruthy());
  return within(host()!.shadowRoot!.querySelector<HTMLElement>(".root")!);
}

async function openChat(settings: Partial<Settings> = {}) {
  const ui = await load(settings);
  fireEvent.click(ui.getByRole("button"));
  return { ui, input: (await ui.findByRole("textbox")) as HTMLTextAreaElement };
}

async function type(input: HTMLTextAreaElement, text: string) {
  fireEvent.input(input, { target: { value: text } });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(input.value).toBe(""));
}

function tag(content?: string) {
  const meta = document.createElement("meta");
  meta.name = "adey_lang";
  if (content !== undefined) meta.content = content;
  document.head.append(meta);
  return meta;
}

const shownLanguage = () => host()!.shadowRoot!.querySelector<HTMLElement>(".root")!.lang;

beforeEach(() => {
  document.head.innerHTML = `<meta name="adey_chat_id" content="bot-1">`;
  document.body.innerHTML = "<main>shop</main>";
  localStorage.clear();
  sessionStorage.clear();
  FakeSocket.all = [];
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
  vi.stubGlobal("WebSocket", FakeSocket);
});
afterEach(() => vi.restoreAllMocks());

test("greets a new visitor at once and only connects when the chat is opened", async () => {
  const ui = await load();
  expect(FakeSocket.all).toHaveLength(0);

  fireEvent.click(ui.getByRole("button", { name: "Open chat" }));
  await ui.findByText("Welcome!");
  expect(socket().url.href).toBe(`wss://api.getadey.com/rag/bot-1/messages/?session_id=${SESSION}&resume=1&lang=en`);

  socket().accept();
  socket().push({ message_type: "AI", message: "Welcome!" });
  await ui.findByText("Connected");
  expect(ui.getAllByText("Welcome!")).toHaveLength(1);
  // or it would count as unread on the next visit
  expect(socket().sent).toContainEqual({ type: "instruction", action: "message_seen" });
});

test("keeps the session id for the next visit", async () => {
  await load();
  document.body.innerHTML = "";
  await load();
  expect(fetchMock.mock.calls.map(([url]) => url.searchParams.get("session_id"))).toEqual([null, SESSION]);
});

test("still works when the site blocks storage", async () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  const { ui } = await openChat();
  await ui.findByText("Welcome!");
});

test("delivers a message typed before the socket is ready, once", async () => {
  const { ui, input } = await openChat();
  await type(input, "hi");
  expect(socket().sent).toEqual([]);
  socket().accept();
  expect(socket().sent).toContainEqual({ type: "message", message: "hi", client_id: expect.any(String) });

  socket().push({ type: "message", message: "hello" });
  await ui.findByText("hello");
});

test("asks for a person and shows the wait, takeover and team reply", async () => {
  const { ui, input } = await openChat();
  socket().accept();
  const request = "ሰው ማናገር እፈልጋለሁ";
  await type(input, request);
  expect(socket().sent).toContainEqual({ type: "message", message: request, client_id: expect.any(String) });

  const message = "I've let the team know, and someone will join this chat as soon as they can.";
  socket().push({ type: "message", message_type: "AI", message });
  await ui.findByText(message);
  socket().push({ type: "message", message_type: "AI", sender: "SYSTEM", message: "A team member has joined the chat." });
  await ui.findByText("A team member has joined the chat.");
  socket().push({ type: "message", message_type: "AI", sender: "AGENT", message: "How can I help?" });
  const reply = await ui.findByText("How can I help?");
  expect(reply.textContent).toContain("Team:");
});

test.each(["sam@example.com", "call me on 0911 223344 after 5"])(
  "accepts contact details when the chat is connected but the team is away: %s",
  async (contact) => {
    const { ui, input } = await openChat();
    socket().accept();
    await type(input, "Can I talk to a real person?");
    const message = "Nobody from the team is available right now. Leave your email or phone number and they'll get back to you.";
    socket().push({ type: "message", message_type: "AI", message });
    await ui.findByText(message);
    expect(ui.getByRole("status").textContent).toBe("Connected");

    await type(input, contact);
    expect(socket().sent).toContainEqual({ type: "message", message: contact, client_id: expect.any(String) });
    const confirmation = "Thank you. I've passed your contact details to the team, and they'll get back to you.";
    socket().push({ type: "message", message_type: "AI", message: confirmation });
    await ui.findByText(confirmation);
  }
);

test("reopens a socket that was closed while idle", async () => {
  const { ui, input } = await openChat();
  socket().accept();
  socket().drop();
  await ui.findByText("Disconnected");

  await type(input, "still there?");
  expect(FakeSocket.all).toHaveLength(2);
  socket().accept();
  expect(socket().sent).toContainEqual({ type: "message", message: "still there?", client_id: expect.any(String) });
});

test("counts replies that arrive while closed and marks them seen when opened", async () => {
  const ui = await load({ messages: [{ message: "earlier", sender: "HUMAN" }] });
  await waitFor(() => expect(FakeSocket.all).toHaveLength(1));
  socket().accept();
  socket().push({ type: "message", message: "A team member here", sender: "AGENT" });

  fireEvent.click(await ui.findByRole("button", { name: "Open chat. Unread: 1" }));
  await ui.findByText("A team member here");
  await waitFor(() => expect(socket().sent).toContainEqual({ type: "instruction", action: "message_seen" }));
});

test("keeps the composer focused when a server error appears and clears", async () => {
  const { ui, input } = await openChat();
  const root = host()!.shadowRoot!;
  input.focus();
  socket().push({ type: "error", message: "Server error!" });
  expect((await ui.findByRole("alert")).textContent).toBe("Server error!");
  expect(root.activeElement).toBe(input);

  await type(input, "Retry");
  expect(ui.queryByRole("alert")).toBeNull();
  expect(root.activeElement).toBe(input);
});

test("uses the assistant's language and position", async () => {
  const { ui } = await openChat({ language: "ar", position: "left" });
  const root = ui.getByRole("dialog").parentElement!;
  expect(root.dir).toBe("rtl");
  expect(root.lang).toBe("ar");
  expect(root.classList.contains("left")).toBe(true);
  ui.getByPlaceholderText("اكتب سؤالك");
});

test("escape closes the chat and returns focus to the button", async () => {
  const { ui, input } = await openChat();
  await waitFor(() => expect(host()!.shadowRoot!.activeElement).toBe(input));
  fireEvent.keyDown(input, { key: "Escape" });
  await waitFor(() => expect(ui.queryByRole("dialog")).toBeNull());
  await waitFor(() => expect(host()!.shadowRoot!.activeElement).toBe(ui.getByRole("button")));
});

test("does not send blank text or a half-composed word, and hides typing from the site's shortcuts", async () => {
  const shortcut = vi.fn();
  document.addEventListener("keydown", shortcut);
  const { input } = await openChat();
  socket().accept();
  fireEvent.input(input, { target: { value: "  " } });
  fireEvent.keyDown(input, { key: "Enter" });
  fireEvent.input(input, { target: { value: "ሰላ" } });
  fireEvent.keyDown(input, { key: "Enter", isComposing: true });
  expect(socket().sent).toEqual([{ type: "sync", after: 0 }]);
  expect(shortcut).not.toHaveBeenCalled();
});

test("loads once, and leaves the page alone when it cannot start", async () => {
  await load();
  vi.resetModules();
  await import("../src/main");
  expect(document.querySelectorAll("adey-widget")).toHaveLength(1);

  document.body.innerHTML = "<main>shop</main>";
  const log = vi.spyOn(console, "error").mockImplementation(() => {});
  fetchMock.mockResolvedValue({ ok: false, status: 403 });
  vi.resetModules();
  await import("../src/main");
  await waitFor(() => expect(log).toHaveBeenCalled());
  expect(document.body.innerHTML).toBe("<main>shop</main>");

  document.head.innerHTML = "";
  vi.resetModules();
  await import("../src/main");
  expect(log).toHaveBeenLastCalledWith(expect.stringContaining("adey_chat_id"));
});

test("retries the same turn after a drop and merges missed and live messages once", async () => {
  const { ui, input } = await openChat();
  socket().accept();
  await type(input, "hours?");
  const turn = socket().sent.find(f => f.type === "message");
  expect(turn.client_id).toBeTruthy();
  socket().push({ type: "ack", client_id: turn.client_id, id: 2 });
  await ui.findByText("Sent");
  await ui.findByText("Typing…");
  socket().drop();
  expect(FakeSocket.all).toHaveLength(1);
  await waitFor(() => expect(FakeSocket.all).toHaveLength(2), { timeout: 2000 });
  socket().accept();
  expect(socket().sent[0].type).toBe("sync");
  expect(socket().sent).toContainEqual(turn);
  const team = { id: 4, sender: "AGENT", message: "Sam here" };
  const reply = { id: 3, client_id: turn.client_id, sender: "AI", message: "nine" };
  socket().push({ type: "snapshot", messages: [reply, team] });
  socket().push({ type: "message", ...team });
  socket().push({ type: "message", ...reply });
  await ui.findByText("Sam here");
  expect(ui.getAllByText("nine")).toHaveLength(1);
  expect(ui.queryByText("Typing…")).toBeNull();
  expect(host()!.shadowRoot!.activeElement).toBe(input);
});

test("retries a failed turn in place", async () => {
  const { ui, input } = await openChat();
  socket().accept();
  await type(input, "hours?");
  const turn = socket().sent.find(f => f.type === "message");
  socket().push({ type: "error", client_id: turn.client_id, message: "Server error!" });
  fireEvent.click(await ui.findByRole("button", { name: /Retry/ }));
  expect(socket().sent.at(-1)).toEqual(turn);
  expect(socket().sent.filter(f => f.type === "message")).toHaveLength(2);
  expect(host()!.shadowRoot!.activeElement).toBe(input);
});

test("restores unsent text after reload and replaces the local greeting and question", async () => {
  const { input } = await openChat();
  await type(input, "hours?");
  document.body.innerHTML = "";
  const { ui } = await openChat();
  socket().accept();
  const turn = socket().sent.find(f => f.type === "message");
  expect(turn.message).toBe("hours?");
  socket().push({ type: "snapshot", messages: [
    { id: 1, sender: "AI", message: "Welcome!" },
    { id: 2, sender: "HUMAN", ...turn },
  ] });
  socket().push({ type: "done", id: 2, client_id: turn.client_id });
  await ui.findByText("Sent");
  expect(ui.getAllByText("Welcome!")).toHaveLength(1);
  expect(ui.getAllByText("hours?")).toHaveLength(1);
});

test("a snapshot completes delivery even if the acknowledgement was lost", async () => {
  const { ui, input } = await openChat();
  socket().accept();
  await type(input, "hours?");
  const { client_id } = socket().sent.find(f => f.type === "message");
  socket().push({ type: "snapshot", messages: [
    { id: 1, sender: "AI", message: "Welcome!" },
    { id: 2, sender: "HUMAN", message: "hours?", client_id },
    { id: 3, sender: "AI", message: "nine", client_id },
  ] });
  await ui.findByText("nine");
  expect(ui.queryByText("Sending…")).toBeNull();
  expect(ui.getByText("Sent")).toBeTruthy();
  expect(sessionStorage.length).toBe(0);
});

test("reconnect backs off and ignores stale sockets", async () => {
  const { ui } = await openChat();
  vi.useFakeTimers();
  try {
    const first = socket();
    first.drop();
    vi.advanceTimersByTime(500);
    expect(FakeSocket.all).toHaveLength(2);
    socket().drop();
    vi.advanceTimersByTime(999);
    expect(FakeSocket.all).toHaveLength(2);
    vi.advanceTimersByTime(1);
    expect(FakeSocket.all).toHaveLength(3);
    first.push({ type: "message", message: "Old" });
    expect(ui.queryByText("Old")).toBeNull();
  } finally {
    vi.useRealTimers();
  }
});

test("reopening shows the whole answer immediately", async () => {
  const { ui, input } = await openChat();
  socket().accept();
  const message = "A complete answer that should only be revealed once.";
  socket().push({ type: "message", id: 2, sender: "AI", message });
  await ui.findByText(message);
  fireEvent.keyDown(input, { key: "Escape" });
  fireEvent.click(await ui.findByRole("button", { name: "Open chat" }));
  await ui.findByRole("textbox");
  expect(ui.getByText(message)).toBeTruthy();
});

test("team delivery completes the turn and deduplicates a missed notice", async () => {
  const { ui, input } = await openChat();
  socket().accept();
  await type(input, "hours?");
  const { client_id } = socket().sent.find(f => f.type === "message");
  const notice = { id: 3, sender: "SYSTEM", message: "The team will get back to you." };
  socket().push({ type: "snapshot", messages: [notice] });
  socket().push({ type: "done", id: 2, client_id });
  socket().push({ type: "message", ...notice });
  await ui.findByText("Sent");
  expect(ui.getAllByText(notice.message)).toHaveLength(1);
  expect(ui.queryByText("Typing…")).toBeNull();
  expect(ui.queryByText("Retry")).toBeNull();
  expect(sessionStorage.length).toBe(0);
});


const MANY = { language: "am", languages: ["am", "pl", "en"], greetings: { am: "ሰላም", pl: "Witamy!", en: "Welcome!" } };

test.each([
  ["pl", "pl"], ["pl-PL", "pl"], ["PL", "pl"],
  ["", "en"], [undefined, "en"], ["undefined", "en"], ["de", "en"], ["fr", "en"],
])("site tag %s shows %s", async (content, expected) => {
  vi.spyOn(navigator, "languages", "get").mockReturnValue(["am-ET"]);
  tag(content);
  await openChat(MANY);
  expect(shownLanguage()).toBe(expected);
});

test.each([
  [["de-DE", "pl-PL"], "pl"], [["de-DE"], "am"], [[], "am"],
])("without a tag, a browser set to %s shows %s", async (languages, expected) => {
  vi.spyOn(navigator, "languages", "get").mockReturnValue(languages);
  await openChat(MANY);
  expect(shownLanguage()).toBe(expected);
});

test("follows the site's language button without losing the draft", async () => {
  tag("en");
  const { ui, input } = await openChat(MANY);
  expect(socket().url.searchParams.get("lang")).toBe("en");
  fireEvent.input(input, { target: { value: "dzień" } });
  document.querySelector<HTMLMetaElement>("meta[name='adey_lang']")!.content = "pl";
  await ui.findByPlaceholderText("Wpisz pytanie");
  await ui.findByText("Witamy!");
  expect(input.value).toBe("dzień");
  expect(FakeSocket.all).toHaveLength(1);
});

test("notices when the site replaces or adds the tag", async () => {
  vi.spyOn(navigator, "languages", "get").mockReturnValue(["am"]);
  await openChat(MANY);
  expect(shownLanguage()).toBe("am");
  const meta = tag("en");
  await waitFor(() => expect(shownLanguage()).toBe("en"));
  meta.remove();
  tag("pl");
  await waitFor(() => expect(shownLanguage()).toBe("pl"));
});

test("an answered greeting stays as it was", async () => {
  const meta = tag("en");
  const { ui, input } = await openChat(MANY);
  await type(input, "hi");
  meta.content = "pl";
  await ui.findByPlaceholderText("Wpisz pytanie");
  ui.getByText("Welcome!");
  expect(ui.queryByText("Witamy!")).toBeNull();
});

test("the saved greeting does not bring the old language back", async () => {
  const meta = tag("en");
  const { ui } = await openChat(MANY);
  meta.content = "pl";
  await ui.findByText("Witamy!");
  socket().accept();
  socket().push({ type: "snapshot", messages: [{ id: 1, message: "Welcome!", sender: "AI" }] });
  await ui.findByText("Połączono");
  ui.getByText("Witamy!");
  expect(ui.queryByText("Welcome!")).toBeNull();
});

test("a visitor who returns before writing sees the greeting in the current language", async () => {
  tag("pl");
  const { ui } = await openChat({ ...MANY, messages: [{ id: 1, message: "Welcome!", sender: "AI" }] });
  await ui.findByText("Witamy!");
});


test("tells the server about a language change, also one made while connecting", async () => {
  const meta = tag("en");
  const { ui } = await openChat(MANY);
  meta.content = "pl";
  await ui.findByText("Witamy!");
  expect(socket().sent).toEqual([]);
  socket().accept();
  expect(socket().sent).toContainEqual({ type: "language", lang: "pl" });
  meta.content = "am";
  await ui.findByText("ሰላም");
  expect(socket().sent).toContainEqual({ type: "language", lang: "am" });
});
