import { useLayoutEffect, useState } from "preact/hooks";

type Props = {
  message: string;
  sources?: { title: string | null; page: number | null }[];
  sourceLabel: string;
  animate?: boolean;
  onGrow?: () => void;
};

const links = /(!?)\[(button:)?([^\[\]\n]*)\]\((https?:\/\/[^\s<>()]+)\)|https?:\/\/(?:[^\s<>()]|\([^\s<>()]*\))*(?:[^\s<>().,!?:;*።،؟]|\([^\s<>()]*\))/gi;

function richText(message: string, onGrow?: () => void) {
  const parts = [];
  let start = 0;
  for (const match of message.matchAll(links)) {
    const [raw, image, button, label = raw, url = raw] = match;
    parts.push(message.slice(start, match.index));
    start = match.index! + raw.length;
    if (image) {
      parts.push(<img alt={label} loading="lazy" referrerPolicy="no-referrer" onLoad={onGrow} src={url} />);
    } else {
      parts.push(
        <a class={button ? "action" : undefined} href={url} target="_blank" rel="noopener noreferrer">
          {label.trim() || url}
        </a>
      );
    }
  }
  return [...parts, message.slice(start)];
}

export function Answer({ message, sources, sourceLabel, animate, onGrow }: Props) {
  // The server checks citations on the whole answer. Reveal only that final text.
  const [preview] = useState(() =>
    animate && !window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
      ? Array.from(message.replace(links, (raw, _, __, label) => label ?? raw))
      : []
  );
  const step = Math.max(4, Math.ceil(preview.length / 16));
  const [shown, setShown] = useState(step);
  const revealing = shown < preview.length;
  useLayoutEffect(() => {
    if (!revealing) return;
    const timer = setInterval(() => setShown(n => n + step), 40);
    return () => clearInterval(timer);
  }, [revealing, step]);
  useLayoutEffect(() => {
    if (shown > step) onGrow?.();
  }, [shown]);

  if (revealing) return <span aria-hidden="true">{preview.slice(0, shown).join("")}</span>;
  return (
    <>
      {richText(message, onGrow)}
      {sources?.length ? (
        <div class="sources">
          <strong>{sourceLabel}</strong>
          {sources.map(({ title, page }, i) => <div>{title || i + 1}{page != null && ` · ${page}`}</div>)}
        </div>
      ) : null}
    </>
  );
}
