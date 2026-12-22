import React from "react";
import DocumentSheet from "../brand/DocumentSheet";
import Highlight from "../brand/Highlight";

// The passage an answer came from, lit in Petal and sweeping as it lands.
// The id stays put so the hero's source chips can find it.
function Passage({ id, lit, children }: { id?: string; lit: boolean; children: React.ReactNode }) {
  return lit ? (
    <Highlight id={id} animate className="[animation-delay:450ms]">
      {children}
    </Highlight>
  ) : (
    <span id={id} className="px-0.5">
      {children}
    </span>
  );
}

const panel = "rounded-sheet border border-adey-mist bg-adey-paper text-sm text-adey-seed";

type Source = { name: string; body: string; render: (lit: boolean) => React.ReactNode };

const SOURCES: Source[] = [
  {
    name: "Your documents",
    body: "Upload PDFs, CSV files, web pages or plain text. Every answer links to the passage it came from.",
    render: (lit) => (
      <DocumentSheet fileName="returns-policy.pdf" page={2} className="px-4 pb-5 sm:px-5">
        <p>Unopened items can be returned within 30 days of delivery for a full refund.</p>
        <p>
          <Passage id="source-documents" lit={lit}>
            Opened items can be exchanged within 14 days of delivery, provided all original
            accessories are included.
          </Passage>
        </p>
        <p>Gift cards and software licences cannot be returned once activated.</p>
      </DocumentSheet>
    ),
  },
  {
    name: "Your systems",
    body: "Connect an API and Adey looks things up mid-conversation: order status, stock, bookings.",
    render: (lit) => (
      <div className={panel}>
        <p className="border-b border-adey-mist px-4 py-3 font-bold">Order 4471</p>
        <dl className="divide-y divide-adey-mist">
          {[
            ["Customer", "Alex M."],
            ["Items", "Phone case, USB-C charger"],
            ["Shipped", "Today, 08:40"],
          ].map(([term, value]) => (
            <div key={term} className="flex justify-between gap-4 px-4 py-2.5">
              <dt className="text-adey-seed/70">{term}</dt>
              <dd className="text-right">{value}</dd>
            </div>
          ))}
          <div className="flex justify-between gap-4 px-4 py-2.5">
            <dt className="text-adey-seed/70">Status</dt>
            <dd className="text-right">
              <Passage id="source-systems" lit={lit}>
                Out for delivery, by 17:00 today
              </Passage>
            </dd>
          </div>
        </dl>
      </div>
    ),
  },
  {
    name: "Your calendar",
    body: "Adey books appointments into your Google Calendar from an ordinary chat.",
    render: (lit) => (
      <div className={panel}>
        <p className="border-b border-adey-mist px-4 py-3 font-bold">Repairs, Thursday</p>
        <ul className="space-y-1 p-2">
          <li className="rounded-control px-2 py-2">09:00 Screen replacement</li>
          <li className="rounded-control bg-adey-meadow px-2 py-2">
            <Passage id="source-calendar" lit={lit}>
              10:00 Phone repair, booked by Adey
            </Passage>
          </li>
          <li className="rounded-control px-2 py-2 text-adey-seed/70">11:00 Free</li>
          <li className="rounded-control px-2 py-2">12:00 Battery check</li>
        </ul>
      </div>
    ),
  },
  {
    name: "Your team",
    body: "When a customer asks for a person, the chat goes to your team with everything said so far.",
    render: (lit) => (
      <div className={panel}>
        <div className="flex items-center gap-3 border-b border-adey-mist px-4 py-3">
          <span
            aria-hidden
            className="flex h-8 w-8 items-center justify-center rounded-full bg-adey-highland font-bold text-adey-paper"
          >
            M
          </span>
          <p>
            <span className="font-bold">Handed to Maya</span>
            <span className="text-adey-seed/70"> at 14:02</span>
          </p>
        </div>
        <p className="px-4 py-4 leading-relaxed">
          <Passage lit={lit}>The customer would like to talk to a person.</Passage> Earlier they
          booked a phone repair for Thursday at 10:00.
        </p>
      </div>
    ),
  },
];

// All four sources, each with its passage lit. On phones they sit in a swipeable row with the next card
// peeking in, so four tall cards don't stack into one long column; from sm up they're a grid.
// The reveal sits on the list: inside a horizontal scroller it would track that scroller, not the page.
export default function SourceGrid() {
  return (
    <ul
      tabIndex={0}
      aria-label="Sources, swipe for more"
      className="reveal -mx-[var(--gutter)] flex snap-x snap-mandatory scroll-px-[var(--gutter)] gap-4 overflow-x-auto px-[var(--gutter)] pb-4 focus-visible:outline focus-visible:outline-2 focus-visible:outline-adey-highland sm:mx-0 sm:grid sm:snap-none sm:grid-cols-2 sm:gap-5 sm:overflow-visible sm:px-0 sm:pb-0 xl:grid-cols-4"
    >
      {SOURCES.map((source) => (
        <li
          key={source.name}
          className="flex w-[85%] shrink-0 snap-start flex-col gap-4 rounded-2xl bg-adey-paper p-5 sm:w-auto sm:p-6"
        >
          <h3 className="text-xl font-bold">{source.name}</h3>
          <div className="min-w-0 flex-1">{source.render(true)}</div>
          <p className="text-[0.9375rem] leading-relaxed text-adey-seed/80">{source.body}</p>
        </li>
      ))}
    </ul>
  );
}
