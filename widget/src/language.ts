import type { Settings } from "./types";

const normalize = (code: string) => code.trim().toLowerCase().split(/[-_]/)[0];

/** The site's <meta name="adey_lang">, else the visitor's browser, else the assistant's default. */
export function pickLanguage(settings: Settings): string {
  const allowed = settings.languages ?? [settings.language];
  const tag = document.querySelector<HTMLMetaElement>("meta[name='adey_lang']");
  if (tag) {
    const language = normalize(tag.content);
    return allowed.includes(language) ? language : "en";
  }
  return navigator.languages.map(normalize).find(language => allowed.includes(language)) ?? settings.language;
}

/** Reports the language now and whenever the site's tag changes. Returns a function that stops watching. */
export function watchLanguage(settings: Settings, onChange: (language: string) => void): () => void {
  const report = () => onChange(pickLanguage(settings));
  report();
  const observer = new MutationObserver(report);
  // frameworks may replace the tag instead of editing it
  observer.observe(document.head, { subtree: true, childList: true, attributes: true, attributeFilter: ["content"] });
  return () => observer.disconnect();
}
