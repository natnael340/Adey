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
  // Height of the ledge at the canvas bottom, in CSS px: the head is cut off at its top edge, the paws grip it
  ledge: number;
  onReady: () => void;
};

// The camera in build_mascot.py, looking straight ahead; only its height changes, with the ledge
const CAMERA = new THREE.Vector3(0, 0.625, 4.77);
const FOV = 30;
// Middle of the paws, in the model (y up)
const PAW = new THREE.Vector3(0, -0.36, 0.705);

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

// Camera height that puts the paws' middle on the ledge's top edge, `ledge` px above the canvas bottom
function cameraY(ledge: number, height: number) {
  const halfView = (CAMERA.z - PAW.z) * Math.tan(THREE.MathUtils.degToRad(FOV / 2));
  return PAW.y + halfView - (2 * halfView * ledge) / height;
}

// Keeps what the camera sees above the screen row `px` up from the canvas bottom: a plane through the camera
function ledgeClip(camera: THREE.Vector3, px: number, height: number) {
  const slope = (-1 + (2 * px) / height) * Math.tan(THREE.MathUtils.degToRad(FOV / 2));
  const normal = new THREE.Vector3(0, 1, slope).normalize();
  return new THREE.Plane(normal, -normal.dot(camera));
}

function Mascot({ mood, animate, ledge, onReady }: ParamType) {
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
  // Pivots on the screen edge and carries the face and hair; the paws stay put
  const head = useMemo(() => gltf.scene.getObjectByName("Head")!, [gltf]);

  // Everything but the paws hides behind the ledge. Body and paws share a material, so the head gets its own copies.
  const height = useThree((s) => s.size.height);
  const camera = useThree((s) => s.camera);
  const dpr = useThree((s) => s.viewport.dpr);
  const clip = useMemo(() => new THREE.Plane(), []);
  useLayoutEffect(() => {
    head.traverse((o) => {
      const mesh = o as THREE.Mesh;
      if (!mesh.isMesh || mesh.userData.clipped) return;
      mesh.material = (mesh.material as THREE.Material).clone();
      (mesh.material as THREE.Material).clippingPlanes = [clip];
      mesh.userData.clipped = true;
    });
  }, [head, clip]);
  useLayoutEffect(() => {
    camera.position.y = cameraY(ledge, height);
    // On a whole pixel row: a cut through the middle of one leaves a row of flickering specks
    clip.copy(ledgeClip(camera.position, Math.round(ledge * dpr) / dpr, height));
    invalidate();
  }, [camera, clip, ledge, height, dpr, invalidate]);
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

    // Breathing, plus a squash-and-stretch wobble after a bounce (negative squash stretches)
    const sinceBounce = t - k.bounceAt;
    const wobble = sinceBounce >= 0 && sinceBounce < 1.2 ? 0.7 * Math.exp(-sinceBounce * 4) * Math.sin(sinceBounce * 16) : 0;
    const squash = animate ? 0.12 * (0.5 + 0.5 * Math.sin(t * 1.6)) + wobble : 0;
    head.scale.set(1 + 0.07 * squash, 1 - 0.12 * squash, 1 + 0.07 * squash);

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

    // The head turns a little toward what it looks at, tilts when thinking or fidgeting
    const tilt = pulse(fidgeting("tilt", 1.8), 1.8) * 0.15;
    head.rotation.set(k.look.y * 0.08 * intro, k.look.x * 0.22 * intro, -k.look.x * 0.04 + 0.1 * k.think + tilt);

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

export default function MascotScene({ mood, animate, ledge, onReady }: ParamType) {
  return (
    <Canvas
      frameloop={animate ? "always" : "demand"}
      // The screen's own pixel ratio, so the browser never rescales the cut along the ledge; the canvas is tiny
      dpr={[1, 3]}
      // An explicit rotation stops R3F aiming the camera at the origin.
      camera={{ fov: FOV, position: CAMERA.toArray(), rotation: [0, 0, 0] }}
      gl={{ alpha: true, antialias: true }}
      onCreated={({ gl }) => {
        // Neutral keeps Petal and Seed close to their brand values
        gl.toneMapping = THREE.NeutralToneMapping;
        gl.localClippingEnabled = true;
      }}
      style={{ position: "absolute", inset: 0 }}
    >
      <Studio />
      <Suspense fallback={null}>
        <Mascot mood={mood} animate={animate} ledge={ledge} onReady={onReady} />
      </Suspense>
    </Canvas>
  );
}
