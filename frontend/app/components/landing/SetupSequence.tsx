import React from "react";
import { cn } from "@/lib/utils";
import CodeBlock from "../brand/CodeBlock";

const fragment = "rounded-sheet border border-adey-mist bg-adey-paper text-sm text-adey-seed";

// Three cards, left to right: what you do, and what you enter to do it
const STEPS = [
  {
    title: "Add your documents",
    body: "Upload your files, build your assistant and test it in the dashboard.",
    example: (
      <ul data-ui className={cn(fragment, "divide-y divide-adey-mist")}>
        {[
          ["returns-policy.pdf", "6 pages"],
          ["price-list.csv", "212 rows"],
        ].map(([file, size]) => (
          <li key={file} className="flex items-center justify-between gap-4 px-4 py-3">
            <span className="min-w-0 truncate">
              {file} <span className="text-adey-seed/70">· {size}</span>
            </span>
            <span className="font-medium text-adey-highland">Ready</span>
          </li>
        ))}
      </ul>
    ),
  },
  {
    title: "Choose where it appears",
    body: "Add your website address to the assistant’s allowed URLs.",
    example: (
      <div data-ui className={cn(fragment, "p-4")}>
        <p className="text-adey-seed/70">Allowed URLs</p>
        <p className="mt-1.5 rounded-control border border-adey-mist px-3 py-2">https://shop.example.com</p>
      </div>
    ),
  },
  {
    title: "Embed the widget",
    body: "Copy the meta tag and stylesheet into the head and the script just before the closing body tag.",
    example: (
      <CodeBlock
        label="Example meta tag"
        code={'<meta name="adey_chat_id" content="YOUR-ASSISTANT-ID" />'}
      />
    ),
  },
];

export default function SetupSequence() {
  return (
    <ol className="grid grid-cols-1 gap-3 sm:gap-5 lg:grid-cols-3">
      {STEPS.map((step, i) => (
        <li key={step.title} className="reveal flex min-w-0 flex-col gap-3 rounded-2xl bg-adey-paper p-5 sm:gap-4 sm:p-7">
          <span
            aria-hidden
            className="flex h-10 w-10 items-center justify-center rounded-full bg-adey-petal font-extrabold"
          >
            {i + 1}
          </span>
          <h3 className="text-[1.375rem] font-bold">
            <span className="sr-only">Step {i + 1}: </span>
            {step.title}
          </h3>
          <p className="leading-relaxed text-adey-seed/80">{step.body}</p>
          <div className="mt-auto min-w-0">{step.example}</div>
        </li>
      ))}
    </ol>
  );
}
