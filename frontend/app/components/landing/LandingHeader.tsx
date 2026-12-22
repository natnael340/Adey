"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { Menu, X } from "lucide-react";
import { cn } from "@/lib/utils";
import Button, { focusRing } from "../brand/Button";

const LINKS = [
  { href: "#how", label: "How it works" },
  { href: "#sources", label: "Sources" },
  { href: "#pricing", label: "Pricing" },
  { href: "#faq", label: "Questions" },
];

const navLink = cn(
  "rounded-control font-medium hover:underline hover:underline-offset-[3px]",
  focusRing(),
);

// Same cream as the hero, with no rule between them, so the two read as one band.
// Below lg the links fold into a menu instead of wrapping onto a second line.
export default function LandingHeader({ signedIn }: { signedIn: boolean }) {
  const [open, setOpen] = useState(false);
  const close = () => setOpen(false);
  const account = signedIn
    ? { href: "/dashboard", label: "Dashboard" }
    : { href: "/auth/login", label: "Sign in" };

  // Escape closes the menu; growing past lg closes it too, so it doesn't reappear stale
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close();
    const wide = window.matchMedia("(min-width: 1024px)");
    const onWide = () => wide.matches && close();
    window.addEventListener("keydown", onKey);
    wide.addEventListener("change", onWide);
    return () => {
      window.removeEventListener("keydown", onKey);
      wide.removeEventListener("change", onWide);
    };
  }, [open]);

  return (
    <header className="sticky top-0 z-40 bg-adey-cream px-[var(--gutter)]">
      <div className="flex min-h-[4.5rem] items-center justify-between gap-6">
        <Link href="/" className={cn("rounded-control", focusRing())}>
          <img src="/brand/adey-lockup-horizontal.svg" alt="Adey" className="h-8 w-auto" />
        </Link>

        <nav aria-label="Main" className="hidden items-center gap-6 lg:flex">
          {LINKS.map((l) => (
            <a key={l.href} href={l.href} className={navLink}>
              {l.label}
            </a>
          ))}
          <Link href={account.href} className={navLink}>
            {account.label}
          </Link>
          <Button href="/auth/signup">Create your assistant</Button>
        </nav>

        <button
          type="button"
          aria-label="Menu"
          aria-expanded={open}
          aria-controls="mobile-menu"
          onClick={() => setOpen((o) => !o)}
          className={cn(
            "inline-flex h-11 w-11 items-center justify-center rounded-control border-[1.5px] border-adey-seed/25 lg:hidden",
            focusRing(),
          )}
        >
          {open ? <X aria-hidden className="h-5 w-5" /> : <Menu aria-hidden className="h-5 w-5" />}
        </button>
      </div>

      {open && (
        <nav id="mobile-menu" aria-label="Main" className="flex flex-col pb-6 lg:hidden">
          {[...LINKS, account].map((l) =>
            l.href.startsWith("#") ? (
              <a key={l.href} href={l.href} onClick={close} className={cn(navLink, "border-b border-adey-mist py-3.5 text-lg")}>
                {l.label}
              </a>
            ) : (
              <Link key={l.href} href={l.href} onClick={close} className={cn(navLink, "border-b border-adey-mist py-3.5 text-lg")}>
                {l.label}
              </Link>
            ),
          )}
          <Button href="/auth/signup" className="mt-5 w-full" onClick={close}>
            Create your assistant
          </Button>
        </nav>
      )}
    </header>
  );
}
