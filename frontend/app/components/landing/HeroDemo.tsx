"use client";

import React, { useEffect, useState } from "react";
import ChatBubble from "../brand/ChatBubble";
import { chip } from "../brand/Button";
import AdeyMascot from "./AdeyMascot";

type Exchange = {
  label: string;
  question: string;
  answer: string;
};

const EXCHANGES: Exchange[] = [
  {
    label: "Return a laptop",
    question: "Can I return a laptop I already opened?",
    answer:
      "You can exchange it within 14 days of delivery. Bring the charger and all the original accessories.",
  },
  {
    label: "Delivery costs",
    question: "How much is delivery?",
    answer: "Standard delivery costs $5. Spend $50 or more and it’s free.",
  },
  {
    label: "Opening hours",
    question: "Are you open on Saturday?",
    answer: "Yes, we’re open from 10:00 to 16:00 on Saturdays.",
  },
  {
    label: "Exchange a gift",
    question: "Can I exchange a gift?",
    answer: "Yes. Bring the gift receipt and the unused item to the shop within 30 days.",
  },
];

// The first question waits for Adey's intro to finish
const INTRO_MS = 1000;
const THINKING_MS = 1000;
const ANSWERING_MS = 1200;
// The old conversation fades out before the next question comes in
const LEAVING_MS = 180;

type Phase = "waiting" | "thinking" | "answering" | "done";

// children: the hero's headline, sentence and action, which sit beside the flower
export default function HeroDemo({ children }: { children: React.ReactNode }) {
  const [turn, setTurn] = useState({ index: 0, count: 0 });
  const [phase, setPhase] = useState<Phase>("waiting");
  // What was on screen when a chip was clicked, shown while it fades out
  const [leaving, setLeaving] = useState<{
    index: number;
    phase: Phase;
  } | null>(null);

  useEffect(() => {
    const wait = turn.count === 0 ? INTRO_MS : LEAVING_MS;
    setPhase("waiting");
    const timers = [
      setTimeout(() => setPhase("thinking"), wait),
      setTimeout(() => setPhase("answering"), wait + THINKING_MS),
      setTimeout(() => setPhase("done"), wait + THINKING_MS + ANSWERING_MS),
    ];
    return () => timers.forEach(clearTimeout);
  }, [turn]);

  const ask = (index: number) => {
    setLeaving({ index: turn.index, phase });
    setTurn((t) => ({ index, count: t.count + 1 }));
  };

  const exchange = EXCHANGES[turn.index];

  return (
    <div className="grid items-center gap-x-16 gap-y-12 pb-16 pt-10 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,0.9fr)] lg:pb-24 lg:pt-24">
      {/* Fixed to the bottom of the window; it lives here so the demo's phases drive its mood */}
      <AdeyMascot mood={phase === "thinking" || phase === "answering" ? phase : "idle"} />
      <div>{children}</div>

      {/* Sample conversation */}
      <div className="relative mx-auto w-full max-w-[26rem]">
        <div
          data-ui
          className="relative overflow-hidden rounded-[1.25rem] border border-adey-mist bg-adey-paper text-adey-seed shadow-[0_24px_48px_rgba(58,38,20,0.10)]"
        >
          <div className="flex items-center justify-between gap-3 border-b border-adey-mist px-5 py-4">
            <span className="flex items-center gap-2 font-bold">
              <img src="/brand/adey-mark.svg" alt="" className="h-7 w-7" />
              Adey
              <span className="text-sm font-normal text-adey-seed/80">on shop.example.com</span>
            </span>
            <span className="flex items-center gap-1.5 text-sm font-medium text-adey-highland">
              <span aria-hidden className="h-2 w-2 rounded-full bg-adey-highland" />
              Example chat
            </span>
          </div>

          {/* Reserve space so the card stays still between questions */}
          <div aria-live="polite" className="min-h-[17rem] px-5 py-3 sm:min-h-[14.5rem]">
            {phase === "waiting" && leaving ? (
              <div
                key={`out-${turn.count}`}
                aria-hidden
                className="motion-safe:animate-bubble-out"
              >
                <Conversation
                  exchange={EXCHANGES[leaving.index]}
                  phase={leaving.phase}
                />
              </div>
            ) : (
              <Conversation
                key={`in-${turn.count}`}
                exchange={exchange}
                phase={phase}
              />
            )}
          </div>

          <div className="border-t border-adey-seed/10 px-5 pb-5 pt-4">
            <p
              id="hero-questions"
              className="text-sm font-medium text-adey-seed/80"
            >
              Ask what your customers ask
            </p>
            <div
              role="group"
              aria-labelledby="hero-questions"
              className="mt-2 grid grid-cols-2 gap-2"
            >
              {EXCHANGES.map((e, i) => (
                <button
                  key={e.label}
                  type="button"
                  aria-pressed={i === turn.index}
                  onClick={() => ask(i)}
                  className={chip(i === turn.index)}
                >
                  {e.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function Conversation({
  exchange,
  phase,
}: {
  exchange: Exchange;
  phase: Phase;
}) {
  const answered = phase === "answering" || phase === "done";
  return (
    <div className="space-y-3">
      {phase !== "waiting" && (
        <ChatBubble
          speaker="customer"
          className="motion-safe:animate-bubble-in"
        >
          {exchange.question}
        </ChatBubble>
      )}
      {answered && (
        <div className="motion-safe:animate-bubble-in">
          <ChatBubble
            speaker="bot"
            className="border-transparent bg-adey-seed/[0.06]"
          >
            {exchange.answer}
          </ChatBubble>
        </div>
      )}
    </div>
  );
}

