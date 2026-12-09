"use client";

import React, { useEffect, useState } from "react";
import dynamic from "next/dynamic";
import { cn } from "@/lib/utils";

export type Mood = "idle" | "thinking" | "answering";

// three.js only loads in the browser, after the page is interactive
const MascotScene = dynamic(() => import("./MascotScene"), { ssr: false });

function canRender3D() {
  try {
    const canvas = document.createElement("canvas");
    return Boolean(canvas.getContext("webgl2") ?? canvas.getContext("webgl"));
  } catch {
    return false;
  }
}

// Adey peeks over the bottom edge of the window, paws on the edge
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

  return (
    // Above the page, below the header (z-40) and its menu; only the mascot itself takes clicks.
    // translate-y: the paws sit 4% above the frame bottom, so this rests them on the window edge
    <div
      aria-hidden
      className={cn(
        "pointer-events-none fixed bottom-0 left-1/2 z-30 aspect-[1/1.1] w-[130px] -translate-x-1/2 sm:w-[160px] motion-safe:transition-transform motion-safe:duration-500",
        tucked ? "translate-y-full" : "translate-y-[4%]",
      )}
    >
      {/* Rendered from the same Blender camera; holds the spot until the scene runs, and stays without WebGL */}
      <img
        src="/mascot/adey-mascot.webp"
        alt=""
        className={cn("absolute inset-0 h-full w-full motion-safe:transition-opacity motion-safe:duration-300", ready && "opacity-0")}
      />
      {supported && (
        <div className="pointer-events-auto absolute inset-0">
          <MascotScene mood={mood} animate={animate} onReady={() => setReady(true)} />
        </div>
      )}
    </div>
  );
}
