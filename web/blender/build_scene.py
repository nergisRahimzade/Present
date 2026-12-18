"""Builds the gift box and snow globe for the Present opening animation.

Run:  python build_scene.py out.glb   (with the `bpy` module, Blender 5.3)
Names matter: the web page animates objects by these names.
Blender is Z-up; the glTF exporter converts to Y-up.
"""
import math
import sys

import random

import bpy
import bmesh  # noqa: E402  (must come after bpy)

random.seed(7)

OUT = sys.argv[-1] if sys.argv[-1].endswith('.glb') else 'present.glb'

bpy.ops.wm.read_factory_settings(use_empty=True)
scn = bpy.context.scene

PALETTE = {
    'Wine': (0x7A, 0x2E, 0x3A), 'Gold': (0xB8, 0x97, 0x5A), 'Spruce': (0x2F, 0x4A, 0x42),
    'Ivory': (0xF5, 0xF0, 0xE8), 'Charcoal': (0x2B, 0x2B, 0x2B), 'Trunk': (0x5A, 0x46, 0x36),
    'Glass': (0xFF, 0xFF, 0xFF), 'Star': (0xE2, 0xC2, 0x7A),
}


def srgb_to_linear(c):
    c /= 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


MATS = {}
for name, rgb in PALETTE.items():
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*[srgb_to_linear(v) for v in rgb], 1)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get('Principled BSDF')
    bsdf.inputs['Base Color'].default_value = m.diffuse_color
    bsdf.inputs['Roughness'].default_value = 0.6
    MATS[name] = m


def empty(name, parent=None, loc=(0, 0, 0)):
    o = bpy.data.objects.new(name, None)
    scn.collection.objects.link(o)
    o.parent = parent
    o.location = loc
    return o


def finish(name, mat, parent, loc=(0, 0, 0), rot=(0, 0, 0), smooth=False):
    o = bpy.context.active_object
    o.name = name
    o.data.name = name
    o.data.materials.append(MATS[mat])
    o.parent = parent
    o.location = loc
    o.rotation_euler = rot
    if smooth:
        bpy.ops.object.shade_smooth()
    return o


def box(name, size, mat, parent, loc=(0, 0, 0), rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1)
    o = bpy.context.active_object
    o.scale = size
    bpy.ops.object.transform_apply(scale=True)
    return finish(name, mat, parent, loc, rot)


# ---------------- Present ----------------
S, T, RW = 1.2, 0.05, 0.16  # box size, wall thickness, ribbon width
present = empty('Present')
box('Floor', (S, S, T), 'Wine', present, (0, 0, T / 2))

# Each wall hangs from a hinge empty on its bottom edge. In glTF space:
# front = +Z, back = -Z, right = +X, left = -X (Blender front is -Y).
walls = {
    'Front': ((0, -S / 2, 0), 0, S),
    'Back': ((0, S / 2, 0), math.pi, S),
    'Right': ((S / 2, 0, 0), math.pi / 2, S - 2 * T),
    'Left': ((-S / 2, 0, 0), -math.pi / 2, S - 2 * T),
}
for side, (pos, yaw, width) in walls.items():
    hinge = empty(f'Hinge_{side}', present, pos)
    face = empty(f'Face_{side}', hinge)
    face.rotation_euler = (0, 0, yaw)
    # Wall sits just inside the hinge line, its outer face at local -Y.
    box(f'Wall_{side}', (width, T, S), 'Wine', face, (0, T / 2, S / 2))
    box(f'Ribbon_{side}', (RW, 0.012, S), 'Gold', face, (0, -0.006, S / 2))

lid = empty('Lid', present, (0, 0, S + 0.1))
box('LidBox', (S + 0.08, S + 0.08, 0.2), 'Wine', lid)
box('LidBandA', (RW, S + 0.092, 0.212), 'Gold', lid)
box('LidBandB', (S + 0.092, RW, 0.212), 'Gold', lid)
bow = empty('Bow', lid, (0, 0, 0.1))
for i, s in enumerate((-1, 1)):
    bpy.ops.mesh.primitive_torus_add(major_radius=0.17, minor_radius=0.045, major_segments=32, minor_segments=12)
    loop = finish(f'BowLoop{i}', 'Gold', bow, (0.16 * s, 0, 0.13), (math.pi / 2 - 0.5, 0.35 * s, 0), smooth=True)
    loop.scale = (1, 1, 0.7)
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.07, segments=16, ring_count=12)
finish('Knot', 'Gold', bow, (0, 0, 0.12), smooth=True)

# ---------------- Snow globe ----------------
globe = empty('Globe')
bpy.ops.mesh.primitive_cone_add(vertices=64, radius1=1.08, radius2=0.95, depth=0.42)
finish('Base', 'Charcoal', globe, (0, 0, -0.62), smooth=True)
bpy.ops.mesh.primitive_torus_add(major_radius=0.9, minor_radius=0.035, major_segments=64, minor_segments=10)
finish('BaseRing', 'Gold', globe, (0, 0, -0.41), smooth=True)
bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=1.12, depth=0.08)
finish('Plinth', 'Wine', globe, (0, 0, -0.87), smooth=True)

spinner = empty('Spinner', globe)
bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=0.9, depth=0.12)
finish('Ground', 'Ivory', spinner, (0, 0, -0.38), smooth=True)


def tree(name, x, y, h):
    t = empty(name, spinner, (x, y, -0.32))
    for i in range(3):
        r, ch = (0.26 - i * 0.065) * h, 0.34 * h
        bpy.ops.mesh.primitive_cone_add(vertices=7, radius1=r, radius2=0, depth=ch)
        finish(f'{name}_Tier{i}', 'Spruce', t, (0, 0, 0.12 * h + i * 0.17 * h + ch / 2))
    bpy.ops.mesh.primitive_cylinder_add(vertices=6, radius=0.03 * h, depth=0.14 * h)
    finish(f'{name}_Trunk', 'Trunk', t, (0, 0, 0.07 * h))
    return t


ORNAMENT_COLORS = ['Wine', 'Gold', 'Ivory', 'Gold', 'Wine']


def ornaments(t, h, count):
    # Small baubles on the surface of the cone tiers.
    for k in range(count):
        i = k % 3
        r, ch = (0.26 - i * 0.065) * h, 0.34 * h
        frac = random.uniform(0.15, 0.55)
        z = 0.12 * h + i * 0.17 * h + ch * frac
        rad = r * (1 - frac) + 0.012
        a = random.uniform(0, 2 * math.pi)
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.028 * (0.8 + h * 0.2), segments=10, ring_count=6)
        finish(f'{t.name}_Bauble{k}', ORNAMENT_COLORS[k % len(ORNAMENT_COLORS)], t,
               (math.cos(a) * rad, math.sin(a) * rad, z), smooth=True)


def star(name, parent, loc, outer=0.13, inner=0.055, depth=0.045):
    # A faceted five-point star facing the viewer (Blender -Y), bulged at the centre.
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    ring = []
    for i in range(10):
        a = math.pi / 2 + i * math.pi / 5
        r = outer if i % 2 == 0 else inner
        ring.append(bm.verts.new((math.cos(a) * r, 0, math.sin(a) * r)))
    front = bm.verts.new((0, -depth, 0))
    back = bm.verts.new((0, depth, 0))
    for i in range(10):
        a, b = ring[i], ring[(i + 1) % 10]
        bm.faces.new((a, b, front))
        bm.faces.new((b, a, back))
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    scn.collection.objects.link(o)
    o.data.materials.append(MATS['Star'])
    o.parent = parent
    o.location = loc
    return o


# (x, y) in Blender = (x, -z) in glTF
TREES = [(0, -0.05, 1.35, 9), (-0.42, 0.18, 0.95, 5), (0.45, 0.12, 1.05, 6), (0.18, -0.48, 0.75, 4), (-0.3, -0.42, 0.7, 4)]
for i, (x, z, h, n) in enumerate(TREES):
    t = tree(f'Tree{i}', x, -z, h)
    ornaments(t, h, n)
# The star sits on the tallest tree.
big = TREES[0]
star('Star', bpy.data.objects['Tree0'], (0, 0, 0.8 * big[2] + 0.06))

mini = empty('MiniPresent', spinner, (0.12, -0.3, -0.25))
mini.rotation_euler = (0, 0, 0.5)
box('MiniBox', (0.16, 0.16, 0.14), 'Wine', mini)
box('MiniBandA', (0.035, 0.165, 0.145), 'Gold', mini)
box('MiniBandB', (0.165, 0.035, 0.145), 'Gold', mini)

# Dome: a sphere with the bottom cut off where it meets the base.
bpy.ops.mesh.primitive_uv_sphere_add(radius=1, segments=96, ring_count=48)
dome = finish('Dome', 'Glass', globe, smooth=True)
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='DESELECT')
bpy.ops.object.mode_set(mode='OBJECT')
cut = math.cos(math.pi * 0.79)  # same opening as before
for v in dome.data.vertices:
    v.select = v.co.z < cut - 1e-4
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.delete(type='VERT')
bpy.ops.object.mode_set(mode='OBJECT')

bpy.ops.export_scene.gltf(filepath=OUT, export_format='GLB', export_yup=True, export_apply=True,
                          export_materials='EXPORT', export_animations=False, export_cameras=False, export_lights=False)
print('wrote', OUT)
