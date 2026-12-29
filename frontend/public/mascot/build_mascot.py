"""Builds Adey's mascot: a round plush face with a petal tuft, peeking over an edge with its paws.

Headless:  Blender -b --factory-startup -P build_mascot.py -- /path/to/raw.glb
then:      npx @gltf-transform/cli resample raw.glb resampled.glb
           npx @gltf-transform/cli meshopt resampled.glb adey-mascot.glb   (quantize + meshopt, under 250 KB)

Animation clips (glTF animations, 30 fps), built by animate():
  loops: idle, listening, thinking, speaking, searching, sleepy
  once, then hold the last frame: peek_in, peek_out, happy, confused, wave, nod, surprised, concerned
  blink: play additively (THREE.AnimationUtils.makeClipAdditive) over any other clip
Rig nodes: Head (face, body and hair, pivots on the ledge), PawLeft, PawRight, TuftPivot (hair).
Face shape keys on Eyes, Brows and Mouth: see FACE_KEYS.

Blender is Z up and the face looks down -Y; the glTF export turns that into Y up, facing +Z.
"""
import math
import os
import sys
import tempfile

import bmesh
import bpy
from mathutils import Euler, Vector

HERE = os.path.dirname(os.path.abspath(__file__))

# Body ellipsoid radii; every face feature is wrapped onto this surface
SX, SY, SZ = 1.06, 0.85, 0.9
# The window ledge Adey peeks over: the paws rest on it, the camera frame ends on it,
# and the Head pivots on it (rig()) so the paws stay planted. The rest of the round body hides behind it.
EDGE = -0.42
PAW_FRONT = -0.87
# Straight ahead, with the frame's bottom on EDGE at the paws' front. MascotScene.tsx uses it as (x, z, -y)
CAM_DISTANCE = 3.9
CAMERA = (0, PAW_FRONT - CAM_DISTANCE, EDGE + CAM_DISTANCE * math.tan(math.radians(15)))
# smile: the open, excited smile; the basis is a small relaxed one
FACE_KEYS = ["blink", "lookLeft", "lookRight", "lookUp", "thinking", "answering", "smile",
             "surprised", "concerned", "confused", "sleepy", "talk"]

COLORS = {
    "Petal": "#F2C230",
    "Seed": "#3A2614",
    "Iris": "#3A2614",
    "IrisGlow": "#8A5A2B",
    "Highland": "#1E4D3A",
    "Mouth": "#F7A08C",
    "MouthInner": "#7A2A22",
    "Highlight": "#FFFFFF",
    "Cheek": "#F4876E",
    # a deeper Petal, for the soft shading just around the mouth
    "MouthShade": "#B98A1E",
}


def srgb(hex_color, alpha=1.0):
    to_linear = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return tuple(to_linear(int(hex_color[i : i + 2], 16) / 255) for i in (1, 3, 5)) + (alpha,)


def material(name, rough=0.75, sheen=0.0, spec=0.25, emit=0.0, sss=0.0, vertex_alpha=False, vertex_color=False):
    m = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    if hasattr(m, "use_nodes"):
        m.use_nodes = True
    color = srgb(COLORS[name])
    m.diffuse_color = color
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = color
    p.inputs["Roughness"].default_value = rough
    p.inputs["Sheen Weight"].default_value = sheen
    p.inputs["Sheen Roughness"].default_value = 0.5
    p.inputs["Specular IOR Level"].default_value = spec
    if sss:
        p.inputs["Subsurface Weight"].default_value = sss
        p.inputs["Subsurface Radius"].default_value = (1.0, 0.5, 0.25)
        p.inputs["Subsurface Scale"].default_value = 0.1
    if emit:
        p.inputs["Emission Color"].default_value = color
        p.inputs["Emission Strength"].default_value = emit
    if vertex_color and "Color Attribute" not in m.node_tree.nodes:
        attr = m.node_tree.nodes.new("ShaderNodeVertexColor")
        attr.layer_name = "Col"
        m.node_tree.links.new(attr.outputs["Color"], p.inputs["Base Color"])
    if vertex_alpha and "Color Attribute" not in m.node_tree.nodes:
        attr = m.node_tree.nodes.new("ShaderNodeVertexColor")
        attr.layer_name = "Col"
        # colour and alpha both come from the attribute: the glTF exporter drops alpha on its own
        m.node_tree.links.new(attr.outputs["Color"], p.inputs["Base Color"])
        m.node_tree.links.new(attr.outputs["Alpha"], p.inputs["Alpha"])
        m.surface_render_method = "BLENDED"
    return m


def materials():
    return {
        # a faint warm glow stands in for subsurface scattering, which glTF and three.js can't do cheaply
        "Petal": material("Petal", rough=0.55, sheen=0.1, spec=0.25, emit=0.12, sss=0.3),
        "Seed": material("Seed", rough=0.4, spec=0.2),
        "Iris": material("Iris", rough=0.35, spec=0.22, vertex_color=True),
        "Highland": material("Highland", rough=0.7, sheen=0.4),
        "Mouth": material("Mouth", rough=0.6),
        "MouthInner": material("MouthInner", rough=0.7),
        "Highlight": material("Highlight", rough=0.3, emit=1.0),
        "Cheek": material("Cheek", rough=0.9, vertex_alpha=True),
        "MouthShade": material("MouthShade", rough=0.9, vertex_alpha=True),
    }


# ---------- geometry helpers ----------

def unit_sphere(segments=24, rings=16):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=segments, v_segments=rings, radius=1)
    bm.verts.index_update()
    verts = [v.co.copy() for v in bm.verts]
    faces = [tuple(v.index for v in f.verts) for f in bm.faces]
    bm.free()
    return verts, faces


def disc(rim, rings=4):
    """Centre plus concentric copies of `rim` (counter-clockwise (x, z) points), so it can bend over the face.
    Any rim with the same point count gives the same topology, which is what shape keys need."""
    n = len(rim)
    cx = sum(x for x, _ in rim) / n
    cz = sum(z for _, z in rim) / n
    pts = [(cx, cz)]
    for r in range(1, rings + 1):
        s = r / rings
        pts += [(cx + (x - cx) * s, cz + (z - cz) * s) for x, z in rim]
    faces = [(0, 1 + i, 1 + (i + 1) % n) for i in range(n)]
    for r in range(rings - 1):
        a, b = 1 + r * n, 1 + (r + 1) * n
        faces += [(a + i, b + i, b + (i + 1) % n, a + (i + 1) % n) for i in range(n)]
    return pts, faces


def ellipse(cx, cz, rx, rz, n=32):
    return [(cx + rx * math.cos(2 * math.pi * i / n), cz + rz * math.sin(2 * math.pi * i / n)) for i in range(n)]


def surface_y(x, z):
    return -SY * math.sqrt(max(1 - (x / SX) ** 2 - (z / SZ) ** 2, 0))


def wrap(x, z, d):
    """A point on the face: d is how far behind (+) or in front of (-) the body surface it sits."""
    return Vector((x, surface_y(x, z) + d, z))


def face_part(shape, faces, mat):
    """shape(key) -> [(x, z, d)] for None (basis) and each face key"""
    base = [wrap(*p) for p in shape(None)]
    keys = {k: [wrap(*p) for p in shape(k)] for k in FACE_KEYS}
    keys = {k: v for k, v in keys.items() if v != base}
    return {"base": base, "faces": faces, "mat": mat, "keys": keys}


def solid_part(verts, faces, mat):
    return {"base": verts, "faces": faces, "mat": mat, "keys": {}}


def build(name, parts, origin=(0, 0, 0), colors=None, recalc=True):
    """Joins parts into one object, with Basis and the face keys the parts define (squash and stretch is the rig's)"""
    origin = Vector(origin)
    coords, faces, mat_index, mats = [], [], [], []
    names = [k for k in FACE_KEYS if any(k in p["keys"] for p in parts)]
    keys = {k: [] for k in names}
    for p in parts:
        offset = len(coords)
        coords += p["base"]
        faces += [tuple(i + offset for i in f) for f in p["faces"]]
        if p["mat"] not in mats:
            mats.append(p["mat"])
        mat_index += [mats.index(p["mat"])] * len(p["faces"])
        for k in names:
            keys[k] += p["keys"].get(k, p["base"])

    me = bpy.data.meshes.new(name)
    me.from_pydata([c - origin for c in coords], [], faces)
    for m in mats:
        me.materials.append(m)
    me.polygons.foreach_set("material_index", mat_index)
    if recalc:
        bm = bmesh.new()
        bm.from_mesh(me)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(me)
        bm.free()
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    if colors:
        attr = me.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
        attr.data.foreach_set("color", [c for rgba in colors for c in rgba])
    me.update()

    obj = bpy.data.objects.new(name, me)
    obj.location = origin
    bpy.context.scene.collection.objects.link(obj)
    if names:
        obj.shape_key_add(name="Basis", from_mix=False)
    for k in names:
        sk = obj.shape_key_add(name=k, from_mix=False)
        sk.data.foreach_set("co", [c for v in keys[k] for c in (v - origin)])
        sk.value = 0
    return obj


# ---------- the character ----------

def body(M):
    verts, faces = unit_sphere(64, 32)
    verts = [Vector((v.x * SX, v.y * SY, v.z * SZ)) for v in verts]
    return build("Body", [solid_part(verts, faces, M["Petal"])])


def paw_center(side):
    return side * 0.64, PAW_FRONT + 0.165, EDGE + 0.06


def paws(M):
    """Left and right hands as seen from the front, each its own mesh so it can be animated on its own"""
    hands = []
    verts, faces = unit_sphere(48, 24)
    for side, name in ((-1, "PawLeftMesh"), (1, "PawRightMesh")):
        # Soft rounded mittens at the head's lower corners, the front dipping a little as if over an edge
        cx, cy, cz = paw_center(side)
        paw = []
        for v in verts:
            front = max(-v.y, 0)
            x = v.x * 0.18
            z = v.z * 0.12 - 0.11 * front**1.5 + 0.007 * front * max(v.z, 0) * math.cos(3 * math.pi * v.x)
            # the curled front tucks back under, as if wrapped around the edge
            y = v.y * 0.165 + 0.04 * front * max(-v.z, 0)
            # tilted in toward the head, outer side lower
            tilt = -side * 0.14
            x, z = x * math.cos(tilt) - z * math.sin(tilt), x * math.sin(tilt) + z * math.cos(tilt)
            paw.append(Vector((cx + x, cy + y, cz + z)))
        hands.append(build(name, [solid_part(paw, faces, M["Petal"])]))
    return hands


EYE = {"x": 0.4465, "z": 0.19, "rx": 0.2, "rz": 0.245, "ry": 0.055}
# Big highlight up and right, small one down and left, the same in both eyes
HIGHLIGHTS = [(0.06, 0.07, 0.055), (-0.075, -0.09, 0.025)]


def gaze(k, x, z):
    shift = {"lookLeft": (-0.07, 0), "lookRight": (0.07, 0), "lookUp": (0, 0.06), "thinking": (0.06, 0.08)}
    dx, dz = shift.get(k, (0, 0))
    return x + dx, z + dz


def eye_pose(k, x, z, d, ex, ez):
    """Whole-eye poses, shared by the pupil and its highlights; None when k isn't one of them"""
    if k == "surprised":
        return ex + (x - ex) * 1.12, ez + (z - ez) * 1.12 + 0.01, d
    if k == "concerned":
        return ex + (x - ex) * 0.95, ez + (z - ez) * 0.95 - 0.015, d
    if k == "sleepy":
        # heavy lids: squashed toward the lower half
        return x, ez - 0.07 + (z - ez) * 0.45, d * 0.6 - 0.012
    return None


def eyes(M):
    parts, colors = [], []
    sphere, sphere_faces = unit_sphere(24, 16)
    # the highlights are tiny, so a coarse sphere is plenty (every face key stores each vertex again)
    small, small_faces = unit_sphere(12, 8)
    rx, rz, ry = EYE["rx"], EYE["rz"], EYE["ry"]
    for side in (-1, 1):
        ex, ez = side * EYE["x"], EYE["z"]

        def pupil(k, ex=ex, ez=ez):
            out = []
            for u in sphere:
                x, z, d = ex + u.x * rx, ez + u.z * rz, -0.012 + u.y * ry
                # closed eyes flatten into a thin shell in front of the face, or they sink into it
                if k == "blink":
                    z, d = ez - 0.03 + (z - ez) * 0.1, d * 0.3 - 0.02
                elif k == "answering":
                    # happy closed eyes: a thick upward arch
                    t = (x - ex) / rx
                    x, z = ex + (x - ex) * 0.95, ez + 0.12 * (z - ez) + 0.1 * (1 - t * t) - 0.03
                    d = d * 0.3 - 0.02
                elif p := eye_pose(k, x, z, d, ex, ez):
                    x, z, d = p
                else:
                    x, z = gaze(k, x, z)
                out.append((x, z, d))
            return out

        parts.append(face_part(pupil, sphere_faces, M["Iris"]))
        dark, glow = srgb(COLORS["Iris"]), srgb(COLORS["IrisGlow"])
        for u in sphere:
            w = 0.9 * (1 - (u.z + 1) / 2) ** 2.5
            colors.append(tuple(a * (1 - w) + b * w for a, b in zip(dark, glow)))

        for ox, oz, r in HIGHLIGHTS:
            hx, hz = ex + ox, ez + oz
            front = -0.012 - ry * math.sqrt(1 - (ox / rx) ** 2 - (oz / rz) ** 2)

            def highlight(k, hx=hx, hz=hz, front=front, r=r, ex=ex, ez=ez):
                out = []
                for u in small:
                    x, z, d = hx + u.x * r, hz + u.z * r, front + 0.002 + u.y * 0.012
                    if k in ("blink", "answering"):
                        # shrink and sink behind the closed eye
                        x, z, d = hx + (x - hx) * 0.02, ez - 0.03 + (z - hz) * 0.02, d + 0.12
                    elif p := eye_pose(k, x, z, d, ex, ez):
                        x, z, d = p[0], p[1], p[2] - 0.006
                    else:
                        x, z = gaze(k, x, z)
                    out.append((x, z, d))
                return out

            parts.append(face_part(highlight, small_faces, M["Highlight"]))
            colors += [(1, 1, 1, 1)] * len(small)

    return build("Eyes", parts, colors=colors)


def brows(M):
    return build("Brows", [brow(side * EYE["x"], 0.6, M["Seed"]) for side in (-1, 1)])


def brow(bx, bz, mat, R=0.17, half=math.radians(45), r=0.016, nu=32, nv=10):
    left = bx < 0
    lift = {"thinking": 0.07, "answering": 0.035, "lookUp": 0.03, "blink": -0.02, "surprised": 0.08,
            "sleepy": -0.03, "concerned": 0.02, "confused": 0.07 if left else -0.02}
    # positive turns counter-clockwise as seen from the front: concerned raises the inner ends
    turn = {"concerned": 0.3 if left else -0.3, "confused": -0.1 if left else 0.12}

    def shape(k):
        dz = lift.get(k, 0)
        a = turn.get(k, 0)
        cz = bz + dz
        pts = []
        for i in range(nu):
            t = -half + 2 * half * i / (nu - 1)
            # within one tube radius of a tip the tube narrows like a hemisphere, so the ends are round
            e = min(max((half - abs(t)) * R / r, 0), 1)
            f = math.sqrt(e * (2 - e))
            ax, az = bx + R * math.sin(t), bz + dz - R + R * math.cos(t)
            pts += [(ax + f * r * math.cos(p) * math.sin(t), az + f * r * math.cos(p) * math.cos(t), -0.004 + f * r * math.sin(p))
                    for p in (2 * math.pi * j / nv for j in range(nv))]
        if a:
            ca, sa = math.cos(a), math.sin(a)
            pts = [(bx + (x - bx) * ca - (z - cz) * sa, cz + (x - bx) * sa + (z - cz) * ca, d) for x, z, d in pts]
        return pts

    faces = [(i * nv + j, i * nv + (j + 1) % nv, (i + 1) * nv + (j + 1) % nv, (i + 1) * nv + j)
             for i in range(nu - 1) for j in range(nv)]
    return face_part(shape, faces, mat)


# (half width, depth below the middle line, height above it, middle line height, corner lift[, tilt]).
# The basis is a thin, even band whose lifted corners make a relaxed closed smile
MOUTH = {
    None: (0.13, 0.025, 0.02, 0.0, 0.045),
    "smile": (0.17, 0.25, 0.025, 0.04, 0.03),
    "answering": (0.2, 0.3, 0.035, 0.04, 0.035),
    "thinking": (0.075, 0.08, 0.08, -0.03, 0),
    "talk": (0.1, 0.13, 0.05, 0.03, 0.01),
    "surprised": (0.09, 0.11, 0.09, -0.01, 0),
    "concerned": (0.1, 0.022, 0.018, -0.02, -0.035),
    "confused": (0.09, 0.022, 0.018, -0.01, 0, 0.035),
    "sleepy": (0.08, 0.02, 0.016, 0.0, 0.02),
}
# the tongue only shows in the open mouths
TONGUE = {"smile", "answering", "talk"}


def mouth_rim(w, hb, ht, cz, lift, tilt=0, n=32):
    rim = []
    for i in range(n):
        a = 2 * math.pi * i / n
        c, s = math.cos(a), math.sin(a)
        rim.append((w * c, cz + (ht if s > 0 else hb) * s + lift * c * c + tilt * c))
    return rim


def strip(rim, rows=4):
    """Fills a mouth rim column by column, from each top-edge point down to the bottom-edge point below it.
    Rim point i (0 at the right corner, n/2 at the left) pairs with point n - i."""
    n = len(rim)
    cols = n // 2 + 1
    pts = []
    for i in range(cols):
        (tx, tz), (bx, bz) = rim[i], rim[(n - i) % n]
        pts += [(tx + (bx - tx) * r / rows, tz + (bz - tz) * r / rows) for r in range(rows + 1)]
    faces = [(i * (rows + 1) + r, (i + 1) * (rows + 1) + r, (i + 1) * (rows + 1) + r + 1, i * (rows + 1) + r + 1)
             for i in range(cols - 1) for r in range(rows)]
    return pts, faces


SHADE = [0.4, 0.15, 0.0]


def shade_ring(rim, width=0.035):
    """Rings stepping out from the rim, for a soft shade that fades away from the mouth"""
    n, pts = len(rim), []
    normals = []
    for i in range(n):
        (x0, z0), (x1, z1) = rim[i - 1], rim[(i + 1) % n]
        length = math.hypot(x1 - x0, z1 - z0) or 1
        normals.append(((z1 - z0) / length, -(x1 - x0) / length))
    for step in range(len(SHADE)):
        out = width * step / (len(SHADE) - 1)
        pts += [(x + nx * out, z + nz * out) for (x, z), (nx, nz) in zip(rim, normals)]
    faces = [(r * n + i, r * n + (i + 1) % n, (r + 1) * n + (i + 1) % n, (r + 1) * n + i) for r in range(len(SHADE) - 1) for i in range(n)]
    return pts, faces


def mouth(M):
    params = lambda k: MOUTH.get(k, MOUTH[None])
    rings = 4
    _, cavity_faces = strip(mouth_rim(*params(None)))
    tongue_rim = lambda w, hb, ht, cz, *_: ellipse(0, cz - 0.62 * hb, 0.55 * w, 0.3 * hb)
    _, tongue_faces = disc(tongue_rim(*params(None)), rings)
    shade_pts, shade_faces = shade_ring(mouth_rim(*params(None)))

    cavity = lambda k: [(x, z, -0.006) for x, z in strip(mouth_rim(*params(k)))[0]]

    def tongue(k):
        pts = disc(tongue_rim(*params(k)), rings)[0]
        n = (len(pts) - 1) // rings
        # domed: the middle bulges forward; tucked behind the face when the mouth is small
        ring = [0] + [1 + i // n for i in range(len(pts) - 1)]
        return [(x, z, -0.012 - 0.02 * (1 - (r / rings) ** 2) if k in TONGUE else 0.03) for (x, z), r in zip(pts, ring)]

    shade = lambda k: [(x, z, -0.004) for x, z in shade_ring(mouth_rim(*params(k)))[0]]
    r, g, b, _ = srgb(COLORS["MouthShade"])
    n = len(shade_pts) // len(SHADE)
    # only the shade material reads these colours
    colors = [(1, 1, 1, 1)] * (len(cavity(None)) + len(tongue(None))) + [(r, g, b, a) for a in SHADE for _ in range(n)]
    return build(
        "Mouth",
        [face_part(cavity, cavity_faces, M["MouthInner"]), face_part(tongue, tongue_faces, M["Mouth"]), face_part(shade, shade_faces, M["MouthShade"])],
        colors=colors,
        recalc=False,
    )


def cheeks(M):
    parts, colors, rings = [], [], 8
    r, g, b, _ = srgb(COLORS["Cheek"])
    for side in (-1, 1):
        rim = ellipse(side * 0.66, -0.07, 0.14, 0.1)
        pts, faces = disc(rim, rings)
        parts.append(face_part(lambda k, pts=pts: [(x, z, -0.006) for x, z in pts], faces, M["Cheek"]))
        # a soft blush: strongest in the middle, gone at the rim
        colors += [(r, g, b, 0.5)] + [(r, g, b, 0.5 * (1 - (i / rings) ** 2) ** 2) for i in range(1, rings + 1) for _ in rim]
    return build("Cheeks", parts, colors=colors, recalc=False)


TUFT_ORIGIN = (0.06, 0.0, 0.79)
# (tilt in degrees, clockwise from straight up, length, half width, depth offset, curl)
PETALS = [(6, 0.62, 0.17, -0.03, 0.22), (42, 0.56, 0.17, 0.05, 0.2), (78, 0.4, 0.13, 0.1, 0.12)]
LEAF = (-40, 0.38, 0.1, -0.02, -0.1)


TUFT_SCALE = 0.8


def blob(tilt, length, half_width, y_offset, curl, thickness, sphere):
    o = Vector(TUFT_ORIGIN)
    a = math.radians(tilt)
    length, half_width, curl, thickness = (v * TUFT_SCALE for v in (length, half_width, curl, thickness))
    out = []
    for u in sphere:
        # pushing the tip half's points outward blunts the ends
        uz = u.z if u.z < 0 else u.z**0.6
        lz = (uz + 1) / 2 * length
        lx = u.x * half_width * (0.75 + 0.25 * math.sin(math.pi * lz / length)) + curl * (lz / length) ** 2
        out.append(o + Vector((lx * math.cos(a) + lz * math.sin(a), u.y * thickness + y_offset, -lx * math.sin(a) + lz * math.cos(a))))
    return out


def tuft(M):
    sphere, faces = unit_sphere(32, 24)
    parts = [solid_part(blob(t, l, w, y, c, 0.13, sphere), faces, M["Petal"]) for t, l, w, y, c in PETALS]
    parts.append(solid_part(blob(*LEAF, 0.025, sphere), faces, M["Highland"]))
    tuft = build("Tuft", parts, origin=TUFT_ORIGIN)
    # Sway this, not Tuft: mesh quantization moves the Tuft node's origin off the base
    pivot = bpy.data.objects.new("TuftPivot", None)
    pivot.location = TUFT_ORIGIN
    bpy.context.scene.collection.objects.link(pivot)
    tuft.parent, tuft.location = pivot, (0, 0, 0)
    return tuft


# ---------- scene, export ----------

def clear():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    for blocks in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights, bpy.data.actions):
        for b in list(blocks):
            if b.users == 0:
                blocks.remove(b)


def studio():
    scene = bpy.context.scene
    # Same framing as the web canvas: fov 30 (vertical), 1 : 1.1, paws on the bottom edge
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    cam.data.sensor_fit = "VERTICAL"
    cam.data.angle_y = math.radians(30)
    cam.location = CAMERA
    cam.rotation_euler = (math.radians(90), 0, 0)
    scene.collection.objects.link(cam)
    scene.camera = cam

    # Soft studio light: a big key above left, a fill right, and a warm bounce from below
    for name, at, energy, size, color in [
        ("Key", (-2.5, -4, 3.5), 320, 6, (1, 0.97, 0.92)),
        ("Fill", (3, -4, 0.5), 45, 7, (1, 0.96, 0.9)),
        ("Bounce", (0, -3, -2.5), 90, 7, (1, 0.85, 0.6)),
        ("Rim", (0.8, 3, 3), 140, 4, (1, 0.95, 0.85)),
    ]:
        light = bpy.data.objects.new(name, bpy.data.lights.new(name, "AREA"))
        light.data.energy, light.data.size, light.data.color = energy, size, color
        light.location = at
        light.rotation_euler = (-Vector(at)).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(light)

    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    if hasattr(world, "use_nodes"):
        world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.3, 0.28, 0.25, 1)

    try:
        scene.render.engine = "BLENDER_EEVEE"
    except TypeError:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
    # Soft contact shading where the hands, tuft and face meet the body
    scene.eevee.use_raytracing = True
    scene.render.film_transparent = True
    scene.render.resolution_x, scene.render.resolution_y = 240, 264
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "Khronos PBR Neutral"


def view_front():
    if bpy.app.background:
        return
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                space = area.spaces.active
                space.shading.type = "MATERIAL"
                space.region_3d.view_perspective = "PERSP"
                space.region_3d.view_rotation = Euler((math.radians(90), 0, 0)).to_quaternion()
                space.region_3d.view_location = (0, 0, 0.3)
                space.region_3d.view_distance = 6
                area.tag_redraw()


def character():
    M = materials()
    return [body(M), *paws(M), eyes(M), brows(M), mouth(M), cheeks(M), tuft(M)]


# ---------- rig and animation clips ----------

FPS = 30
REST_FRAME = -10
# Clips that repeat; play the rest once and hold the last frame (clampWhenFinished in three.js)
LOOPS = {"idle", "listening", "thinking", "speaking", "searching", "sleepy"}
# blink only moves the blink key: play it additively (AnimationUtils.makeClipAdditive) over any other clip
ADDITIVE = {"blink"}


def empty(name, location, parent=None):
    e = bpy.data.objects.new(name, None)
    e.location = location
    bpy.context.scene.collection.objects.link(e)
    if parent:
        adopt(e, parent)
    return e


def adopt(child, parent):
    bpy.context.view_layer.update()
    world = child.matrix_world.copy()
    child.parent = parent
    child.matrix_world = world


def rig():
    """Head pivots on the ledge and carries the face and hair; each hand has its own pivot.
    Clips move these empties, never the meshes: compressing the .glb moves mesh nodes' origins."""
    O = bpy.data.objects
    head = empty("Head", (0, 0, EDGE))
    for name in ("Body", "Eyes", "Brows", "Mouth", "Cheeks", "TuftPivot"):
        adopt(O[name], head)
    for side, name in ((-1, "PawLeft"), (1, "PawRight")):
        adopt(O[name + "Mesh"], empty(name, paw_center(side)))


# Channels a clip can key. Location channels are offsets from the rest pose; the rest are absolute.
# Blender axes: pitch is about X (positive nods toward the viewer), roll about Y (positive tips the top
# to the viewer's right), yaw about Z (positive turns the face to the viewer's right).
CHANNELS = {
    "head_z": ("Head", "location", (2,), 0.0),
    "head_pitch": ("Head", "rotation_euler", (0,), 0.0),
    "head_roll": ("Head", "rotation_euler", (1,), 0.0),
    "head_yaw": ("Head", "rotation_euler", (2,), 0.0),
    "head_sx": ("Head", "scale", (0, 1), 1.0),
    "head_sz": ("Head", "scale", (2,), 1.0),
    "pawL_z": ("PawLeft", "location", (2,), 0.0),
    "pawL_roll": ("PawLeft", "rotation_euler", (1,), 0.0),
    "pawR_x": ("PawRight", "location", (0,), 0.0),
    "pawR_z": ("PawRight", "location", (2,), 0.0),
    "pawR_roll": ("PawRight", "rotation_euler", (1,), 0.0),
    "tuft_roll": ("TuftPivot", "rotation_euler", (1,), 0.0),
}
FACE_MESHES = ("Eyes", "Brows", "Mouth")

# (frame, value) keys per channel or face shape key; frames at 30 fps. Squash and stretch is head_sx/head_sz
# about the ledge; tuft_roll is the hair's follow-through. Loops end where they start.
CLIPS = {
    "peek_in": {
        # the hands grip the edge first, then the head pulls itself up and settles
        "pawL_z": [(0, -0.4), (6, 0.03), (9, 0)],
        "pawR_z": [(0, -0.4), (7, 0.03), (10, 0)],
        "head_z": [(0, -1.4), (8, -1.4), (20, 0.06), (25, -0.02), (30, 0)],
        "head_sz": [(0, 1), (14, 1.08), (20, 0.92), (25, 1.03), (30, 1)],
        "head_sx": [(0, 1), (14, 0.95), (20, 1.05), (25, 0.99), (30, 1)],
        "tuft_roll": [(0, 0), (18, 0), (22, -0.18), (26, 0.08), (30, 0)],
        "blink": [(0, 0), (21, 0), (23, 1), (26, 0), (30, 0)],
    },
    "peek_out": {
        "head_z": [(0, 0), (4, 0.05), (14, -1.4), (24, -1.4)],
        "head_sz": [(0, 1), (4, 1.05), (8, 0.95), (14, 1), (24, 1)],
        "head_sx": [(0, 1), (4, 0.97), (8, 1.03), (14, 1), (24, 1)],
        "pawL_z": [(0, 0), (14, 0), (20, -0.4), (24, -0.4)],
        "pawR_z": [(0, 0), (15, 0), (21, -0.4), (24, -0.4)],
        "tuft_roll": [(0, 0), (6, 0.1), (12, -0.12), (24, 0)],
        "blink": [(0, 0), (3, 1), (24, 1)],
    },
    "idle": {
        "head_sz": [(0, 1), (30, 1.015), (60, 1), (90, 1.015), (120, 1)],
        "head_sx": [(0, 1), (30, 0.993), (60, 1), (90, 0.993), (120, 1)],
        "head_roll": [(0, -0.02), (60, 0.02), (120, -0.02)],
        "head_yaw": [(0, 0), (40, 0.03), (80, -0.03), (120, 0)],
        "tuft_roll": [(0, 0.03), (60, -0.04), (120, 0.03)],
    },
    "blink": {
        "blink": [(0, 0), (2, 1), (3, 1), (6, 0)],
        # a tiny dip with the blink; also gives the clip an object track, without which the exporter
        # drops the shape-key-only animation
        "head_z": [(0, 0), (2, -0.006), (6, 0)],
    },
    "listening": {
        "head_roll": [(0, 0.12), (45, 0.15), (90, 0.12)],
        "head_pitch": [(0, -0.03), (45, -0.05), (90, -0.03)],
        "head_sz": [(0, 1), (45, 1.01), (90, 1)],
        "lookUp": [(0, 0.2), (45, 0.25), (90, 0.2)],
        "surprised": [(0, 0.2), (90, 0.2)],
        "smile": [(0, 0.15), (90, 0.15)],
        "tuft_roll": [(0, -0.06), (45, -0.09), (90, -0.06)],
    },
    "thinking": {
        "thinking": [(0, 1), (90, 1)],
        "head_roll": [(0, 0.1), (45, 0.13), (90, 0.1)],
        "head_pitch": [(0, -0.08), (45, -0.1), (90, -0.08)],
        "head_yaw": [(0, 0.05), (45, 0.08), (90, 0.05)],
        "tuft_roll": [(0, 0), (22, 0.08), (45, -0.06), (67, 0.08), (90, 0)],
    },
    "speaking": {
        "talk": [(0, 0.1), (4, 0.8), (8, 0.3), (12, 0.9), (17, 0.2), (21, 0.7), (26, 0.25), (30, 0.1)],
        "smile": [(0, 0.25), (30, 0.25)],
        "head_pitch": [(0, 0), (4, 0.03), (12, 0.04), (21, 0.03), (30, 0)],
        "head_sz": [(0, 1), (4, 1.01), (8, 0.995), (12, 1.012), (21, 1.008), (30, 1)],
        "tuft_roll": [(0, 0), (8, 0.03), (18, -0.03), (30, 0)],
    },
    "happy": {
        "answering": [(0, 0), (5, 1), (36, 1)],
        "head_z": [(0, 0), (6, -0.04), (12, 0.1), (18, 0), (22, 0.03), (26, 0)],
        "head_sz": [(0, 1), (6, 0.92), (12, 1.07), (18, 0.93), (22, 1.02), (26, 1)],
        "head_sx": [(0, 1), (6, 1.05), (12, 0.96), (18, 1.04), (22, 0.99), (26, 1)],
        "pawL_z": [(0, 0), (10, 0.06), (16, 0)],
        "pawR_z": [(0, 0), (11, 0.06), (17, 0)],
        "tuft_roll": [(0, 0), (12, -0.15), (18, 0.12), (24, -0.06), (30, 0)],
    },
    "confused": {
        "confused": [(0, 0), (8, 1), (36, 1)],
        "lookLeft": [(0, 0), (8, 0.3), (36, 0.3)],
        "head_roll": [(0, 0), (10, -0.18), (36, -0.16)],
        "head_yaw": [(0, 0), (10, -0.06), (36, -0.06)],
        "tuft_roll": [(0, 0), (12, 0.14), (20, -0.04), (28, 0.05), (36, 0.04)],
    },
    "wave": {
        # the right hand lifts up beside the head and waves; the left keeps its grip
        "pawR_x": [(0, 0), (8, 0.32), (40, 0.32), (48, 0)],
        "pawR_z": [(0, 0), (8, 0.45), (40, 0.45), (48, 0)],
        "pawR_roll": [(0, 0), (8, -0.2), (14, 0.35), (20, -0.3), (26, 0.35), (32, -0.3), (40, 0), (48, 0)],
        "smile": [(0, 0), (6, 1), (42, 1), (48, 0)],
        "head_roll": [(0, 0), (10, 0.08), (40, 0.08), (48, 0)],
        "tuft_roll": [(0, 0), (12, -0.06), (20, 0.05), (28, -0.05), (36, 0.05), (48, 0)],
    },
    "nod": {
        "head_pitch": [(0, 0), (6, 0.2), (12, -0.04), (18, 0.14), (24, -0.02), (30, 0)],
        "head_sz": [(0, 1), (6, 0.97), (12, 1.01), (18, 0.98), (30, 1)],
        "smile": [(0, 0), (6, 0.6), (24, 0.6), (30, 0)],
        "tuft_roll": [(0, 0), (8, 0.05), (14, -0.05), (20, 0.04), (30, 0)],
    },
    "searching": {
        "head_yaw": [(0, 0), (20, -0.25), (50, -0.25), (70, 0.25), (100, 0.25), (120, 0)],
        "head_pitch": [(0, 0), (30, -0.04), (85, -0.04), (120, 0)],
        "lookLeft": [(0, 0), (15, 1), (50, 1), (62, 0), (120, 0)],
        "lookRight": [(0, 0), (58, 0), (66, 1), (100, 1), (112, 0), (120, 0)],
        "surprised": [(0, 0.15), (120, 0.15)],
        "tuft_roll": [(0, 0), (25, 0.08), (75, -0.08), (120, 0)],
    },
    "surprised": {
        "surprised": [(0, 0), (4, 1), (24, 1)],
        "head_z": [(0, 0), (4, 0.08), (10, 0), (24, 0)],
        "head_sz": [(0, 1), (4, 1.08), (10, 0.96), (15, 1.02), (24, 1)],
        "head_sx": [(0, 1), (4, 0.95), (10, 1.03), (15, 0.99), (24, 1)],
        "pawL_z": [(0, 0), (4, 0.04), (10, 0)],
        "pawR_z": [(0, 0), (4, 0.04), (10, 0)],
        "tuft_roll": [(0, 0), (5, -0.2), (10, 0.12), (15, -0.05), (24, 0)],
    },
    "concerned": {
        "concerned": [(0, 0), (10, 1), (36, 1)],
        "head_pitch": [(0, 0), (12, 0.08), (36, 0.07)],
        "head_z": [(0, 0), (12, -0.06), (36, -0.06)],
        "head_roll": [(0, 0), (12, 0.06), (36, 0.06)],
        "tuft_roll": [(0, 0), (14, -0.08), (24, 0.03), (36, -0.04)],
    },
    "sleepy": {
        # droops, catches itself, droops again
        "sleepy": [(0, 1), (120, 1)],
        "head_pitch": [(0, 0.08), (60, 0.18), (70, 0.06), (120, 0.08)],
        "head_z": [(0, -0.05), (60, -0.1), (70, -0.04), (120, -0.05)],
        "head_sz": [(0, 1), (30, 1.02), (60, 1), (90, 1.02), (120, 1)],
        "blink": [(0, 0), (55, 0), (62, 0.8), (68, 0), (120, 0)],
        "tuft_roll": [(0, -0.1), (60, -0.16), (70, 0.04), (80, -0.1), (120, -0.1)],
    },
}


def face_keys():
    """Every shape key a clip can move, per face mesh"""
    O = bpy.data.objects
    return {m: [k.name for k in O[m].data.shape_keys.key_blocks[1:] ] for m in FACE_MESHES}


def rest_pose():
    """Rotations, scales and face keys back to rest (animate() restores locations)"""
    O = bpy.data.objects
    for name in ("Head", "PawLeft", "PawRight", "TuftPivot"):
        O[name].rotation_euler = (0, 0, 0)
        O[name].scale = (1, 1, 1)
    for m in FACE_MESHES:
        for k in O[m].data.shape_keys.key_blocks[1:]:
            k.value = 0


def animate():
    """Keys each clip, then stores it as NLA tracks named after the clip; the glTF exporter
    (export_animation_mode NLA_TRACKS) joins tracks of the same name into one animation."""
    O = bpy.data.objects
    scene = bpy.context.scene
    scene.render.fps = FPS
    rest_location = {n: O[n].location.copy() for n in ("Head", "PawLeft", "PawRight")}
    keys_by_mesh = face_keys()
    all_face_keys = {k for ks in keys_by_mesh.values() for k in ks}

    for clip, spec in CLIPS.items():
        length = max(f for keys in spec.values() for f, _ in keys)
        # Every clip but the additive one keys the whole face and rig, so blends between clips stay exact
        if clip not in ADDITIVE:
            spec = {**{ch: [(0, base), (length, base)] for ch, (_, _, _, base) in CHANNELS.items()},
                    **{k: [(0, 0), (length, 0)] for k in all_face_keys}, **spec}
        ids = set()
        for ch, keys in spec.items():
            if ch in CHANNELS:
                name, path, idx, _ = CHANNELS[ch]
                obj = O[name]
                for f, v in keys:
                    vec = getattr(obj, path)
                    for i in idx:
                        vec[i] = rest_location[name][i] + v if path == "location" else v
                        obj.keyframe_insert(path, index=i, frame=f)
                ids.add(obj)
            else:
                for mesh, names in keys_by_mesh.items():
                    if ch not in names:
                        continue
                    shape_keys = O[mesh].data.shape_keys
                    for f, v in keys:
                        shape_keys.key_blocks[ch].value = v
                        shape_keys.key_blocks[ch].keyframe_insert("value", frame=f)
                    ids.add(shape_keys)
        for id_ in ids:
            data = id_.animation_data
            action = data.action
            action.name = f"{clip}|{id_.name}"
            track = data.nla_tracks.new()
            track.name = clip
            strip = track.strips.new(clip, 0, action)
            # do nothing outside the clip's frames: export() switches shape-key tracks on, from REST_FRAME
            strip.extrapolation = "NOTHING"
            track.mute = True
            data.action = None
        for name, loc in rest_location.items():
            O[name].location = loc
        rest_pose()


def export(raw_glb):
    bpy.context.scene.frame_set(REST_FRAME)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, "adey-mascot.blend"))
    # The exporter only samples shape-key tracks that are live (muted ones come out as just their first
    # and last keys). They stay muted in the .blend so the timeline doesn't stack every clip's face.
    face_tracks = [t for m in FACE_MESHES for t in bpy.data.objects[m].data.shape_keys.animation_data.nla_tracks]
    for t in face_tracks:
        t.mute = False
    bpy.ops.export_scene.gltf(
        filepath=raw_glb,
        export_format="GLB",
        export_yup=True,
        export_apply=True,
        export_morph=True,
        # the face keys slide and squash small features, so their normals aren't worth the bytes
        export_morph_normal=False,
        export_cameras=False,
        export_lights=False,
        export_animations=True,
        export_animation_mode="NLA_TRACKS",
    )
    for t in face_tracks:
        t.mute = True


if __name__ == "__main__":
    raw = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else os.path.join(tempfile.gettempdir(), "adey-mascot.raw.glb")
    clear()
    character()
    rig()
    animate()
    studio()
    export(raw)
