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

beforeEach(() => {
  document.head.innerHTML = `<meta name="adey_chat_id" content="bot-1">`;
  document.body.innerHTML = "<main>shop</main>";
  localStorage.clear();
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
  expect(socket().url.href).toBe(`wss://api.getadey.com/rag/bot-1/messages/?session_id=${SESSION}`);

  socket().accept();
  socket().push({ message_type: "AI", message: "Welcome!" });
  await ui.findByText("Connected");
  expect(ui.getAllByText("Welcome!")).toHaveLength(1);
  // or it would count as unread on the next visit
  expect(socket().sent).toEqual([{ type: "instruction", action: "message_seen" }]);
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
  expect(socket().sent).toEqual([{ type: "message", message: "hi" }]);

  socket().push({ type: "message", message: "hello" });
  await ui.findByText("hello");
});

test("asks for a person and shows the wait, takeover and team reply", async () => {
  const { ui, input } = await openChat();
  socket().accept();
  const request = "ሰው ማናገር እፈልጋለሁ";
  await type(input, request);
  expect(socket().sent).toContainEqual({ type: "message", message: request });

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
    expect(socket().sent).toContainEqual({ type: "message", message: contact });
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
  expect(socket().sent).toEqual([{ type: "message", message: "still there?" }]);
});

test("counts replies that arrive while closed and marks them seen when opened", async () => {
  const ui = await load({ messages: [{ message: "earlier", sender: "HUMAN" }] });
  await waitFor(() => expect(FakeSocket.all).toHaveLength(1));
  socket().accept();
  socket().push({ type: "message", message: "A team member here", sender: "AGENT" });

  fireEvent.click(await ui.findByRole("button", { name: "Open chat. Unread: 1" }));
  await ui.findByText("A team member here");
  await waitFor(() => expect(socket().sent).toEqual([{ type: "instruction", action: "message_seen" }]));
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
  expect(socket().sent).toEqual([]);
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
