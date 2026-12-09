"use client";

import React, { Suspense, useEffect, useLayoutEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { Canvas, useFrame, useLoader, useThree } from "@react-three/fiber";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import type { Mood } from "./AdeyMascot";

// Built by public/mascot/build_mascot.py
const MODEL = "/mascot/adey-mascot.glb";

type ParamType = {
  mood: Mood;
  // false under prefers-reduced-motion: Adey holds a still pose
  animate: boolean;
  onReady: () => void;
};

const INTRO_SECONDS = 0.9;
// Stop following a pointer that has been still this long and look around instead
const POINTER_SECONDS = 2.5;
const FIDGETS = ["tilt", "bounce", "tuft"] as const;
type Fidget = (typeof FIDGETS)[number];

const { damp, clamp, lerp } = THREE.MathUtils;
const now = () => performance.now() / 1000;
const easeOutBack = (x: number) => 1 + 2.2 * (x - 1) ** 3 + 1.2 * (x - 1) ** 2;
// 0 → 1 → 0 over `length` seconds after an event
const pulse = (since: number, length: number) => (since >= 0 && since < length ? Math.sin((since / length) * Math.PI) : 0);
const pick = <T,>(items: readonly T[], not?: T) => {
  const choices = items.filter((item) => item !== not);
  return choices[Math.floor(Math.random() * choices.length)];
};

// Pointer position relative to the canvas centre, -1..1 across the window, and when it last moved
function usePointer(enabled: boolean) {
  const canvas = useThree((s) => s.gl.domElement);
  const pointer = useRef({ x: 0, y: 0, at: -10 });
  useEffect(() => {
    if (!enabled) return;
    const move = (e: PointerEvent) => {
      const r = canvas.getBoundingClientRect();
      pointer.current.x = clamp((e.clientX - r.left - r.width / 2) / (window.innerWidth / 2), -1, 1);
      pointer.current.y = clamp((e.clientY - r.top - r.height / 2) / (window.innerHeight / 2), -1, 1);
      pointer.current.at = now();
    };
    window.addEventListener("pointermove", move, { passive: true });
    return () => window.removeEventListener("pointermove", move);
  }, [canvas, enabled]);
  return pointer;
}

function Studio() {
  const gl = useThree((s) => s.gl);
  const scene = useThree((s) => s.scene);
  // Layout effect so the first frame is already lit
  useLayoutEffect(() => {
    const pmrem = new THREE.PMREMGenerator(gl);
    const room = new RoomEnvironment();
    const env = pmrem.fromScene(room, 0.04).texture;
    scene.environment = env;
    // Dimmer, and turned so the room's ceiling light lands above-left of the face, not between the eyes
    scene.environmentIntensity = 0.75;
    scene.environmentRotation.set(-0.5, 0.6, 0);
    room.dispose();
    pmrem.dispose();
    return () => {
      scene.environment = null;
      env.dispose();
    };
  }, [gl, scene]);
  return (
    <>
      <directionalLight position={[-1, 5, 1.8]} intensity={2} />
      {/* Warm bounce from below, so the undersides stay yellow instead of going olive */}
      <directionalLight position={[0, -2, 3]} intensity={0.35} color="#FFE2A8" />
    </>
  );
}

function Mascot({ mood, animate, onReady }: ParamType) {
  const gltf = useLoader(GLTFLoader, MODEL, (loader) => loader.setMeshoptDecoder(MeshoptDecoder));
  const pointer = usePointer(animate);
  const invalidate = useThree((s) => s.invalidate);
  const root = useRef<THREE.Group>(null!);

  const meshes = useMemo(() => {
    const list: THREE.Mesh[] = [];
    gltf.scene.traverse((o) => (o as THREE.Mesh).isMesh && list.push(o as THREE.Mesh));
    return list;
  }, [gltf]);
  const tuft = useMemo(() => gltf.scene.getObjectByName("TuftPivot")!, [gltf]);
  // Each mesh only has the shape keys that move it
  const setMorph = (name: string, value: number) =>
    meshes.forEach((m) => {
      const i = m.morphTargetDictionary?.[name];
      if (i !== undefined) m.morphTargetInfluences![i] = value;
    });

  const timing = useRef({
    start: -1,
    nextBlink: 2.2,
    blinkAt: -10,
    bounceAt: -10,
    pokeAt: -10,
    fidget: "tilt" as Fidget,
    fidgetAt: -10,
    nextFidget: 6,
    glance: { x: 0, y: 0, until: 0 },
    hover: false,
    look: { x: 0, y: 0 },
    think: 0,
    happy: 0,
    ready: false,
  });

  useEffect(() => {
    if (mood === "answering") timing.current.bounceAt = now();
    invalidate();
  }, [mood, invalidate]);

  useFrame((_, dt) => {
    const t = now();
    const k = timing.current;
    if (k.start < 0) k.start = t;
    // With reduced motion every value jumps straight to its target
    const ease = (from: number, to: number, lambda: number) => (animate ? damp(from, to, lambda, dt) : to);
    const sinceFidget = t - k.fidgetAt;
    const fidgeting = (kind: Fidget, length: number) => (k.fidget === kind && sinceFidget < length ? sinceFidget : -1);

    // Now and then, while nothing else is going on, do something small
    if (animate && mood === "idle" && !k.hover && t - k.start > k.nextFidget) {
      k.fidget = pick(FIDGETS, k.fidget);
      k.fidgetAt = t;
      k.nextFidget = t - k.start + 5 + Math.random() * 5;
      if (k.fidget === "bounce") k.bounceAt = t;
    }

    // Intro: peeks up from below the edge
    const intro = animate ? clamp((t - k.start) / INTRO_SECONDS, 0, 1) : 1;
    root.current.position.y = -1.4 * (1 - easeOutBack(intro));

    // Breathing, plus a squash-and-stretch wobble after a bounce (negative squish stretches)
    const sinceBounce = t - k.bounceAt;
    const wobble = sinceBounce >= 0 && sinceBounce < 1.2 ? 0.7 * Math.exp(-sinceBounce * 4) * Math.sin(sinceBounce * 16) : 0;
    setMorph("squish", animate ? 0.12 * (0.5 + 0.5 * Math.sin(t * 1.6)) + wobble : 0);

    // Where to look: the pointer while it moves, otherwise glance around and back at the visitor
    const following = animate && t - pointer.current.at < POINTER_SECONDS;
    if (animate && !following && t > k.glance.until) {
      const atVisitor = Math.random() < 0.4;
      k.glance.x = atVisitor ? 0 : (Math.random() - 0.5) * 1.6;
      k.glance.y = atVisitor ? 0 : (Math.random() - 0.8) * 0.9;
      k.glance.until = t + 1.2 + Math.random() * 2.3;
    }
    k.think = ease(k.think, mood === "thinking" ? 1 : 0, 6);
    k.look.x = ease(k.look.x, following ? pointer.current.x : k.glance.x, 10);
    k.look.y = ease(k.look.y, following ? pointer.current.y : k.glance.y, 10);
    const free = 1 - k.think;
    setMorph("lookRight", Math.max(k.look.x, 0) * free);
    setMorph("lookLeft", Math.max(-k.look.x, 0) * free);
    setMorph("lookUp", Math.max(-k.look.y, 0) * free);
    setMorph("thinking", k.think);

    // Happy (closed-arc eyes, open smile) while answering, hovered or just poked
    k.happy = ease(k.happy, mood === "answering" || k.hover || t - k.pokeAt < 0.9 ? 1 : 0, 10);
    setMorph("answering", k.happy);

    // Blink every 3–6s, sometimes twice
    if (animate && t - k.start > k.nextBlink) {
      k.blinkAt = t;
      k.nextBlink = t - k.start + (Math.random() < 0.2 ? 0.25 : 3 + Math.random() * 3);
    }
    setMorph("blink", pulse(t - k.blinkAt, 0.16) * (1 - k.happy));

    // The body turns a little toward what it looks at, tilts when thinking or fidgeting
    const tilt = pulse(fidgeting("tilt", 1.8), 1.8) * 0.15;
    root.current.rotation.set(k.look.y * 0.08 * intro, k.look.x * 0.22 * intro, -k.look.x * 0.04 + 0.1 * k.think + tilt);

    // Tuft: a slow sway, faster while thinking or shaking, a flutter when poked
    const shake = Math.max(k.think, fidgeting("tuft", 1.6) >= 0 ? 1 : 0);
    const sincePoke = t - k.pokeAt;
    tuft.rotation.z = animate
      ? (0.04 + 0.08 * shake) * Math.sin(t * (1.6 + 4 * shake)) +
        (sincePoke < 1.5 ? 0.15 * Math.exp(-sincePoke * 4) * Math.sin(sincePoke * 25) : 0)
      : 0;

    if (!k.ready) {
      k.ready = true;
      onReady();
    }
  });

  const poke = () => {
    timing.current.pokeAt = timing.current.bounceAt = now();
    invalidate();
  };
  const hover = (on: boolean) => {
    timing.current.hover = on;
    document.body.style.cursor = on ? "pointer" : "";
    invalidate();
  };

  return (
    <group ref={root} onPointerDown={poke} onPointerOver={() => hover(true)} onPointerOut={() => hover(false)}>
      <primitive object={gltf.scene} />
    </group>
  );
}

export default function MascotScene({ mood, animate, onReady }: ParamType) {
  return (
    <Canvas
      frameloop={animate ? "always" : "demand"}
      dpr={[1, 1.75]}
      // Matches the camera in build_mascot.py, so the paws sit on the bottom edge like the fallback image.
      // An explicit rotation stops R3F aiming the camera at the origin.
      camera={{ fov: 30, position: [0, 0.62, 6.2], rotation: [0, 0, 0] }}
      gl={{ alpha: true, antialias: true }}
      onCreated={({ gl }) => {
        // Neutral keeps Petal and Seed close to their brand values
        gl.toneMapping = THREE.NeutralToneMapping;
      }}
      style={{ position: "absolute", inset: 0 }}
    >
      <Studio />
      <Suspense fallback={null}>
        <Mascot mood={mood} animate={animate} onReady={onReady} />
      </Suspense>
    </Canvas>
  );
}
