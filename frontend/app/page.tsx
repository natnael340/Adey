import React from "react";
import Link from "next/link";
import { getServerSession } from "next-auth";
import { CalendarCheck, Check, CircleHelp, FileText, Package, UserRoundCheck } from "lucide-react";
import { authOptions } from "../pages/api/auth/[...nextauth]";
import { brandFonts } from "./fonts";
import { cn } from "@/lib/utils";
import HeroDemo from "./components/landing/HeroDemo";
import SetupSequence from "./components/landing/SetupSequence";
import SourceGrid from "./components/landing/SourceGrid";
import LandingPricing from "./components/landing/LandingPricing";
import Button, { focusRing } from "./components/brand/Button";
import Section from "./components/brand/Section";

// Edge to edge with a fluid gutter (--gutter, globals.css): no centred max-width column
const shell = "px-[var(--gutter)]";

const navLink = cn(
  "rounded-control font-medium hover:underline hover:underline-offset-[3px]",
  focusRing(),
);

// Icon beside the text on phones, so five cards don't make a long column; stacked from sm up
const job =
  "reveal grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 rounded-2xl px-5 py-5 sm:flex sm:flex-col sm:gap-3 sm:px-6 sm:py-7";

const JOBS = [
  {
    icon: FileText,
    title: "Answers from your documents",
    body: "Returns, prices, opening hours. Every answer cites the page it came from.",
  },
  {
    icon: Package,
    title: "Checks orders and stock",
    body: "Connect your API and Adey looks things up while the customer waits.",
  },
  {
    icon: CalendarCheck,
    title: "Books appointments",
    body: "Finds a free slot in your Google Calendar and sends the invitation.",
  },
  {
    icon: UserRoundCheck,
    title: "Hands over to your team",
    body: "When someone asks for a person, your team gets the chat with everything said so far.",
  },
];

const INBOX = [
  { question: "Can I return a laptop I opened?", status: "Answered" },
  { question: "Where is order 4471?", status: "Answered" },
  { question: "Can I talk to a person?", status: "With Maya" },
  { question: "Do you ship to Kenya?", status: "Not in your files" },
];

const FAQ = [
  {
    q: "What happens when Adey doesn’t know?",
    a: "It says so instead of guessing, offers to hand the chat to your team, and lists the question in your inbox so you can add a document that covers it.",
  },
  { q: "Which files can I upload?", a: "PDF, CSV, Markdown, JSON, HTML and plain text." },
  {
    q: "Will it work on my website builder?",
    a: "If you can add code to your site’s head, yes. Adey only runs on the addresses you list.",
  },
  {
    q: "Can I make it look like my brand?",
    a: "Yes. Set the assistant’s name, greeting and widget colours from your dashboard.",
  },
];

export default async function Home() {
  const session = await getServerSession(authOptions);

  return (
    // Root is <main>, not <div>: the chat widget prepends a <div> to <body> before hydration.
    // A light page in the Adey Abeba's colours: Petal and Seed lead, Highland is kept for accents
    <main className={cn(brandFonts, "min-h-screen bg-adey-paper font-grotesk text-adey-seed antialiased")}>
      <header className="sticky top-0 z-40 border-b border-adey-mist bg-adey-paper">
        <div className={cn(shell, "flex min-h-[4.5rem] flex-wrap items-center justify-between gap-x-6 gap-y-2 py-2")}>
          <Link href="/" className={cn("rounded-control", focusRing())}>
            <img src="/brand/adey-lockup-horizontal.svg" alt="Adey" className="h-8 w-auto" />
          </Link>
          <nav aria-label="Main" className="flex flex-wrap items-center gap-x-6 gap-y-2">
            <a href="#how" className={cn(navLink, "hidden lg:inline")}>
              How it works
            </a>
            <a href="#sources" className={cn(navLink, "hidden lg:inline")}>
              Sources
            </a>
            <a href="#pricing" className={cn(navLink, "hidden md:inline")}>
              Pricing
            </a>
            <a href="#faq" className={cn(navLink, "hidden lg:inline")}>
              Questions
            </a>
            {session ? (
              <Link href="/dashboard" className={navLink}>
                Dashboard
              </Link>
            ) : (
              <Link href="/auth/login" className={navLink}>
                Sign in
              </Link>
            )}
            <Button href="/auth/signup" className="hidden md:inline-flex">
              Create your assistant
            </Button>
          </nav>
        </div>
      </header>

      <section aria-label="Adey" className={cn(shell, "overflow-hidden bg-adey-cream")}>
        <HeroDemo>
          <h1 className="max-w-[12ch] text-balance text-[13vw] font-extrabold leading-[0.95] tracking-[-0.03em] sm:text-[clamp(3.5rem,6vw,5.75rem)]">
            Answers from your own files
          </h1>
          <p className="mt-7 max-w-[46ch] text-lg text-adey-seed/80 sm:text-xl">
            Adey reads your price lists, policies and FAQs, answers customers at any hour, checks orders, books
            appointments, and shows where every answer came from.
          </p>
          <div className="mt-9 flex flex-wrap gap-3">
            <Button href="/auth/signup">Create your assistant</Button>
            <Button href="#how" variant="secondary">
              See how it works
            </Button>
          </div>
        </HeroDemo>
      </section>

      <div className={cn(shell, "bg-adey-paper")}>
        <Section
          id="how"
          title="What Adey does"
          rule={<p>One assistant for the questions your front desk answers every day.</p>}
        >
          <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2 sm:gap-5 xl:grid-cols-5">
            {JOBS.map(({ icon: Icon, title, body }) => (
              <li key={title} className={cn(job, "bg-adey-meadow")}>
                <Icon aria-hidden className="row-span-2 h-7 w-7 text-adey-highland sm:h-8 sm:w-8" strokeWidth={1.8} />
                <h3 className="text-lg font-bold sm:text-xl">{title}</h3>
                <p className="leading-relaxed text-adey-seed/80">{body}</p>
              </li>
            ))}
            <li className={cn(job, "bg-adey-wheat")}>
              <CircleHelp aria-hidden className="row-span-2 h-7 w-7 sm:h-8 sm:w-8" strokeWidth={1.8} />
              <h3 className="text-lg font-bold sm:text-xl">Says when it doesn’t know</h3>
              <p className="leading-relaxed text-adey-seed/80">
                No guessing. If your files don’t cover it, Adey says so and offers a person.
              </p>
            </li>
          </ul>
        </Section>
      </div>

      <div className={cn(shell, "bg-adey-meadow")}>
        <Section
          id="sources"
          title="Where answers come from"
          rule={<p>Adey answers only from what you give it, and shows the exact passage it used.</p>}
        >
          <SourceGrid />
        </Section>
      </div>

      <div className={cn(shell, "bg-adey-paper")}>
        <section
          id="inbox"
          aria-labelledby="inbox-title"
          className="grid items-center gap-10 py-16 sm:py-24 lg:grid-cols-2 lg:gap-16 lg:py-32"
        >
          <div className="reveal">
            <h2
              id="inbox-title"
              className="max-w-[16ch] text-balance text-4xl font-extrabold leading-[1.05] tracking-[-0.03em] lg:text-5xl"
            >
              See what customers ask, and what Adey missed
            </h2>
            <p className="mt-6 max-w-[46ch] text-lg text-adey-seed/80">
              Every conversation lands in one inbox. Questions your files didn’t cover are grouped, so you know
              exactly which document to add next.
            </p>
            <ul className="mt-7 space-y-3.5 text-lg">
              {[
                "Read any chat and take it over",
                "Test answers before your site goes live",
                "Match the widget to your brand colours",
              ].map((point) => (
                <li key={point} className="flex gap-3">
                  <Check aria-hidden className="mt-0.5 h-6 w-6 shrink-0 text-adey-highland" strokeWidth={2.2} />
                  {point}
                </li>
              ))}
            </ul>
          </div>

          <div data-ui className="reveal space-y-4 rounded-[1.25rem] bg-adey-meadow p-6">
            <div className="overflow-hidden rounded-2xl bg-adey-paper">
              <p className="flex justify-between border-b border-adey-mist px-5 py-3.5 font-bold">
                Conversations <span className="text-sm font-medium text-adey-seed/80">Today</span>
              </p>
              <ul className="divide-y divide-adey-meadow text-sm">
                {INBOX.map(({ question, status }) => (
                  <li key={question} className="flex justify-between gap-3 px-5 py-3">
                    <span className="min-w-0">{question}</span>
                    <span
                      className={cn(
                        "shrink-0 font-medium",
                        status === "Answered" && "text-adey-highland",
                        status === "With Maya" && "rounded-control bg-adey-petal px-2",
                        status === "Not in your files" && "text-adey-alert",
                      )}
                    >
                      {status}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-adey-paper p-5">
              <div>
                <p className="font-bold">Asked 6 times, not covered</p>
                <p className="mt-1 text-sm text-adey-seed/80">International shipping</p>
              </div>
              <span className="inline-flex min-h-11 items-center rounded-control bg-adey-highland px-4 text-sm font-bold text-adey-paper">
                Add a document
              </span>
            </div>
          </div>
        </section>
      </div>

      <div className={cn(shell, "bg-adey-meadow")}>
        <Section
          id="setup"
          title="Live on your site in three steps"
          rule={<p>No code until the last step, and then it’s two lines.</p>}
        >
          <SetupSequence />
        </Section>
      </div>

      <div className={cn(shell, "bg-adey-paper")}>
        <LandingPricing />

        <section id="faq" aria-labelledby="faq-title" className="mx-auto max-w-[50rem] pb-16 pt-4 sm:pb-24 sm:pt-8 lg:pb-32">
          <h2 id="faq-title" className="mb-6 text-3xl font-extrabold tracking-[-0.02em]">
            Questions
          </h2>
          {FAQ.map(({ q, a }, i) => (
            <details
              key={q}
              open={i === 0}
              className="group border-t border-adey-mist py-5 last:border-b"
            >
              <summary
                className={cn(
                  "flex cursor-pointer list-none items-center justify-between gap-4 rounded-control text-lg font-bold [&::-webkit-details-marker]:hidden",
                  focusRing(),
                )}
              >
                {q}
                <span aria-hidden className="text-2xl font-normal transition-transform group-open:rotate-45">
                  +
                </span>
              </summary>
              <p className="mt-3 max-w-[60ch] leading-relaxed text-adey-seed/80">{a}</p>
            </details>
          ))}
        </section>
      </div>

      <div className={cn(shell, "bg-adey-wheat")}>
        <section
          id="start"
          aria-labelledby="start-title"
          className="flex flex-wrap items-end justify-between gap-8 border-b border-adey-seed/15 py-16 sm:py-24 lg:py-28"
        >
          <div className="reveal">
            <h2
              id="start-title"
              className="max-w-[14ch] text-balance text-[2.75rem] font-extrabold leading-none tracking-[-0.03em] sm:text-5xl lg:text-7xl"
            >
              Start with one document
            </h2>
            <p className="mt-5 max-w-[44ch] text-lg text-adey-seed/80">
              Upload your returns policy or price list and ask Adey about it before it goes on your site.
            </p>
          </div>
          <Button href="/auth/signup" variant="dark" className="w-full px-7 py-4 text-lg sm:w-auto">
            Create your assistant
          </Button>
        </section>

        <footer className="flex flex-col gap-6 py-10 sm:flex-row sm:items-center sm:justify-between">
          <img src="/brand/adey-lockup-horizontal.svg" alt="Adey" className="h-8 w-auto self-start" />
          <nav aria-label="Footer" className="flex flex-wrap gap-x-6 gap-y-2">
            <Link href="/features" className={navLink}>
              Features
            </Link>
            <Link href="/privacy" className={navLink}>
              Privacy
            </Link>
            <Link href="/tos" className={navLink}>
              Terms
            </Link>
            <a href="https://github.com/natnael340/Adey" className={navLink}>
              GitHub
            </a>
          </nav>
          <p className="text-adey-seed/80">© {new Date().getFullYear()} Adey</p>
        </footer>
      </div>
    </main>
  );
}
