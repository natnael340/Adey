import React from "react";
import DocumentSheet from "../brand/DocumentSheet";
import Highlight from "../brand/Highlight";

const SOURCES = [
  {
    name: "Returns policy",
    file: "returns-policy.pdf",
    detail: "Unopened items can be returned within 30 days of delivery.",
    example: "Opened items can be exchanged within 14 days of delivery with all original accessories.",
    body: "Explain the difference between a refund and an exchange.",
  },
  {
    name: "Delivery prices",
    file: "price-list.csv",
    detail: "Standard delivery, $5",
    example: "Standard delivery on purchases of $50 or more, Free",
    body: "Help shoppers work out the cost of delivery.",
  },
  {
    name: "Opening hours",
    file: "shop-hours.txt",
    detail: "Monday to Friday, 09:00 to 18:00",
    example: "Saturday, 10:00 to 16:00",
    body: "Let visitors know when they can stop by.",
  },
  {
    name: "Gift exchanges",
    file: "faq.md",
    detail: "What do I need to exchange a gift?",
    example: "Bring the unused item and gift receipt to the shop within 30 days.",
    body: "Tell customers what to bring with them.",
  },
];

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
          <DocumentSheet fileName={source.file} className="min-w-0 flex-1 px-4 pb-5 sm:px-5">
            <p>{source.detail}</p>
            <p><Highlight animate>{source.example}</Highlight></p>
          </DocumentSheet>
          <p className="text-[0.9375rem] leading-relaxed text-adey-seed/80">{source.body}</p>
        </li>
      ))}
    </ul>
  );
}
