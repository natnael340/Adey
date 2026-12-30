import { cleanup, render, waitFor } from "@testing-library/preact";
import { afterEach, expect, test, vi } from "vitest";
import { Answer } from "../src/Answer";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("shows safe actions, links, pictures and citations as elements", () => {
  const ui = render(<Answer
    message="Visit [Shop](https://example.org) or https://example.org/help. [button: Order](https://example.org/order) ![Cup](https://example.org/cup.png)"
    sources={[{ title: "Menu", page: 2 }]}
    sourceLabel="Sources"
  />);
  expect(ui.getByRole("link", { name: "Shop" }).getAttribute("rel")).toContain("noopener");
  expect(ui.getByRole("link", { name: "https://example.org/help" })).toBeTruthy();
  expect(ui.getByRole("link", { name: "Order" }).className).toBe("action");
  expect(ui.getByRole("img", { name: "Cup" }).getAttribute("referrerpolicy")).toBe("no-referrer");
  expect(ui.getByText("Sources")).toBeTruthy();
  expect(ui.getByText(/Menu.*2/)).toBeTruthy();
});

test("does not execute markup or link unsafe protocols", () => {
  const ui = render(<Answer
    message={'<script>alert(1)</script> [bad](JaVaScRiPt:alert) [button: Go](data:text/html,test) ![bad](javascript:test)'}
    sources={[{ title: "<img onerror=alert()>", page: null }]}
    sourceLabel="Sources"
  />);
  expect(ui.container.querySelector("script,a,img,button")).toBeNull();
  expect(ui.container.textContent).toContain("<img onerror=alert()>");
});

test("hides intermediate fragments from the log until the checked answer is complete", async () => {
  const message = "A longer answer that has passed citation checks.";
  const onGrow = vi.fn();
  const ui = render(<Answer message={message} sourceLabel="Sources" animate onGrow={onGrow} />);
  const fragment = ui.container.querySelector('[aria-hidden="true"]')?.textContent;
  expect(fragment).toBeTruthy();
  expect(fragment).not.toBe(message);
  await waitFor(() => expect(ui.getByText(message).closest("[aria-hidden]")).toBeNull());
  expect(onGrow).toHaveBeenCalled();
});

test("honors reduced motion", () => {
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  const message = "A complete answer immediately.";
  const ui = render(<Answer message={message} sourceLabel="Sources" animate />);
  expect(ui.getByText(message)).toBeTruthy();
});

test("keeps balanced parentheses in links and leaves surrounding punctuation outside", () => {
  const ui = render(<Answer
    message="https://example.org/menu። **https://x** https://x/a، https://x/b؟ (https://x/Tea_(drink))."
    sourceLabel="Sources"
  />);
  expect(ui.getAllByRole("link").map(link => link.getAttribute("href"))).toEqual([
    "https://example.org/menu", "https://x", "https://x/a", "https://x/b", "https://x/Tea_(drink)",
  ]);
});
