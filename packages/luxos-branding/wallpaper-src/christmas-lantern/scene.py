"""Christmas lantern wallpaper: renders one layer per group of lights, animate.py mixes them into the video.

    blender -b --factory-startup -P scene.py -- OUT_DIR [PERCENT] [SAMPLES] [LAYER ...]
"""
import math
import random
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector, noise

ARGS = sys.argv[sys.argv.index("--") + 1:]
OUT = Path(ARGS[0])
PERCENT = int(ARGS[1]) if len(ARGS) > 1 else 50
SAMPLES = int(ARGS[2]) if len(ARGS) > 2 else 64
LAYERS = ARGS[3:] or ["sky", "candle", "lights0", "lights1", "lights2", "mask"]
random.seed(24)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
subjects = []           # objects in front of the far snowflakes
lights = {name: [] for name in ("sky", "candle", "lights0", "lights1", "lights2")}


# ---- materials ---------------------------------------------------------------------------------------------------

def material(name, color, roughness=0.5, metallic=0.0, **extra):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    shader = m.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Roughness"].default_value = roughness
    shader.inputs["Metallic"].default_value = metallic
    for key, value in extra.items():
        shader.inputs[key.replace("_", " ")].default_value = value
    return m


def add_bump(m, scale, strength, distance=0.01, detail=6):
    nodes, links = m.node_tree.nodes, m.node_tree.links
    texture = nodes.new("ShaderNodeTexNoise")
    texture.inputs["Scale"].default_value = scale
    texture.inputs["Detail"].default_value = detail
    where = nodes.new("ShaderNodeTexCoord")
    bump = nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = strength
    bump.inputs["Distance"].default_value = distance
    links.new(where.outputs["Object"], texture.inputs["Vector"])
    links.new(texture.outputs["Fac"], bump.inputs["Height"])
    links.new(bump.outputs["Normal"], nodes["Principled BSDF"].inputs["Normal"])
    return m


def emission(name, color, strength):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.node_tree.nodes.clear()
    shader = m.node_tree.nodes.new("ShaderNodeEmission")
    shader.inputs["Color"].default_value = (*color, 1)
    shader.inputs["Strength"].default_value = strength
    out = m.node_tree.nodes.new("ShaderNodeOutputMaterial")
    m.node_tree.links.new(shader.outputs[0], out.inputs[0])
    return m


def pane_glass():
    """Thin glass: clear, with reflections at the edges."""
    m = bpy.data.materials.new("pane")
    m.use_nodes = True
    nodes, links = m.node_tree.nodes, m.node_tree.links
    nodes.clear()
    fresnel = nodes.new("ShaderNodeFresnel")
    fresnel.inputs["IOR"].default_value = 1.45
    clear = nodes.new("ShaderNodeBsdfTransparent")
    glossy = nodes.new("ShaderNodeBsdfGlossy")
    glossy.inputs["Roughness"].default_value = 0.03
    mix = nodes.new("ShaderNodeMixShader")
    out = nodes.new("ShaderNodeOutputMaterial")
    links.new(fresnel.outputs[0], mix.inputs[0])
    links.new(clear.outputs[0], mix.inputs[1])
    links.new(glossy.outputs[0], mix.inputs[2])
    links.new(mix.outputs[0], out.inputs[0])
    return m


SNOW = add_bump(material("snow", (0.86, 0.9, 0.97), 0.55, Subsurface_Weight=0.35, Subsurface_Scale=0.06), 38, 0.5, 0.02)
METAL = add_bump(material("metal", (0.055, 0.04, 0.032), 0.36, 1.0), 14, 0.15)
METAL.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.16, 0.1, 0.06, 1)
BRASS = material("brass", (0.9, 0.62, 0.25), 0.22, 1.0)
RED = material("red", (0.62, 0.012, 0.02), 0.07, 0.85, Coat_Weight=1.0)
GOLD = add_bump(material("gold", (0.95, 0.58, 0.2), 0.3, 1.0), 120, 0.12, 0.004)
BLUE = material("blue", (0.02, 0.09, 0.28), 0.08, 0.85, Coat_Weight=1.0)
WAX = material("wax", (0.95, 0.85, 0.68), 0.45, Subsurface_Weight=0.8, Subsurface_Scale=0.14)
NEEDLE = material("needle", (0.022, 0.085, 0.04), 0.5)
WOOD = material("wood", (0.1, 0.05, 0.025), 0.8)
BERRY = material("berry", (0.55, 0.01, 0.015), 0.18, Coat_Weight=0.6)
FOREST = material("forest", (0.012, 0.03, 0.035), 0.9)
TREE = material("tree", (0.012, 0.05, 0.03), 0.8)


# ---- shapes ------------------------------------------------------------------------------------------------------

def mesh_object(name, vertices, faces, mat, smooth=True, subject=True):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.materials.append(mat)
    if smooth:
        mesh.shade_smooth()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    if subject:
        subjects.append(obj)
    return obj


def finish(mat, bevel=0.0, smooth=True, subject=True):
    obj = bpy.context.object
    obj.data.materials.append(mat)
    if bevel:
        mod = obj.modifiers.new("bevel", "BEVEL")
        mod.width = bevel
        mod.segments = 3
    if smooth:
        obj.data.shade_smooth()
    if subject:
        subjects.append(obj)
    return obj


def box(center, size, mat, bevel=0.015):
    bpy.ops.mesh.primitive_cube_add(size=1, location=center)
    bpy.context.object.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    return finish(mat, bevel, smooth=False)


def cylinder(center, radius, height, mat, bevel=0.0, rotation=(0, 0, 0)):
    bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=radius, depth=height, location=center, rotation=rotation)
    obj = finish(mat, bevel, smooth=False)
    obj.data.shade_smooth()
    obj.modifiers.new("edges", "EDGE_SPLIT").split_angle = math.radians(40)
    return obj


def ball(center, radius, mat, subject=True, segments=96):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=segments // 2, radius=radius, location=center)
    return finish(mat, subject=subject)


def ring(center, radius, thickness, mat, rotation=(0, 0, 0)):
    bpy.ops.mesh.primitive_torus_add(major_radius=radius, minor_radius=thickness, major_segments=64, minor_segments=20,
                                     location=center, rotation=rotation)
    return finish(mat)


# ---- snow on the ground --------------------------------------------------------------------------------------------

DENTS = []      # [x, y, radius, depth]: things sink into the snow and push up a small rim


def ground_height(x, y):
    h = 0.16 * noise.noise((x * 0.35, y * 0.35, 1.7)) + 0.05 * noise.noise((x * 1.3, y * 1.3, 5.1))
    h += 0.012 * noise.noise((x * 5, y * 5, 2.2))
    h += 0.035 * max(0.0, y - 2.0)
    for dx, dy, radius, depth in DENTS:
        d = math.hypot(x - dx, y - dy) / radius
        h += -depth * math.exp(-(d ** 4)) + 0.35 * depth * math.exp(-((d - 1.25) / 0.22) ** 2)
    return h


def ground():
    xs = np.concatenate([np.linspace(-14, -4, 60, False), np.linspace(-4, 4, 420, False), np.linspace(4, 14, 60)])
    ys = np.concatenate([np.linspace(-5, 2.5, 380, False), np.linspace(2.5, 16, 90)])
    vertices = [(x, y, ground_height(x, y)) for y in ys for x in xs]
    w = len(xs)
    faces = [(j * w + i, j * w + i + 1, (j + 1) * w + i + 1, (j + 1) * w + i) for j in range(len(ys) - 1) for i in range(w - 1)]
    mesh_object("ground", vertices, faces, SNOW)


# ---- lantern -----------------------------------------------------------------------------------------------------

def pyramid(z0, z1, half0, half1, steps=1, bumps=0.0):
    """Four sided roof as a grid, so that the snow on it can be uneven."""
    vertices, faces, n = [], [], 40
    for j in range(steps + 1):
        t = j / steps
        half = half0 + (half1 - half0) * t
        for i in range(n * 4):
            side, u = divmod(i, n)
            u = u / n * 2 - 1
            x, y = [(u, -1), (1, u), (-u, 1), (-1, -u)][side]
            r = 1 - 0.1 * bumps * (abs(u) ** 6)
            p = Vector((x * half * r, y * half * r, z0 + (z1 - z0) * t))
            if bumps:
                p += Vector((x, y, 1.2)) * bumps * 0.07 * (0.6 + noise.noise(p * 2.3 + Vector((9, 2, 4))))
            vertices.append(p)
    for j in range(steps):
        for i in range(n * 4):
            k = (i + 1) % (n * 4)
            faces.append((j * n * 4 + i, j * n * 4 + k, (j + 1) * n * 4 + k, (j + 1) * n * 4 + i))
    faces.append(tuple(range(n * 4))[::-1])
    faces.append(tuple(steps * n * 4 + i for i in range(n * 4)))
    return vertices, faces


def lantern(at, turn):
    before = len(subjects)
    half, z0, z1 = 0.46, 0.2, 1.52
    for x, y in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
        ball((x * 0.45, y * 0.45, 0.03), 0.06, METAL, segments=32)
        box((x * half, y * half, (z0 + z1) / 2), (0.075, 0.075, z1 - z0), METAL)
    box((0, 0, 0.1), (1.18, 1.18, 0.09), METAL, 0.03)
    box((0, 0, 0.17), (1.04, 1.04, 0.07), METAL, 0.02)
    box((0, 0, z1 + 0.03), (1.06, 1.06, 0.08), METAL, 0.02)
    box((0, 0, z1 + 0.1), (1.26, 1.26, 0.06), METAL, 0.025)
    for side in range(4):
        spin = Matrix.Rotation(side * math.pi / 2, 4, "Z")
        for center, size in (((0, -half, 1.27), (0.92, 0.03, 0.028)), ((0, -half, 0.25), (0.9, 0.045, 0.06)), ((0, -half, 1.47), (0.9, 0.045, 0.06))):
            bar = box(center, size, METAL, 0.006)
            bar.matrix_world = spin @ bar.matrix_world
        bpy.ops.mesh.primitive_plane_add(size=1, location=(0, -half + 0.012, 0.86), rotation=(math.pi / 2, 0, 0))
        bpy.context.object.scale = (0.88, z1 - z0, 1)
        pane = finish(PANE, smooth=False)
        bpy.context.view_layer.update()
        pane.matrix_world = spin @ pane.matrix_world
    mesh_object("roof", *pyramid(z1 + 0.12, 2.02, 0.6, 0.17), METAL, smooth=False)
    cylinder((0, 0, 2.1), 0.15, 0.2, METAL, 0.01)
    for k in range(8):
        a = k * math.pi / 4
        box((0.15 * math.cos(a), 0.15 * math.sin(a), 2.1), (0.03, 0.03, 0.15), BRASS, 0.004)
    cylinder((0, 0, 2.22), 0.21, 0.05, METAL, 0.015)
    ring((0, 0, 2.43), 0.18, 0.02, METAL, (math.pi / 2, 0, 0.5))
    snow = mesh_object("roof snow", *pyramid(z1 + 0.12, 2.1, 0.66, 0.2, 40, 1.0), SNOW)
    snow.modifiers.new("smooth", "SUBSURF").render_levels = 1
    bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=32, radius=0.215, location=(0, 0, 2.245))
    bpy.context.object.scale = (1, 1, 0.42)
    finish(SNOW)
    candle()
    place = Matrix.Translation(at) @ Matrix.Rotation(turn, 4, "Z")
    bpy.context.view_layer.update()
    for obj in subjects[before:] + lights["candle"]:
        obj.matrix_world = place @ obj.matrix_world


def candle():
    vertices, faces, n = [], [], 72
    profile = [(0.215, 0.2), (0.215, 0.5), (0.213, 0.78), (0.205, 0.835), (0.185, 0.845), (0.15, 0.8), (0.0, 0.785)]
    for r, z in profile:
        for i in range(n):
            a = 2 * math.pi * i / n
            wave = 0.035 * noise.noise((math.cos(a) * 1.3, math.sin(a) * 1.3, 3)) if z > 0.6 else 0
            vertices.append((r * math.cos(a), r * math.sin(a), z + wave))
    for j in range(len(profile) - 1):
        faces += [(j * n + i, j * n + (i + 1) % n, (j + 1) * n + (i + 1) % n, (j + 1) * n + i) for i in range(n)]
    mesh_object("candle", vertices, faces, WAX)
    cylinder((0, 0, 0.82), 0.01, 0.1, WOOD)
    # flame: a drop, bright yellow in the middle
    vertices, faces, n, m = [], [], 32, 24
    for j in range(m + 1):
        t = j / m
        r = 0.052 * math.sin(math.pi * t ** 0.62) * (1 - 0.25 * t)
        vertices += [(r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), 0.845 + 0.27 * t) for i in range(n)]
    faces = [(j * n + i, j * n + (i + 1) % n, (j + 1) * n + (i + 1) % n, (j + 1) * n + i) for j in range(m) for i in range(n)]
    flame = mesh_object("flame", vertices, faces, emission("flame", (1.0, 0.5, 0.14), 42))
    flame.visible_shadow = False
    data = bpy.data.lights.new("candle", "POINT")
    data.energy, data.color, data.shadow_soft_size = 120, (1.0, 0.5, 0.17), 0.05
    lamp = bpy.data.objects.new("candle", data)
    lamp.location = (0, 0, 1.0)
    scene.collection.objects.link(lamp)
    lights["candle"] += [flame, lamp]
    subjects.remove(flame)


# ---- baubles, twigs, trees -----------------------------------------------------------------------------------------

def bauble(x, y, radius, mat, tilt):
    z = ground_height(x, y) + radius * 0.97
    ball((x, y, z), radius, mat)
    up = Euler(tilt).to_matrix() @ Vector((0, 0, 1))
    center = Vector((x, y, z))
    cylinder(center + up * radius * 1.03, radius * 0.2, radius * 0.2, BRASS, 0.006, tilt)
    turn = Euler(tilt).to_matrix() @ Euler((math.pi / 2, 0, 0.6)).to_matrix()
    ring(center + up * radius * 1.24, radius * 0.12, radius * 0.018, BRASS, turn.to_euler())


def twig_mesh(points, vertices, faces, needle, density):
    """Needles around a line of points."""
    for a, b in zip(points, points[1:]):
        along = (b - a).normalized()
        side = along.orthogonal().normalized()
        for _ in range(int((b - a).length * density)):
            base = a.lerp(b, random.random())
            out = Matrix.Rotation(random.uniform(0, 2 * math.pi), 3, along) @ side
            direction = (along * random.uniform(0.55, 1.1) + out).normalized()
            length = needle * random.uniform(0.7, 1.1)
            across = direction.cross(out).normalized() * 0.006 if direction.cross(out).length > 1e-4 else side * 0.006
            lift = direction.cross(across).normalized() * 0.006
            tip = base + direction * length + Vector((0, 0, -0.012))
            k = len(vertices)
            middle = base + direction * length * 0.5
            vertices += [base - across * 0.6, base + across * 0.6, middle + across + lift, middle - across + lift, tip]
            faces += [(k, k + 1, k + 2, k + 3), (k + 3, k + 2, k + 4)]


def branch(start, heading, length, rise=0.1, needle=0.2):
    """A fir branch lying on the snow."""
    vertices, faces, stems = [], [], []
    direction = Vector((math.cos(heading), math.sin(heading), 0))
    side = Vector((-direction.y, direction.x, 0))
    start = Vector(start)

    def line(origin, way, size, up):
        points = []
        for i in range(9):
            t = i / 8
            p = origin + way * size * t
            z = ground_height(p.x, p.y) + 0.07 + up * math.sin(t * math.pi * 0.6)
            points.append(Vector((p.x, p.y, max(z, origin.z * (1 - t) + z * t if i else z))))
        return points
    main = line(start, direction, length, rise)
    stems.append(main)
    for i in range(1, 7):
        t = i / 7.5
        origin = start + direction * length * t
        for sign in (-1, 1):
            way = (direction * 0.85 + side * sign * random.uniform(0.6, 0.85)).normalized()
            stems.append(line(origin, way, length * 0.5 * (1 - t * 0.75), rise * 0.8))
    for stem in stems:
        twig_mesh(stem, vertices, faces, needle, 520)
    mesh_object("needles", vertices, faces, NEEDLE_FROST, smooth=False)
    for stem in stems:
        curve = bpy.data.curves.new("stem", "CURVE")
        curve.dimensions, curve.bevel_depth = "3D", 0.011
        spline = curve.splines.new("POLY")
        spline.points.add(len(stem) - 1)
        for point, p in zip(spline.points, stem):
            point.co = (*p, 1)
        curve.materials.append(WOOD)
        obj = bpy.data.objects.new("stem", curve)
        scene.collection.objects.link(obj)
        subjects.append(obj)


def frosted_needles():
    m = material("needle frost", (0.02, 0.09, 0.045), 0.45)
    nodes, links = m.node_tree.nodes, m.node_tree.links
    where = nodes.new("ShaderNodeTexCoord")
    texture = nodes.new("ShaderNodeTexNoise")
    texture.inputs["Scale"].default_value = 3.2
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[1].position = 0.5, 0.72
    ramp.color_ramp.elements[0].color = (0.018, 0.085, 0.042, 1)
    ramp.color_ramp.elements[1].color = (0.6, 0.7, 0.78, 1)
    links.new(where.outputs["Object"], texture.inputs["Vector"])
    links.new(texture.outputs["Fac"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], nodes["Principled BSDF"].inputs["Base Color"])
    return m


def berries(x, y, count):
    for _ in range(count):
        a, r = random.uniform(0, 2 * math.pi), random.uniform(0.0, 0.13)
        px, py = x + r * math.cos(a), y + r * math.sin(a)
        ball((px, py, ground_height(px, py) + random.uniform(0.1, 0.2)), random.uniform(0.042, 0.055), BERRY, segments=32)


def fir(x, y, height, radius, mat):
    vertices, faces, n = [], [], 60
    z0 = ground_height(x, y) - 0.2
    layers = 9
    for layer in range(layers):
        t = layer / layers
        base = len(vertices)
        bottom, top = z0 + height * t, z0 + height * min(1.0, t + 0.26)
        for i in range(n):
            a = 2 * math.pi * i / n
            r = radius * (1 - t) * random.uniform(0.72, 1.08)
            vertices.append((x + r * math.cos(a), y + r * math.sin(a), bottom - random.uniform(0, 0.06) * height))
        vertices.append((x, y, top))
        faces += [(base + i, base + (i + 1) % n, base + n) for i in range(n)]
    mesh_object("fir", vertices, faces, mat, smooth=False, subject=False)


def fairy_lights(x, y, height, radius, count):
    colors = [emission("lights%d" % k, color, power) for k, (color, power) in enumerate(
        (((1.0, 0.56, 0.2), 60), ((1.0, 0.62, 0.3), 60), ((1.0, 0.27, 0.1), 60)))]
    z0 = ground_height(x, y)
    for i in range(count):
        t = (i + 0.5) / count
        t = 1 - math.sqrt(1 - t * 0.97)
        a = i * 2.39996
        r = radius * (1 - t) * 1.02
        group = random.choice((0, 0, 1, 1, 2))
        bulb = ball((x + r * math.cos(a), y + r * math.sin(a), z0 + height * t), 0.028, colors[group], subject=False, segments=16)
        lights["lights%d" % group].append(bulb)
    star = ball((x, y, z0 + height + 0.08), 0.075, colors[1], subject=False, segments=16)
    lights["lights1"].append(star)
    return colors


def far_lights(colors):
    """A village behind: single warm lights near the horizon."""
    for _ in range(46):
        y = random.uniform(9, 15)
        x = random.uniform(-9, 9)
        z = ground_height(x, y) + random.uniform(0.1, 1.5)
        group = random.choice((0, 1, 1, 2))
        lights["lights%d" % group].append(ball((x, y, z), 0.024, colors[group], subject=False, segments=16))


# ---- light and camera ----------------------------------------------------------------------------------------------

def sky():
    world = bpy.data.worlds.new("sky")
    scene.world = world
    world.use_nodes = True
    nodes, links = world.node_tree.nodes, world.node_tree.links
    where = nodes.new("ShaderNodeTexCoord")
    split = nodes.new("ShaderNodeSeparateXYZ")
    ramp = nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position, ramp.color_ramp.elements[0].color = 0.0, (0.13, 0.12, 0.24, 1)
    ramp.color_ramp.elements[1].position, ramp.color_ramp.elements[1].color = 0.65, (0.012, 0.03, 0.095, 1)
    middle = ramp.color_ramp.elements.new(0.16)
    middle.color = (0.05, 0.075, 0.2, 1)
    links.new(where.outputs["Generated"], split.inputs[0])
    links.new(split.outputs["Z"], ramp.inputs["Fac"])
    links.new(ramp.outputs["Color"], nodes["Background"].inputs["Color"])
    nodes["Background"].inputs["Strength"].default_value = 1.0
    # moonlight from the left, a soft cool light from the back
    for name, at, size, energy, color in (("moon", (-5, -2.5, 6), 1.6, 330, (0.55, 0.7, 1.0)),
                                          ("rim", (4.5, 5, 4), 3.0, 260, (0.4, 0.56, 1.0))):
        data = bpy.data.lights.new(name, "AREA")
        data.size, data.energy, data.color = size, energy, color
        lamp = bpy.data.objects.new(name, data)
        lamp.location = at
        lamp.rotation_euler = (Vector((0, 0, 0.6)) - Vector(at)).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(lamp)
        lights["sky"].append(lamp)


def camera():
    data = bpy.data.cameras.new("camera")
    data.lens = 50
    data.dof.use_dof = True
    at, target = Vector((-0.45, -7.7, 1.45)), Vector((-0.3, 0, 1.2))
    data.dof.focus_distance = (Vector((0.6, -0.45, 1.0)) - at).length
    data.dof.aperture_fstop = 0.26
    data.dof.aperture_blades = 0
    obj = bpy.data.objects.new("camera", data)
    obj.location = at
    obj.rotation_euler = (target - at).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(obj)
    scene.camera = obj


# ---- rendering ---------------------------------------------------------------------------------------------------

def setup_render():
    scene.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = kind
            prefs.get_devices()
        except TypeError:
            continue
        found = [d for d in prefs.devices if d.type == kind]
        if found:
            for d in prefs.devices:
                d.use = d.type == kind
            scene.cycles.device = "GPU"
            break
    print("device", scene.cycles.device, prefs.compute_device_type)
    sys.stdout.flush()
    scene.cycles.samples = SAMPLES
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.max_bounces = 8
    scene.cycles.sample_clamp_indirect = 6
    scene.cycles.caustics_reflective = scene.cycles.caustics_refractive = False
    scene.render.resolution_x, scene.render.resolution_y = 1920, 1080
    scene.render.resolution_percentage = PERCENT
    scene.render.image_settings.file_format = "OPEN_EXR"
    scene.render.image_settings.color_depth = "16"
    scene.view_settings.view_transform = "Raw"


def show_only(layer):
    for name, objects in lights.items():
        for obj in objects:
            obj.hide_render = obj.type == "LIGHT" and name != layer
    for name in ("flame", "lights0", "lights1", "lights2"):
        node = next(n for n in bpy.data.materials[name].node_tree.nodes if n.type == "EMISSION")
        node["power"] = node.get("power", node.inputs["Strength"].default_value)
        node.inputs["Strength"].default_value = node["power"] if name == {"candle": "flame"}.get(layer, layer) else 0.0
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 1.0 if layer == "sky" else 0.0


def mask_materials():
    white, black = emission("white", (1, 1, 1), 1), emission("black", (0, 0, 0), 0)
    for obj in scene.objects:
        if obj.type in ("MESH", "CURVE"):
            obj.data.materials.clear()
            obj.data.materials.append(white if obj in subjects else black)


def render(layer):
    show_only(layer)
    if layer == "mask":
        mask_materials()
        scene.cycles.samples = 32
    path = OUT / f"{layer}.exr"
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(str(path))
    image.colorspace_settings.name = "Non-Color"
    pixels = np.empty(len(image.pixels), np.float32)
    image.pixels.foreach_get(pixels)
    w, h = image.size
    np.save(OUT / f"{layer}.npy", pixels.reshape(h, w, 4)[::-1, :, :3])


PANE = pane_glass()
NEEDLE_FROST = frosted_needles()
LANTERN = (0.95, 0.1)
DENTS += [[LANTERN[0], LANTERN[1], 0.92, 0.07], [-0.62, -0.55, 0.36, 0.09], [-1.42, -0.1, 0.3, 0.07], [-0.12, -1.25, 0.2, 0.05]]
ground()
lantern((*LANTERN, ground_height(*LANTERN) + 0.02), 0.36)
bauble(-0.62, -0.55, 0.42, RED, (0.5, -0.45, 0))
bauble(-1.42, -0.1, 0.34, GOLD, (-0.2, 0.7, 0))
bauble(-0.12, -1.25, 0.22, BLUE, (0.7, 0.5, 0))
branch((-0.1, 0.45, 0), math.radians(168), 2.3)
branch((-0.3, 0.1, 0), math.radians(200), 1.9)
branch((1.5, -0.35, 0), math.radians(-28), 1.5)
branch((1.6, 0.3, 0), math.radians(12), 1.7)
berries(-0.95, 0.15, 7)
berries(1.85, -0.35, 6)
fir(-3.0, 6.5, 5.2, 1.75, TREE)
bulbs = fairy_lights(-3.0, 6.5, 5.0, 1.75, 150)
far_lights(bulbs)
for _ in range(26):
    fir(random.uniform(-11, 11), random.uniform(11, 15.5), random.uniform(3.0, 5.6), random.uniform(0.9, 1.5), FOREST)
sky()
camera()
setup_render()
OUT.mkdir(parents=True, exist_ok=True)
for layer in LAYERS:
    render(layer)
