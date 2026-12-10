"use client";

import React, { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import { cn } from "@/lib/utils";

export type Mood = "idle" | "thinking" | "answering";

// three.js only loads in the browser, after the page is interactive
const MascotScene = dynamic(() => import("./MascotScene"), { ssr: false });

const LEDGE_HEIGHT = 22;

function canRender3D() {
  try {
    const canvas = document.createElement("canvas");
    return Boolean(canvas.getContext("webgl2") ?? canvas.getContext("webgl"));
  } catch {
    return false;
  }
}

// Adey peeks over a small ledge at the bottom of the window, paws gripping its edge
export default function AdeyMascot({ mood }: { mood: Mood }) {
  const [supported, setSupported] = useState(false);
  const [animate, setAnimate] = useState(true);
  const [ready, setReady] = useState(false);
  // Ducks out of sight while the footer is on screen, so it doesn't cover the footer links
  const [tucked, setTucked] = useState(false);

  useEffect(() => {
    setSupported(canRender3D());
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    const sync = () => setAnimate(!reduced.matches);
    sync();
    reduced.addEventListener("change", sync);
    const footer = document.querySelector("footer");
    const observer = new IntersectionObserver(([entry]) => setTucked(entry.isIntersecting));
    if (footer) observer.observe(footer);
    return () => {
      reduced.removeEventListener("change", sync);
      observer.disconnect();
    };
  }, []);

  if (!supported) return null;

  return (
    // Above the page, below the header (z-40) and its menu; only the mascot itself takes clicks.
    // Nothing shows until the first 3D frame.
    <div
      aria-hidden
      className={cn(
        "pointer-events-none fixed bottom-0 left-1/2 z-30 w-[130px] -translate-x-1/2 sm:w-[160px] motion-safe:transition-[transform,opacity] motion-safe:duration-500",
        tucked && "translate-y-full",
        !ready && "opacity-0",
      )}
    >
      {/* The ledge Adey hides behind: drawn under the canvas, which cuts the head off at its top edge */}
      <div
        className="absolute bottom-0 left-1/2 w-[130%] -translate-x-1/2 border border-b-0 border-adey-mist/70 bg-adey-cream shadow-[0_-6px_14px_-10px_rgba(58,38,20,0.35)]"
        style={{ height: LEDGE_HEIGHT, borderRadius: "48px 48px 0 0 / 22px 22px 0 0" }}
      >
        {/* Contact shadows under the paws, once they've climbed up */}
        {[25.2, 74.8].map((x) => (
          <span
            key={x}
            className={cn(
              "absolute top-[9px] h-[10px] w-[17%] -translate-x-1/2 rounded-[50%] bg-[radial-gradient(closest-side,rgba(58,38,20,0.28),transparent)] motion-safe:transition-opacity motion-safe:delay-700 motion-safe:duration-300",
              !ready && "opacity-0",
            )}
            style={{ left: `${x}%` }}
          />
        ))}
      </div>
      <div className="pointer-events-auto relative aspect-[1/1.1]">
        <MascotScene mood={mood} animate={animate} ledge={LEDGE_HEIGHT} onReady={() => setReady(true)} />
      </div>
    </div>
  );
}
