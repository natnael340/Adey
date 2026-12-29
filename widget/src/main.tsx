import { render } from "preact";
import { App } from "./App";
import { loadSettings } from "./api";
import styles from "./styles.css?inline";

declare const __VERSION__: string;

async function start() {
  if (document.querySelector("adey-widget")) return;
  const chatId = document.querySelector<HTMLMetaElement>("meta[name='adey_chat_id']")?.content.trim();
  if (!chatId) {
    console.error('Adey widget: add <meta name="adey_chat_id" content="..."> to this page.');
    return;
  }

  const host = document.createElement("adey-widget");
  host.dataset.version = __VERSION__;
  document.body.append(host);
  try {
    const settings = await loadSettings(chatId);
    const shadow = host.attachShadow({ mode: "open" });
    addStyles(shadow);
    render(<App chatId={chatId} settings={settings} />, shadow);
  } catch (error) {
    host.remove();
    console.error("Adey widget:", error);
  }
}

function addStyles(shadow: ShadowRoot) {
  try {
    // allowed even where the site's security policy forbids inline <style>
    const sheet = new CSSStyleSheet();
    sheet.replaceSync(styles);
    shadow.adoptedStyleSheets = [sheet];
  } catch {
    const style = document.createElement("style"); // Safari before 16.4
    style.textContent = styles;
    shadow.append(style);
  }
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
else start();
