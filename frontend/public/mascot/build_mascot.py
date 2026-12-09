"""Builds Adey's mascot: a round plush face with a petal tuft, peeking over an edge with its paws.

Headless:  Blender -b --factory-startup -P build_mascot.py -- /path/to/raw.glb
then:      npx @gltf-transform/cli meshopt raw.glb adey-mascot.glb   (quantize + meshopt, about 180 KB)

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
SX, SY, SZ = 1.0, 0.85, 0.93
# squish pivots on the bottom of the body
Z0 = -SZ
FACE_KEYS = ["blink", "lookLeft", "lookRight", "lookUp", "thinking", "answering"]

COLORS = {
    "Petal": "#F2C230",
    "Seed": "#3A2614",
    "Highland": "#1E4D3A",
    "Mouth": "#F7A08C",
    "MouthInner": "#7A2A22",
    "Highlight": "#FFFFFF",
    "Cheek": "#F4876E",
}


def srgb(hex_color, alpha=1.0):
    to_linear = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return tuple(to_linear(int(hex_color[i : i + 2], 16) / 255) for i in (1, 3, 5)) + (alpha,)


def material(name, rough=0.75, sheen=0.0, spec=0.25, emit=0.0, vertex_alpha=False):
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
    if emit:
        p.inputs["Emission Color"].default_value = color
        p.inputs["Emission Strength"].default_value = emit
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
        "Petal": material("Petal", rough=0.8, sheen=0.6),
        "Seed": material("Seed", rough=0.18, spec=0.5),
        "Brow": material("Seed", rough=0.18, spec=0.5),
        "Highland": material("Highland", rough=0.7, sheen=0.4),
        "Mouth": material("Mouth", rough=0.6),
        "MouthInner": material("MouthInner", rough=0.7),
        "Highlight": material("Highlight", rough=0.3, emit=1.0),
        "Cheek": material("Cheek", rough=0.9, vertex_alpha=True),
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


def squish(v):
    return Vector((v.x * 1.07, v.y * 1.07, Z0 + (v.z - Z0) * 0.88))


def face_part(shape, faces, mat):
    """shape(key) -> [(x, z, d)] for None (basis) and each face key"""
    base = [wrap(*p) for p in shape(None)]
    keys = {k: [wrap(*p) for p in shape(k)] for k in FACE_KEYS}
    keys = {k: v for k, v in keys.items() if v != base}
    return {"base": base, "faces": faces, "mat": mat, "keys": keys}


def solid_part(verts, faces, mat):
    return {"base": verts, "faces": faces, "mat": mat, "keys": {}}


def build(name, parts, origin=(0, 0, 0), colors=None, recalc=True):
    """Joins parts into one object with Basis, the face keys the parts define, and squish."""
    origin = Vector(origin)
    coords, faces, mat_index, mats = [], [], [], []
    names = [k for k in FACE_KEYS if any(k in p["keys"] for p in parts)] + ["squish"]
    keys = {k: [] for k in names}
    for p in parts:
        offset = len(coords)
        coords += p["base"]
        faces += [tuple(i + offset for i in f) for f in p["faces"]]
        if p["mat"] not in mats:
            mats.append(p["mat"])
        mat_index += [mats.index(p["mat"])] * len(p["faces"])
        for k in names:
            keys[k] += [squish(v) for v in p["base"]] if k == "squish" else p["keys"].get(k, p["base"])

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


def paws(M):
    parts = []
    verts, faces = unit_sphere(32, 16)
    for side in (-1, 1):
        cx, cy, cz = side * 0.6, -0.52, -0.6
        # flat underneath, resting on the edge
        paw = [Vector((cx + v.x * 0.29, cy + v.y * 0.24, max(cz + v.z * 0.2, cz - 0.15))) for v in verts]
        parts.append(solid_part(paw, faces, M["Petal"]))
    return build("Paws", parts)


EYE = {"x": 0.47, "z": 0.09, "rx": 0.2, "rz": 0.245, "ry": 0.055}
# Big highlight up and right, small one down and left, the same in both eyes
HIGHLIGHTS = [(0.06, 0.07, 0.055), (-0.075, -0.09, 0.025)]


def gaze(k, x, z):
    shift = {"lookLeft": (-0.07, 0), "lookRight": (0.07, 0), "lookUp": (0, 0.06), "thinking": (0.06, 0.08)}
    dx, dz = shift.get(k, (0, 0))
    return x + dx, z + dz


def eyes(M):
    parts = []
    sphere, sphere_faces = unit_sphere(24, 16)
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
                else:
                    x, z = gaze(k, x, z)
                out.append((x, z, d))
            return out

        parts.append(face_part(pupil, sphere_faces, M["Seed"]))

        for ox, oz, r in HIGHLIGHTS:
            hx, hz = ex + ox, ez + oz
            front = -0.012 - ry * math.sqrt(1 - (ox / rx) ** 2 - (oz / rz) ** 2)

            def highlight(k, hx=hx, hz=hz, front=front, r=r, ez=ez):
                out = []
                for u in sphere:
                    x, z, d = hx + u.x * r, hz + u.z * r, front + 0.002 + u.y * 0.012
                    if k in ("blink", "answering"):
                        # shrink and sink behind the closed eye
                        x, z, d = hx + (x - hx) * 0.02, ez - 0.03 + (z - hz) * 0.02, d + 0.05
                    else:
                        x, z = gaze(k, x, z)
                    out.append((x, z, d))
                return out

            parts.append(face_part(highlight, sphere_faces, M["Highlight"]))

        parts.append(brow(side * EYE["x"], 0.5, M["Brow"]))
    return build("Eyes", parts)


def brow(bx, bz, mat, R=0.17, half=math.radians(45), r=0.02, nu=12, nv=8):
    lift = {"thinking": 0.07, "answering": 0.035, "lookUp": 0.03, "blink": -0.02}

    def shape(k):
        dz = lift.get(k, 0)
        pts = []
        for i in range(nu):
            t = -half + 2 * half * i / (nu - 1)
            ax, az = bx + R * math.sin(t), bz + dz - R + R * math.cos(t)
            pts += [(ax + r * math.cos(p) * math.sin(t), az + r * math.cos(p) * math.cos(t), -0.004 + r * math.sin(p))
                    for p in (2 * math.pi * j / nv for j in range(nv))]
        # end caps
        for t in (-half, half):
            pts.append((bx + R * math.sin(t), bz + dz - R + R * math.cos(t), -0.004))
        return pts

    faces = [(i * nv + j, i * nv + (j + 1) % nv, (i + 1) * nv + (j + 1) % nv, (i + 1) * nv + j)
             for i in range(nu - 1) for j in range(nv)]
    a, b = nu * nv, nu * nv + 1
    faces += [(a, (j + 1) % nv, j) for j in range(nv)]
    faces += [(b, (nu - 1) * nv + j, (nu - 1) * nv + (j + 1) % nv) for j in range(nv)]
    return face_part(shape, faces, mat)


# (half width, depth below the top edge, bulge above it, top edge height)
MOUTH = {None: (0.17, 0.25, 0.025, -0.05), "answering": (0.2, 0.3, 0.035, -0.05), "thinking": (0.075, 0.08, 0.08, -0.12)}


def mouth_rim(w, hb, ht, cz, n=32):
    rim = []
    for i in range(n):
        a = 2 * math.pi * i / n
        s = math.sin(a)
        rim.append((w * math.cos(a), cz + (ht if s > 0 else hb) * s))
    return rim


def mouth(M):
    params = lambda k: MOUTH.get(k, MOUTH[None])
    _, cavity_faces = disc(mouth_rim(*params(None)))
    tongue_rim = lambda w, hb, ht, cz: ellipse(0, cz - 0.62 * hb, 0.55 * w, 0.3 * hb)
    _, tongue_faces = disc(tongue_rim(*params(None)))

    cavity = lambda k: [(x, z, -0.012) for x, z in disc(mouth_rim(*params(k)))[0]]
    # the small "o" shows only the dark inside, so the tongue tucks behind the face
    tongue = lambda k: [(x, z, 0.03 if k == "thinking" else -0.018) for x, z in disc(tongue_rim(*params(k)))[0]]
    return build("Mouth", [face_part(cavity, cavity_faces, M["MouthInner"]), face_part(tongue, tongue_faces, M["Mouth"])], recalc=False)


def cheeks(M):
    parts, colors, rings = [], [], 5
    r, g, b, _ = srgb(COLORS["Cheek"])
    for side in (-1, 1):
        rim = ellipse(side * 0.66, -0.17, 0.14, 0.1)
        pts, faces = disc(rim, rings)
        parts.append(face_part(lambda k, pts=pts: [(x, z, -0.006) for x, z in pts], faces, M["Cheek"]))
        # a soft blush: strongest in the middle, gone at the rim
        colors += [(r, g, b, 0.55)] + [(r, g, b, 0.55 * (1 - (i / rings) ** 2)) for i in range(1, rings + 1) for _ in rim]
    return build("Cheeks", parts, colors=colors, recalc=False)


TUFT_ORIGIN = (0.06, 0.0, 0.84)
# (tilt in degrees, clockwise from straight up, length, half width, depth offset, curl)
PETALS = [(6, 0.62, 0.17, -0.03, 0.22), (42, 0.56, 0.17, 0.05, 0.2), (78, 0.4, 0.13, 0.1, 0.12)]
LEAF = (-40, 0.38, 0.1, -0.02, -0.1)


def blob(tilt, length, half_width, y_offset, curl, thickness, sphere):
    o = Vector(TUFT_ORIGIN)
    a = math.radians(tilt)
    out = []
    for u in sphere:
        lz = (u.z + 1) / 2 * length
        lx = u.x * half_width * (0.75 + 0.25 * math.sin(math.pi * lz / length)) + curl * (lz / length) ** 2
        out.append(o + Vector((lx * math.cos(a) + lz * math.sin(a), u.y * thickness + y_offset, -lx * math.sin(a) + lz * math.cos(a))))
    return out


def tuft(M):
    sphere, faces = unit_sphere(24, 16)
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
    for blocks in (bpy.data.meshes, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
        for b in list(blocks):
            if b.users == 0:
                blocks.remove(b)


def studio():
    scene = bpy.context.scene
    # Same framing as the web canvas: fov 30 (vertical), 1 : 1.1, paws on the bottom edge
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    cam.data.sensor_fit = "VERTICAL"
    cam.data.angle_y = math.radians(30)
    cam.location = (0, -6.2, 0.62)
    cam.rotation_euler = (math.radians(90), 0, 0)
    scene.collection.objects.link(cam)
    scene.camera = cam

    sun = bpy.data.objects.new("Key", bpy.data.lights.new("Key", "SUN"))
    sun.data.energy = 3
    sun.rotation_euler = Vector((1, 1.8, -5)).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(sun)

    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    if hasattr(world, "use_nodes"):
        world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = (0.6, 0.6, 0.6, 1)

    try:
        scene.render.engine = "BLENDER_EEVEE"
    except TypeError:
        scene.render.engine = "BLENDER_EEVEE_NEXT"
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
    return [body(M), paws(M), eyes(M), mouth(M), cheeks(M), tuft(M)]


def export(raw_glb):
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, "adey-mascot.blend"))
    bpy.ops.export_scene.gltf(
        filepath=raw_glb,
        export_format="GLB",
        export_yup=True,
        export_apply=True,
        export_morph=True,
        export_morph_normal=True,
        export_cameras=False,
        export_lights=False,
    )
    scene = bpy.context.scene
    scene.render.filepath = os.path.join(HERE, "adey-mascot.webp")
    scene.render.image_settings.file_format = "WEBP"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.quality = 90
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    raw = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else os.path.join(tempfile.gettempdir(), "adey-mascot.raw.glb")
    clear()
    character()
    studio()
    export(raw)
