# Build Adey's new mascot in Blender and add it to the landing page

Work on branch `frontend/AD-12`. Attach the reference image (yellow round plush face with paws resting on an edge) when you send this.

## Context
This repo (natnael340/Adey) is a Django backend plus a Next.js frontend in `frontend/`.
Adey is a chat assistant for business websites that answers customers from the business's own documents.
The brand is named after the Adey Abeba, a yellow Ethiopian flower.

The landing page (`frontend/app/page.tsx`) was just redesigned and currently has NO mascot.
The old 3D character is still in the repo but nothing uses it anymore. It was built procedurally in code
with three.js and @react-three/fiber, and its behaviour code is worth reusing:
- `frontend/app/components/landing/AdeyScene.tsx`: the scene, lighting, mood animation, pointer tracking, fidgets
- `frontend/app/components/landing/adey/*.tsx`: body parts made from scaled spheres
- `frontend/app/components/landing/AdeyCharacter.tsx`: the loader, with a WebGL check and a flat-logo fallback
- `frontend/app/components/landing/HeroDemo.tsx`: the hero chat demo; its phases ("waiting" | "thinking" | "answering" | "done") should drive the new mascot's mood

We are REPLACING that character. I didn't like it: it's too busy, and a ring of petals around a round face makes it look like a sun.

## The new character
Use the attached reference image for pose, proportions and feel, but make it clearly Adey:
- **Face and body only.** One soft, round, plush body, with two paws resting on an edge as if it's peeking over the bottom of the screen. No arms, legs or full body.
- **Tuft:** two or three Adey Abeba petals on top, tilted to one side, plus optionally one small green leaf. No full ring of petals: it must NOT read as a sun.
- **Colours** (brand, use exactly):
  - body and petals: Petal #F2C230
  - eyes: Seed #3A2614, with white highlights
  - leaf: Highland #1E4D3A
  - mouth: soft pink #F7A08C, with a darker inner mouth
  - cheeks: faint blush
- **Materials:** matte, soft plush look (Principled BSDF with sheen, low specular). Avoid the glossy emoji style.
- **Simple silhouette** that reads clearly at 100 to 130px tall.

## Blender deliverable
1. Save the source as `frontend/public/mascot/adey-mascot.blend`.
2. Keep the eyes, mouth, tuft and paws as separate objects or clearly named parts.
3. Add these shape keys, named exactly, exported as morph targets:
   - `blink`
   - `lookLeft`, `lookRight`, `lookUp` (eyes and highlights move)
   - `thinking` (eyes up and to the side, small "o" mouth)
   - `answering` (happy closed-arc eyes, open smile)
   - `squish` (body squashes down and widens, for a bounce)
4. Make the tuft a separate object or bone so it can sway.
5. Export to `frontend/public/mascot/adey-mascot.glb` (glTF binary, +Y up, applied transforms, compressed with Draco or meshopt). Target under 250 KB. Prefer no image textures; if you need them, use 512px at most.
6. If you script any of it in Blender Python, commit the script as `frontend/public/mascot/build_mascot.py` so it can be rebuilt.

## Web integration
1. Create `frontend/app/components/landing/AdeyMascot.tsx`. It loads the .glb with `useGLTF` from @react-three/drei: add that dependency, or use `GLTFLoader` directly if you'd rather not add drei.
2. Reuse the behaviour already in `AdeyScene.tsx`, ported to drive morph targets instead of procedural parts:
   - mood props idle, thinking and answering
   - pointer follow with a fallback to looking around
   - random idle fidgets, blinking every 3 to 6 seconds, the poke reaction on click
   - the `prefers-reduced-motion` handling (hold a still pose)
   - pausing when off screen
   - the NeutralToneMapping and RoomEnvironment lighting
3. Add a gentle idle motion: slow breathing (a light `squish`), a small tuft sway and the occasional blink.
4. Placement on the landing page (`frontend/app/page.tsx`):
   - fixed to the bottom centre of the viewport, always visible while scrolling
   - about 120px wide, with its paws resting on the bottom edge of the window, so the lower part of the body is cut off by the edge (peeking up)
   - `aria-hidden`, and it must not block clicks on the page beneath it except on the mascot itself
   - z-index above the page content but below the sticky header's mobile menu (the header is z-40)
5. Connect it to the hero chat demo: when a question chip is clicked in `HeroDemo`, the mascot goes thinking for about 1s, then answering (with one `squish` bounce), then idle about 1.2s later. Use shared state or a small context; don't duplicate timers.
6. Performance:
   - lazy-load the mascot after the page is interactive (`next/dynamic` with `ssr: false`, as `AdeyCharacter` did)
   - show a small static fallback (`frontend/public/mascot/adey-mascot.webp`, rendered from Blender) until the 3D is ready, and keep it if WebGL is unavailable
   - cap dpr at 1.75 and use `frameloop="demand"` when reduced motion is on
7. Delete the old character files (`AdeyScene.tsx`, `AdeyCharacter.tsx`, `adey/*`) once you've ported what you need from them.

## Check before you finish
- Run `npm run build` in `frontend/`. (`npm run lint` is currently broken by the `next/babel` entry in `.eslintrc.json`; that's a separate fix.)
- Run the dev server and check the landing page at 1440px and at 390px: the mascot peeks from the bottom centre, follows the pointer, blinks, and reacts to the hero chips; nothing on the page is covered so that it can't be clicked; the mobile menu still opens above it; it stays still with reduced motion on.
- Take screenshots of idle, thinking and answering, and tell me the final .glb size.
