"""
Alaris Médica · Sala de hospitalización (3 camas) + cuarto técnico de gases medicinales.

Escenario AMPLIADO e INDEPENDIENTE del escenario base (3d/build_scene.py, que no se modifica).
Parte de una copia de aquel script: mismas utilidades, materiales y render; nuevas etapas A–C.

  A  stage_architecture()  sala 9.2 × 5 m, tabique con vano de puerta que separa el cuarto técnico,
                           losa cortada, zócalos, rejilla de ventilación, cámara
  B  stage_pipes()         rack de 4 líneas desde la planta hasta la sala, derivaciones en T a cada
                           cabecero (tubo menor), pasamuros, válvulas, caja de zona + alarma, tomas
  C  stage_equipment()     cuarto técnico: equip_skid (vacío), equip_compressor (aire), equip_dryer;
                           sala: 3 × (cama, cabecero, monitor, lámpara, suero)
  D  stage_look()          materiales PBR, luz de estudio, AgX, Cycles
  E  stage_export()        public/models/alaris-ward.glb (Draco)

Coherencia técnica (fuente de cada línea = origen del pulso en la web):
  · vacío      skid de vacío (bombas + tanque receptor) en el cuarto técnico
  · aire       planta de aire: compresores sobre tanque → secador de doble torre con filtros →
               estación reguladora en muro (aire medicinal, baja presión)
  · compresor  misma estación reguladora, salida de alta presión (aire para equipos neumáticos)
  · oxígeno    llega de la red central (tanque/manifold externo) por pasamuro de piso
  Del cuarto técnico el rack cruza el tabique, pasa por la caja de válvulas de zona (con panel de
  alarma de área) y recorre el muro del fondo; cada cama toma una derivación por línea.

Uso (desde la raíz del repo; ver 3d/ward/render_preview.sh y 3d/ward/export.sh):
  blender -b -P 3d/ward/build_ward.py -- --stage B --render 3d/ward/preview_B.png --res 1280x800
  blender -b -P 3d/ward/build_ward.py -- --stage D --render 3d/ward/card.png --res 2000x1250 --samples 128
  blender -b -P 3d/ward/build_ward.py -- --stage D --export public/models/alaris-ward.glb
  blender -b -P 3d/ward/build_ward.py -- --poster 3d/ward/card.png src/assets/renders/gas-network-ward.webp

Unidades: metros, Z arriba. glTF convierte a Y arriba: (x, y, z)blender -> (x, z, -y)three.
"""
import math
import os
import sys
from math import cos, pi, radians, sin, tan

import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector

# ═════════════════════════════ args ═════════════════════════════
ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def arg(name, default=None, n=1):
    if name not in ARGV:
        return default
    i = ARGV.index(name)
    return ARGV[i + 1] if n == 1 else ARGV[i + 1:i + 1 + n]


STAGE = arg("--stage", "D").upper()
RENDER = arg("--render")
RES = tuple(int(v) for v in arg("--res", "1280x800").lower().split("x"))
SAMPLES = int(arg("--samples", 64))
EXPORT = arg("--export")
SAVE = arg("--save")
POSTER = arg("--poster", n=2)
CAM = arg("--cam")  # inspección: "x,y,z,tx,ty,tz,lens" reemplaza la cámara principal

# ═════════════════════════════ dimensiones (m) ═════════════════════════════
ROOM_X, ROOM_Y, ROOM_H = 9.2, 5.0, 2.8  # interior total (cuarto técnico + sala)
WALL_T = 0.15  # muro
SLAB_T = 0.20  # losa de techo
FLOOR_T = 0.20  # losa de piso
SLAB_STRIP = 0.50  # franja de losa que se conserva junto a los muros (corte)
PLANT_X = 2.6  # cuarto técnico: x ∈ [0, PLANT_X]
PART_T = 0.12  # tabique entre cuarto técnico y sala
WARD_X0 = PLANT_X + PART_T
DOOR = (0.35, 1.30, 2.10)  # vano de puerta en el tabique: y0, y1, altura
PART_CUT = 1.0  # altura del corte del tabique (deja ver el cuarto técnico)
PART_FULL_Y = 4.35  # desde aquí hasta el muro del fondo el tabique conserva la altura completa
BEDS = [4.05, 6.10, 8.15]  # x del eje de cada cama (separación 2.05 m)

# tuberías
STANDOFF = 0.065  # eje del tubo a la cara del muro (canal unistrut 41 mm + abrazadera)
LANE = 0.075  # separación entre ejes
RACK_Z = 2.55  # eje de la línea superior en el recorrido horizontal
RISER_Y = 1.95  # montante en el muro izquierdo del cuarto técnico (carril 0)
X_END = BEDS[-1] + 0.85  # fin del rack (tapones)
BRANCH_J = 0.10  # salida de la T hacia la sala para bajar por delante de las otras líneas
BRANCH_R = 0.046  # radio de codo en derivaciones (≥ 3 × 15 mm)
BRANCH_ZS = 2.20  # cota donde la derivación vuelve al plano del muro
PIPES = [  # carril: nombre, Ø troncal, Ø derivación, desplazamiento de la toma respecto al eje de la cama
    ("pipe_vacio", 0.022, 0.015, +0.65),
    ("pipe_oxigeno", 0.022, 0.015, +0.43),
    ("pipe_aire", 0.015, 0.012, -0.43),
    ("pipe_compresor", 0.015, 0.012, -0.65),
]
HEADWALL = dict(half=0.85, z0=1.12, z1=1.45, y_face=4.89)
ZONE_BOX = (2.86, 3.30)  # x de la caja de válvulas de zona (a la entrada de la sala)

# equipos del cuarto técnico
SKID_ORIGIN = Vector((0.42, 0.85, 0.50))  # boquilla del tanque de vacío
AIR_SKID_Y = 3.0  # eje y del skid de aire comprimido
REG_Y = 3.94  # salida de la estación reguladora (inicio de aire y compresor)
AIR_Z = {2: 1.40, 3: 1.55}  # cota de salida de aire (k=2) y compresor (k=3)

# vista inicial (idéntica a la VIEW "ward" de src/components/ui/PipelinesViewer.astro)
VIEW = dict(target=(4.45, 2.55, 0.75), az=38, el=31, dist=19.8, lens=48.6)

# ═════════════════════════════ utilidades ═════════════════════════════
COLL = {}


def collection(name):
    if name not in COLL:
        c = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(c)
        COLL[name] = c
    return COLL[name]


MATS = {}


def mat(name):
    """Material por nombre. Antes de la etapa D todos son 'arcilla' neutra."""
    if name not in MATS:
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = (0.55, 0.56, 0.6, 1)
        b.inputs["Roughness"].default_value = 0.6
        MATS[name] = m
    return MATS[name]


def look_at(obj, target):
    d = Vector(target) - obj.location
    obj.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def frame_from(axis):
    """Matriz 4x4 que lleva +Z local al eje dado."""
    return Vector((0, 0, 1)).rotation_difference(Vector(axis).normalized()).to_matrix().to_4x4()


def basis(x, y, z, loc=(0, 0, 0)):
    m = Matrix((Vector(x), Vector(y), Vector(z))).transposed().to_4x4()
    m.translation = Vector(loc)
    return m


# ───── generadores de geometría (bmesh, en metros reales) ─────
def bm_box(sx, sy, sz):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(sx, sy, sz), verts=bm.verts)
    return bm


def bm_prism(pts, z0, z1):
    """Extruye un polígono 2D (CCW) entre z0 y z1."""
    bm = bmesh.new()
    lo = [bm.verts.new((x, y, z0)) for x, y in pts]
    hi = [bm.verts.new((x, y, z1)) for x, y in pts]
    bm.faces.new(list(reversed(lo)))
    bm.faces.new(hi)
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((lo[i], lo[j], hi[j], hi[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def bm_lathe(profile, seg=32):
    """Sólido de revolución alrededor de +Z. profile: [(r, z), …] de abajo hacia arriba."""
    bm = bmesh.new()
    angs = [2 * pi * i / seg for i in range(seg)]
    rings = []
    for r, z in profile:
        if r < 1e-7:
            rings.append([bm.verts.new((0, 0, z))])
        else:
            rings.append([bm.verts.new((r * cos(a), r * sin(a), z)) for a in angs])
    for a, b in zip(rings, rings[1:]):
        if len(a) == 1 and len(b) == 1:
            continue
        for i in range(seg):
            j = (i + 1) % seg
            if len(a) == 1:
                bm.faces.new((a[0], b[i], b[j]))
            elif len(b) == 1:
                bm.faces.new((a[i], a[j], b[0]))
            else:
                bm.faces.new((a[i], a[j], b[j], b[i]))
    if len(rings[0]) > 1:
        bm.faces.new(list(reversed(rings[0])))
    if len(rings[-1]) > 1:
        bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def bm_cyl(r, h, seg=32, z0=None):
    z0 = -h / 2 if z0 is None else z0
    return bm_lathe([(r, z0), (r, z0 + h)], seg)


def bm_torus(R, r, seg=40, rseg=12):
    bm = bmesh.new()
    rings = []
    for i in range(seg):
        a = 2 * pi * i / seg
        c, s = cos(a), sin(a)
        rings.append([bm.verts.new(((R + r * cos(b)) * c, (R + r * cos(b)) * s, r * sin(b)))
                      for b in (2 * pi * k / rseg for k in range(rseg))])
    for i in range(seg):
        A, B = rings[i], rings[(i + 1) % seg]
        for k in range(rseg):
            m = (k + 1) % rseg
            bm.faces.new((A[k], B[k], B[m], A[m]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def bm_sphere(r, u=32, v=16):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=u, v_segments=v, radius=r)
    return bm


def fillet(points, radii=None, default_r=0.08, joints=None):
    """Polilínea -> muestras (punto, tangente) con codos en arco exacto.
    radii[i] = radio del vértice i (None -> default_r). Los puntos de tangencia
    de cada codo se agregan a `joints` (para acoples)."""
    radii = radii or [None] * len(points)
    P, R = [Vector(points[0])], [radii[0]]
    for p, r in zip(points[1:], radii[1:]):
        p = Vector(p)
        if (p - P[-1]).length > 1e-6:
            P.append(p)
            R.append(r)
    # quita vértices colineales
    i = 1
    while i < len(P) - 1:
        if (P[i] - P[i - 1]).normalized().angle((P[i + 1] - P[i]).normalized()) < 1e-4:
            P.pop(i)
            R.pop(i)
        else:
            i += 1
    out = [(P[0], (P[1] - P[0]).normalized())]
    for i in range(1, len(P) - 1):
        A, C0, B = P[i - 1], P[i], P[i + 1]
        d1, d2 = (C0 - A).normalized(), (B - C0).normalized()
        ang = d1.angle(d2)
        r = R[i] or default_r
        t = r * tan(ang / 2)
        if t > (C0 - A).length + 1e-6 or t > (B - C0).length + 1e-6:
            print(f"  ! codo demasiado cerrado en {tuple(round(c, 3) for c in C0)} (t={t:.3f})")
        T1 = C0 - d1 * t
        axis = d1.cross(d2).normalized()
        ctr = T1 + axis.cross(d1) * r
        n = max(4, math.ceil(ang / (pi / 2) * 14))
        for k in range(n + 1):
            q = Quaternion(axis, ang * k / n)
            out.append((ctr + q @ (T1 - ctr), q @ d1))
        if joints is not None:
            joints.append((T1, -d1))  # (punto, dirección hacia el tramo recto)
            joints.append((C0 + d2 * t, d2))
    out.append((P[-1], (P[-1] - P[-2]).normalized()))
    # limpia muestras duplicadas (tramos rectos de longitud 0 entre codos)
    clean = [out[0]]
    for p, tg in out[1:]:
        if (p - clean[-1][0]).length > 1e-5:
            clean.append((p, tg))
    return clean


def bm_tube(samples, r, seg=16):
    """Tubo con anillos orientados por transporte paralelo (sin giros ni UVs)."""
    bm = bmesh.new()
    t0 = samples[0][1]
    u = t0.orthogonal().normalized()
    prev = t0
    rings = []
    angs = [2 * pi * k / seg for k in range(seg)]
    for p, t in samples:
        u = prev.rotation_difference(t) @ u
        u = (u - t * u.dot(t)).normalized()
        v = t.cross(u)
        rings.append([bm.verts.new(p + r * (cos(a) * u + sin(a) * v)) for a in angs])
        prev = t
    for A, B in zip(rings, rings[1:]):
        for k in range(seg):
            m = (k + 1) % seg
            bm.faces.new((A[k], A[m], B[m], B[k]))
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def part(name, bm, material, coll, matrix=None, bevel=0.001, seg=2, smooth=35):
    """bmesh -> objeto con material, sombreado por ángulo y Bevel (ninguna arista viva)."""
    if matrix is not None:
        bmesh.ops.transform(bm, matrix=matrix, verts=bm.verts)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat(material))
    me.shade_smooth()
    if smooth:
        me.set_sharp_from_angle(angle=radians(smooth))
    ob = bpy.data.objects.new(name, me)
    coll.objects.link(ob)
    if bevel:
        bv = ob.modifiers.new("Bevel", "BEVEL")
        bv.width = bevel
        bv.segments = seg
        bv.limit_method = "ANGLE"
        bv.angle_limit = radians(30)
        bv.harden_normals = True
        bv.use_clamp_overlap = True
    return ob


def join(name, parts, coll):
    """Aplica modificadores de cada pieza y las une en un objeto (menos draw calls en web)."""
    dg = bpy.context.evaluated_depsgraph_get()
    for p in parts:
        if p.modifiers:
            me = bpy.data.meshes.new_from_object(p.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
            old = p.data
            p.modifiers.clear()
            p.data = me
            bpy.data.meshes.remove(old)
    base = parts[0]
    with bpy.context.temp_override(active_object=base, selected_editable_objects=parts, object=base):
        bpy.ops.object.join()
    base.name = name
    base.data.name = name
    for c in base.users_collection:
        c.objects.unlink(base)
    coll.objects.link(base)
    return base


class Asm:
    """Ensamble: acumula piezas y las une al final con un nombre."""

    def __init__(self, name, coll):
        self.name, self.coll, self.parts = name, coll, []

    def add(self, bm, material, matrix=None, bevel=0.001, seg=2, smooth=35):
        self.parts.append(part(f"{self.name}.{len(self.parts):03d}", bm, material, self.coll, matrix, bevel, seg, smooth))

    def box(self, size, loc, material, bevel=0.002, rot=None, seg=2):
        m = Matrix.Translation(loc) @ (rot.to_4x4() if rot is not None else Matrix())
        self.add(bm_box(*size), material, m, bevel, seg)

    def cyl(self, r, h, loc, axis, material, bevel=0.001, seg=32):
        self.add(bm_cyl(r, h, seg), material, Matrix.Translation(loc) @ frame_from(axis), bevel)

    def lathe(self, profile, loc, axis, material, bevel=0.001, seg=32, smooth=35):
        self.add(bm_lathe(profile, seg), material, Matrix.Translation(loc) @ frame_from(axis), bevel, smooth=smooth)

    def tube(self, pts, r, material, radii=None, default_r=None, seg=16, bevel=0.0005):
        s = fillet(pts, radii, default_r or max(3.5 * 2 * r, 0.04))
        self.add(bm_tube(s, r, seg), material, None, bevel)

    def torus(self, R, r, loc, axis, material, seg=40):
        self.add(bm_torus(R, r, seg), material, Matrix.Translation(loc) @ frame_from(axis), 0)

    def done(self):
        return join(self.name, self.parts, self.coll)


# ───── piezas técnicas reutilizables ─────
def gauge(a, center, normal, r, case="steel"):
    """Manómetro: caja, bisel, carátula, 12 marcas, aguja, vástago."""
    n = Vector(normal).normalized()
    c = Vector(center)
    a.lathe([(0, -0.6 * r), (r, -0.6 * r), (r, 0.0), (0, 0.0)], c, n, case, bevel=0.0015)
    a.add(bm_torus(r * 0.96, r * 0.07, 40, 10), "steel_bright", Matrix.Translation(c + n * 0.001) @ frame_from(n), 0)
    a.cyl(r * 0.9, 0.002, c + n * 0.001, n, "dial", bevel=0)
    up = Vector((0, 0, 1)) if abs(n.z) < 0.9 else Vector((0, 1, 0))
    side = up.cross(n).normalized()
    up = n.cross(side).normalized()
    for k in range(12):
        if k in (5, 6, 7):  # hueco inferior del cuadrante
            continue
        ang = 2 * pi * k / 12
        d = cos(ang) * up + sin(ang) * side
        a.box((r * 0.025 if True else 0, r * 0.12, 0.0015), c + n * 0.0025 + d * r * 0.72, "carbon", bevel=0,
              rot=basis(d.cross(n), d, n).to_3x3())
    nd = (cos(radians(40)) * up + sin(radians(40)) * side).normalized()
    a.box((r * 0.04, r * 0.7, 0.0015), c + n * 0.0035 + nd * r * 0.3, "carbon", bevel=0,
          rot=basis(nd.cross(n), nd, n).to_3x3())
    a.cyl(r * 0.08, 0.004, c + n * 0.004, n, "carbon", bevel=0)


def handwheel_valve(a, p, axis, stem_dir, r_pipe):
    """Válvula de corte de bronce con bonete y volante de 3 rayos."""
    axis, sd = Vector(axis).normalized(), Vector(stem_dir).normalized()
    p = Vector(p)
    R = r_pipe
    # cuerpo: hexágonos en los extremos + bulbo central
    a.lathe([(R * 1.45, -0.055), (R * 1.45, -0.035), (R * 1.25, -0.03), (R * 1.9, -0.012),
             (R * 1.9, 0.012), (R * 1.25, 0.03), (R * 1.45, 0.035), (R * 1.45, 0.055)],
            p, axis, "brass", bevel=0.001, seg=6, smooth=0)
    a.add(bm_sphere(R * 2.05, 24, 12), "brass", Matrix.Translation(p), 0)
    # bonete + tuerca + vástago
    a.lathe([(R * 1.3, 0.0), (R * 1.3, R * 2.6), (R * 1.6, R * 2.6), (R * 1.6, R * 3.6), (R * 0.9, R * 3.6),
             (R * 0.9, R * 4.4)], p, sd, "brass", bevel=0.0008, seg=6, smooth=0)
    a.cyl(R * 0.28, R * 2.0, p + sd * R * 5.2, sd, "steel", bevel=0, seg=12)
    # volante
    wc = p + sd * R * 6.0
    Rw = max(0.032, R * 3.4)
    a.add(bm_torus(Rw, 0.0042, 40, 10), "carbon", Matrix.Translation(wc) @ frame_from(sd), 0)
    a.cyl(R * 0.55, 0.012, wc, sd, "carbon", bevel=0.0008, seg=16)
    q = frame_from(sd).to_3x3()
    for k in range(3):
        d = q @ Vector((cos(2 * pi * k / 3), sin(2 * pi * k / 3), 0))
        a.cyl(0.0032, Rw, wc + d * Rw / 2, d, "carbon", bevel=0, seg=8)


def ball_valve(a, p, axis, lever_dir, r_pipe):
    axis, lv = Vector(axis).normalized(), Vector(lever_dir).normalized()
    p = Vector(p)
    R = r_pipe
    a.lathe([(R * 1.4, -0.03), (R * 1.4, -0.016), (R * 1.75, -0.012), (R * 1.75, 0.012), (R * 1.4, 0.016),
             (R * 1.4, 0.03)], p, axis, "brass", bevel=0.0008, seg=6, smooth=0)
    out = axis.cross(lv).normalized()
    a.cyl(R * 0.45, R * 2.2, p + out * R * 2.0, out, "steel", bevel=0, seg=12)
    a.box((0.006, 0.05, 0.004), p + out * R * 3.1 + lv * 0.022, "accent_handle", bevel=0.0012,
          rot=basis(out.cross(lv), lv, out).to_3x3())

# ═════════════════════════════ A · arquitectura y cámara ═════════════════════════════
def quad(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def stage_architecture():
    col = collection("Architecture")
    X, Y, H, T = ROOM_X, ROOM_Y, ROOM_H, WALL_T
    S = SLAB_STRIP

    # losa de piso (sección) + acabados: epóxico en el cuarto técnico, vinílico en la sala
    part("arch_floor_slab", bm_prism(quad(-T, 0, X, Y + T), -FLOOR_T, -0.006), "arch_cut", col, bevel=0.003)
    part("arch_floor_tech", bm_prism(quad(0, 0, PLANT_X + 0.06, Y), -0.008, 0.0), "arch_floor_tech", col, bevel=0.0015)
    part("arch_floor", bm_prism(quad(PLANT_X + 0.06, 0, X, Y), -0.008, 0.0), "arch_floor", col, bevel=0.0015)

    # muros perimetrales en L y losa cortada (franja en L)
    part("arch_walls", bm_prism([(-T, 0), (0, 0), (0, Y), (X, Y), (X, Y + T), (-T, Y + T)], 0.0, H), "arch_wall", col,
         bevel=0.003, seg=3)
    part("arch_slab", bm_prism([(-T, 0), (S, 0), (S, Y - S), (X, Y - S), (X, Y + T), (-T, Y + T)], H, H + SLAB_T),
         "arch_wall", col, bevel=0.003, seg=3)

    # tabique del cuarto técnico, cortado a PART_CUT para ver el interior (corte escalonado: conserva la
    # altura completa junto al muro del fondo, donde lo atraviesan las tuberías) + vano de puerta
    d0, d1, dh = DOOR
    a = Asm("arch_partition", col)
    a.add(bm_prism(quad(PLANT_X, 0, WARD_X0, d0), 0, PART_CUT), "arch_wall", None, 0.003, 3)
    a.add(bm_prism(quad(PLANT_X, d1, WARD_X0, PART_FULL_Y), 0, PART_CUT), "arch_wall", None, 0.003, 3)
    a.add(bm_prism(quad(PLANT_X, PART_FULL_Y, WARD_X0, Y), 0, H), "arch_wall", None, 0.003, 3)
    a.done()

    # tapas de corte (poché)
    cap = 0.004
    c = Asm("arch_cut_caps", col)
    c.box((T, cap, H + SLAB_T), (-T / 2, -cap / 2, (H + SLAB_T) / 2), "arch_cut_light", bevel=0.0015)
    c.box((S, cap, SLAB_T), (S / 2, -cap / 2, H + SLAB_T / 2), "arch_cut_light", bevel=0.0015)
    c.box((cap, T, H), (X + cap / 2, Y + T / 2, H / 2), "arch_cut_light", bevel=0.0015)
    c.box((cap, S + T, SLAB_T), (X + cap / 2, Y - S + (S + T) / 2, H + SLAB_T / 2), "arch_cut_light", bevel=0.0015)
    c.box((PART_T, cap, PART_CUT), (PLANT_X + PART_T / 2, -cap / 2, PART_CUT / 2), "arch_cut_light", bevel=0.0015)
    for y0_, y1_ in ((0, d0), (d1, PART_FULL_Y)):  # cara superior del corte bajo
        c.box((PART_T, y1_ - y0_, cap), (PLANT_X + PART_T / 2, (y0_ + y1_) / 2, PART_CUT + cap / 2), "arch_cut_light",
              bevel=0.0015)
    c.box((PART_T, cap, H - PART_CUT), (PLANT_X + PART_T / 2, PART_FULL_Y - cap / 2, (H + PART_CUT) / 2),
          "arch_cut_light", bevel=0.0015)  # escalón vertical del corte
    c.box((PART_T, Y - S - PART_FULL_Y, cap), (PLANT_X + PART_T / 2, (PART_FULL_Y + Y - S) / 2, H + cap / 2),
          "arch_cut_light", bevel=0.0015)
    c.done()

    # zócalo sanitario 10 cm: muros perimetrales + ambas caras del tabique (sin el vano)
    bh, bt = 0.10, 0.014
    z = Asm("arch_baseboard", col)
    z.add(bm_prism([(0, 0), (bt, 0), (bt, Y - bt), (X, Y - bt), (X, Y), (0, Y)], 0.0, bh), "arch_baseboard", None,
          0.002, 3)
    for x0, x1 in ((PLANT_X - bt, PLANT_X), (WARD_X0, WARD_X0 + bt)):
        z.add(bm_prism(quad(x0, 0, x1, d0), 0.0, bh), "arch_baseboard", None, 0.002, 3)
        z.add(bm_prism(quad(x0, d1, x1, Y - bt), 0.0, bh), "arch_baseboard", None, 0.002, 3)
    z.done()

    # vano de puerta del cuarto técnico: marco metálico cortado a la misma altura del tabique
    dr = Asm("arch_door", col)
    for yy in (d0 + 0.025, d1 - 0.025):
        dr.box((PART_T + 0.03, 0.05, PART_CUT), (PLANT_X + PART_T / 2, yy, PART_CUT / 2), "carbon", bevel=0.004)
    dr.box((PART_T + 0.03, d1 - d0 - 0.1, 0.012), (PLANT_X + PART_T / 2, (d0 + d1) / 2, 0.006), "steel",
           bevel=0.003)  # umbral
    # rejilla de ventilación del cuarto técnico (muro exterior)
    dr.box((0.03, 0.62, 0.32), (0.015, 2.95, 2.0), "carbon", bevel=0.004)
    for k in range(7):
        dr.box((0.012, 0.58, 0.018), (0.032, 2.95, 1.88 + k * 0.04), "steel", bevel=0.002,
               rot=Matrix.Rotation(radians(-30), 3, "Y"))
    dr.done()

    # cámara: misma vista que la web (16:10, FOV vertical 26°)
    rig = collection("Rig")
    cam_data = bpy.data.cameras.new("Camera")
    cam_data.lens = VIEW["lens"]
    cam_data.sensor_width = 36
    cam_data.clip_start = 0.1
    cam_data.clip_end = 200
    cam = bpy.data.objects.new("Camera", cam_data)
    rig.objects.link(cam)
    target = Vector(VIEW["target"])
    az, el, dist = radians(VIEW["az"]), radians(VIEW["el"]), VIEW["dist"]
    cam.location = target + dist * Vector((sin(az) * cos(el), -cos(az) * cos(el), sin(el)))
    look_at(cam, target)
    bpy.context.scene.camera = cam


# ═════════════════════════════ B · tuberías ═════════════════════════════
def rack_lane_points(ref, o0):
    """Desplaza la polilínea de referencia del rack para un carril (codos concéntricos)."""
    pts, radii = [ref[0][0] + o0], [None]
    o = Vector(o0)
    for i in range(1, len(ref) - 1):
        P, Rref = ref[i]
        d_in = (P - ref[i - 1][0]).normalized()
        d_out = (ref[i + 1][0] - P).normalized()
        a = o.dot(d_out)
        pts.append(P + o - a * d_in)
        radii.append(Rref - a)
        o = d_in.rotation_difference(d_out) @ o
    pts.append(ref[-1][0] + o)
    radii.append(None)
    return pts, radii, o


def outlet_x(bed, k):
    return bed + PIPES[k][3]


def lane_z(k):
    return RACK_Z - k * LANE  # en el muro del fondo los carriles van apilados (0 arriba)


def pipe_clip(a, p, axis, nrm, r):
    """Abrazadera individual a muro."""
    a.torus(r + 0.003, 0.0025, p, axis, "galv", seg=28)
    a.box((0.014, 0.014, 0.014), Vector(p) - Vector(nrm) * (r + 0.009), "galv", bevel=0.001)
    a.cyl(0.006, STANDOFF - r - 0.012, Vector(p) - Vector(nrm) * (STANDOFF + r + 0.012) / 2, nrm, "galv", bevel=0,
          seg=12)


def stage_pipes():
    col = collection("Pipes")
    s = LANE
    x_w = STANDOFF
    y_w = ROOM_Y - STANDOFF
    y0 = RISER_Y

    # rack de referencia (carril 0): montante en el muro izq. → horizontal → esquina → muro del fondo
    ref = [
        (Vector((x_w, y0, 0.50)), None),
        (Vector((x_w, y0, RACK_Z)), 0.32),
        (Vector((x_w, y_w, RACK_Z)), 0.30),
        (Vector((X_END, y_w, RACK_Z)), None),
    ]
    lines = []
    for k, (name, od, od_b, _) in enumerate(PIPES):
        r, rb = od / 2, od_b / 2
        pts, radii, _ = rack_lane_points(ref, Vector((0, k * s, 0)))
        if k == 0:  # vacío: nace en la boquilla del tanque del skid de vacío
            pts = [SKID_ORIGIN + Vector((-0.02, 0, 0)), Vector((x_w, SKID_ORIGIN.y, SKID_ORIGIN.z))] + pts
            radii = [None, 0.09, 0.09] + radii[1:]
        elif k == 1:  # oxígeno: red central por pasamuro de piso
            pts = [pts[0] + Vector((0, 0, -0.56))] + pts
            radii = [None] + radii
        else:  # aire / compresor: salen de la estación reguladora y corren por el muro hasta el montante
            zk = AIR_Z[k]
            pts = [Vector((x_w, REG_Y, zk)), Vector((x_w, y0 + k * s, zk))] + pts[1:]
            radii = [None, 0.09] + radii[1:]
        joints = []
        a = Asm(name, col)
        a.add(bm_tube(fillet(pts, radii, 0.08, joints), r, 18), "copper", None, 0.0005)
        for p, d in joints:
            a.lathe([(r * 1.2, -0.004), (r * 1.2, 0.026)], p + d * 0.002, d, "copper", bevel=0.0006, seg=18)
        # tapón al final del rack
        a.lathe([(r * 1.22, 0.0), (r * 1.22, 0.02), (r * 0.9, 0.028), (0, 0.03)], pts[-1] - Vector((0.01, 0, 0)),
                (1, 0, 0), "copper", bevel=0.0006, seg=18)
        # derivaciones en T hacia cada cabecero: salen hacia la sala, bajan por delante del resto,
        # vuelven al plano del muro y entran por arriba al cabecero
        zk = lane_z(k)
        for bed in BEDS:
            xo = outlet_x(bed, k)
            bp = [Vector((xo, y_w, zk)), Vector((xo, y_w - BRANCH_J, zk)), Vector((xo, y_w - BRANCH_J, BRANCH_ZS)),
                  Vector((xo, y_w, BRANCH_ZS)), Vector((xo, y_w, HEADWALL["z1"] - 0.02))]
            bj = []
            a.add(bm_tube(fillet(bp, [None, BRANCH_R, BRANCH_R, BRANCH_R, None], BRANCH_R, bj), rb, 14), "copper",
                  None, 0.0005)
            for p, d in bj:
                a.lathe([(rb * 1.22, -0.003), (rb * 1.22, 0.02)], p + d * 0.002, d, "copper", bevel=0.0005, seg=14)
            # cuerpo de la T sobre la troncal + boca de la derivación
            a.lathe([(r * 1.28, -0.022), (r * 1.28, 0.022)], (xo, y_w, zk), (1, 0, 0), "copper", bevel=0.0006, seg=18)
            a.lathe([(rb * 1.3, 0.0), (rb * 1.3, 0.024)], (xo, y_w - r * 0.9, zk), (0, -1, 0), "copper", bevel=0.0006,
                    seg=14)
        lines.append(a.done())

    # ── soportes ──
    tees = [outlet_x(b, k) for b in BEDS for k in range(4)]
    blocked = [(PLANT_X - 0.12, WARD_X0 + 0.12), (ZONE_BOX[0] - 0.08, ZONE_BOX[1] + 0.08)]
    sup = Asm("fit_supports", col)
    ref_s = fillet([p for p, _ in ref], [rr for _, rr in ref], 0.08)
    spots = []
    for (p, t), (q, t2) in zip(ref_s, ref_s[1:]):
        if (q - p).length < 0.5 or t.angle(t2) > 1e-3:
            continue
        d = (q - p).normalized()
        if abs(d.z) > 0.9:  # montante: posiciones fijas (debajo y encima de las llegadas de aire)
            spots += [(Vector((x_w, y0, z)), d) for z in (0.92, 2.02)]
            continue
        L = (q - p).length
        n = max(1, round(L / 1.0))
        for i in range(n):
            c = p + d * (L * (i + 0.5) / n)
            if abs(d.x) > 0.9:  # muro del fondo: evita tabique, caja de zona y Tes
                shift = 0
                while any(abs(c.x + shift - t_) < 0.07 for t_ in tees) and shift < 0.3:
                    shift += 0.02
                c = c + Vector((shift, 0, 0))
                if any(lo < c.x < hi for lo, hi in blocked):
                    continue
            spots.append((c, d))
    comp_v = [lines[3].matrix_world @ v.co for v in lines[3].data.vertices][::5]
    for c, d in spots:
        nrm = Vector((1, 0, 0)) if c.x < 0.3 else Vector((0, -1, 0))
        lane = nrm.cross(d).normalized()
        if min((v - (c - lane * 3 * s)).length for v in comp_v) < min((v - (c + lane * 3 * s)).length for v in comp_v):
            lane = -lane
        wall = c - nrm * STANDOFF
        span = 3 * s + 0.13
        mid = c + lane * 1.5 * s
        m = basis(lane, d, lane.cross(d))
        sup.box((span, 0.041, 0.041), (mid - c) + wall + nrm * 0.0205, "galv", bevel=0.0015, rot=m.to_3x3())
        for e in (-1, 1):
            sup.cyl(0.007, 0.01, wall + (mid - c) + lane * e * (span / 2 - 0.02) + nrm * 0.046, nrm, "steel",
                    bevel=0.0008, seg=6)
        for k, (_, od, _, _) in enumerate(PIPES):
            pc = c + lane * k * s
            sup.torus(od / 2 + 0.003, 0.0025, pc, d, "galv", seg=28)
            sup.box((0.012, 0.014, 0.014), pc - nrm * (od / 2 + 0.009), "galv", bevel=0.001, rot=m.to_3x3())
    # abrazaderas individuales en los tramos que llegan al montante
    pipe_clip(sup, (x_w, 1.74, SKID_ORIGIN.z), (0, 1, 0), (1, 0, 0), PIPES[0][1] / 2)
    for k in (2, 3):
        pipe_clip(sup, (x_w, 2.62, AIR_Z[k]), (0, 1, 0), (1, 0, 0), PIPES[k][1] / 2)
    # pasamuro de piso del oxígeno + collarines del tabique (ambas caras)
    r1 = PIPES[1][1] / 2
    sup.lathe([(r1 + 0.028, 0.0), (r1 + 0.028, 0.004), (r1 + 0.004, 0.009), (r1 + 0.004, 0.012)], (x_w, y0 + s, 0.0),
              (0, 0, 1), "steel", bevel=0.0008, seg=32)
    for k, (_, od, _, _) in enumerate(PIPES):
        for xx, ax in ((PLANT_X, (-1, 0, 0)), (WARD_X0, (1, 0, 0))):
            sup.lathe([(od / 2 + 0.022, 0.0), (od / 2 + 0.022, 0.004), (od / 2 + 0.004, 0.012)], (xx, y_w, lane_z(k)),
                      ax, "steel", bevel=0.0006, seg=28)
    sup.done()

    # ── válvulas de corte con volante ──
    v = Asm("fit_valves", col)
    handwheel_valve(v, (x_w, y0 + s, 1.15), (0, 0, 1), (1, 0, 0), PIPES[1][1] / 2)  # oxígeno (montante)
    handwheel_valve(v, (x_w, 1.20, SKID_ORIGIN.z), (0, 1, 0), (1, 0, 0), PIPES[0][1] / 2)  # vacío
    handwheel_valve(v, (x_w, 3.05, AIR_Z[2]), (0, 1, 0), (1, 0, 0), PIPES[2][1] / 2)  # aire
    handwheel_valve(v, (x_w, 3.35, AIR_Z[3]), (0, 1, 0), (1, 0, 0), PIPES[3][1] / 2)  # compresor
    bp = SKID_ORIGIN + Vector((-0.03, 0, 0))  # brida del vacío en la boquilla del tanque
    for dx in (0.0, 0.012):
        v.cyl(0.048, 0.01, bp + Vector((-dx, 0, 0)), (1, 0, 0), "steel", bevel=0.001, seg=32)
    for k in range(6):
        ang = 2 * pi * k / 6
        v.cyl(0.0055, 0.03, bp + Vector((-0.006, 0.037 * cos(ang), 0.037 * sin(ang))), (1, 0, 0), "steel",
              bevel=0.0006, seg=6)
    v.done()

    # ── manómetro de vacío en la línea del skid ──
    g = Asm("fit_gauge", col)
    gp = Vector((x_w, 1.46, SKID_ORIGIN.z))
    g.lathe([(0.016, 0.0), (0.016, 0.05)], gp, (0, 0, 1), "brass", bevel=0.0008, seg=6, smooth=0)
    gauge(g, gp + Vector((0.02, 0, 0.10)), (1, 0, 0), 0.05)
    g.cyl(0.006, 0.03, gp + Vector((0.0, 0, 0.065)), (0, 0, 1), "brass", bevel=0)
    g.done()

    # ── estación reguladora de aire (muro del cuarto técnico): colector, 2 reguladores, 2 manómetros ──
    st = Asm("fit_air_station", col)
    st.box((0.012, 0.44, 0.42), (0.006, REG_Y + 0.16, 1.475), "metal", bevel=0.003, seg=3)
    hy = REG_Y + 0.18  # colector vertical
    st.lathe([(0, 1.33), (0.01, 1.33), (0.01, 1.62), (0, 1.62)], (x_w, hy, 0), (0, 0, 1), "copper", bevel=0.0006,
             seg=18)
    for k in (2, 3):
        zk = AIR_Z[k]
        st.tube([(x_w, hy, zk), (x_w, REG_Y + 0.03, zk)], PIPES[k][1] / 2, "copper")
        st.lathe([(0.018, -0.035), (0.018, -0.02), (0.026, -0.012), (0.026, 0.012), (0.018, 0.02), (0.018, 0.035)],
                 (x_w, REG_Y, zk), (0, 1, 0), "brass", bevel=0.0008, seg=6, smooth=0)
        st.add(bm_sphere(0.027, 24, 12), "brass", Matrix.Translation((x_w, REG_Y, zk)), 0)
        st.lathe([(0.022, 0.0), (0.022, 0.035), (0.016, 0.05), (0.008, 0.05), (0.008, 0.075)], (x_w + 0.02, REG_Y, zk),
                 (1, 0, 0), "carbon", bevel=0.001, seg=24)
        st.cyl(0.005, 0.03, (x_w, REG_Y - 0.045, zk + 0.02), (0, 0, 1), "brass", bevel=0)
        gauge(st, (x_w + 0.012, REG_Y - 0.045, zk + 0.055), (1, 0, 0), 0.024)
    st.done()

    # ── caja de válvulas de zona (rack horizontal, a la entrada de la sala) + alarma de área ──
    z = Asm("fit_zone_box", col)
    bx0, bx1 = ZONE_BOX
    bz0, bz1 = lane_z(3) - 0.075, RACK_Z + 0.07
    by_front, depth, t = ROOM_Y - 0.14, 0.14, 0.012
    cx, cz, cy = (bx0 + bx1) / 2, (bz0 + bz1) / 2, by_front + depth / 2
    w, h = bx1 - bx0, bz1 - bz0
    z.box((w, t, h), (cx, ROOM_Y - t / 2, cz), "metal", bevel=0.002)
    z.box((w, depth, t), (cx, cy, bz1 - t / 2), "metal", bevel=0.002)
    z.box((w, depth, t), (cx, cy, bz0 + t / 2), "metal", bevel=0.002)
    for xx in (bx0 + t / 2, bx1 - t / 2):
        z.box((t, depth, h), (xx, cy, cz), "metal", bevel=0.002)
    fw = 0.022
    z.box((w + 0.02, 0.016, fw), (cx, by_front, bz1 - fw / 2 + 0.01), "carbon", bevel=0.003)
    z.box((w + 0.02, 0.016, fw), (cx, by_front, bz0 + fw / 2 - 0.01), "carbon", bevel=0.003)
    for xx in (bx0 - 0.01 + fw / 2, bx1 + 0.01 - fw / 2):
        z.box((fw, 0.016, h + 0.02), (xx, by_front, cz), "carbon", bevel=0.003)
    z.box((w - 0.02, 0.004, h - 0.02), (cx, by_front + 0.002, cz), "glass", bevel=0.001)
    for k, (_, od, _, _) in enumerate(PIPES):
        ball_valve(z, (cx - 0.07, y_w, lane_z(k)), (1, 0, 0), (0, 0, 1), od / 2)
        gauge(z, (cx + 0.09, y_w - 0.026, lane_z(k)), (0, -1, 0), 0.02)
    # panel de alarma de área
    z.box((0.30, 0.04, 0.17), (cx, ROOM_Y - 0.02, 2.04), "metal", bevel=0.006, seg=3)
    z.box((0.22, 0.004, 0.04), (cx, ROOM_Y - 0.041, 2.08), "screen", bevel=0.0015)
    for k in range(4):
        z.cyl(0.008, 0.006, (cx - 0.09 + k * 0.06, ROOM_Y - 0.042, 2.0), (0, -1, 0), "led", bevel=0.0015, seg=20)
    z.done()

    # ── tomas de pared en los 3 cabeceros + flujómetro de oxígeno ──
    tu = Asm("fit_terminal_units", col)
    yf = HEADWALL["y_face"]
    for bed in BEDS:
        for k in range(4):
            xo = outlet_x(bed, k)
            zc = 1.30
            tu.box((0.086, 0.008, 0.118), (xo, yf - 0.004, zc), "metal", bevel=0.0025, seg=3)
            tu.box((0.07, 0.003, 0.016), (xo, yf - 0.009, zc + 0.04), "onix", bevel=0.001)
            tu.lathe([(0.021, 0.0), (0.021, 0.012), (0.017, 0.016), (0.017, 0.03), (0.011, 0.03), (0.011, 0.033)],
                     (xo, yf - 0.008, zc - 0.012), (0, -1, 0), "steel_bright", bevel=0.0008, seg=32)
            tu.add(bm_torus(0.0215, 0.0028, 36, 10), "accent_ring",
                   Matrix.Translation((xo, yf - 0.012, zc - 0.012)) @ frame_from((0, -1, 0)), 0)
        xo = outlet_x(bed, 1)
        fz = 1.30 - 0.012
        tu.cyl(0.01, 0.05, (xo, yf - 0.06, fz), (0, 1, 0), "steel_bright", bevel=0.0008, seg=16)
        tu.box((0.05, 0.04, 0.05), (xo, yf - 0.095, fz), "metal", bevel=0.006, seg=3)
        tu.cyl(0.016, 0.13, (xo, yf - 0.095, fz + 0.09), (0, 0, 1), "glass", bevel=0.001)
        tu.cyl(0.006, 0.11, (xo, yf - 0.095, fz + 0.09), (0, 0, 1), "steel_bright", bevel=0, seg=12)
        tu.cyl(0.018, 0.012, (xo, yf - 0.095, fz + 0.16), (0, 0, 1), "metal", bevel=0.002)
        tu.cyl(0.014, 0.02, (xo, yf - 0.12, fz), (0, -1, 0), "carbon", bevel=0.002, seg=24)
    tu.done()


# ═════════════════════════════ C · equipos ═════════════════════════════
def build_skid(col):
    a = Asm("equip_skid", col)
    cx, cy = 1.0, SKID_ORIGIN.y
    tz = SKID_ORIGIN.z  # eje del tanque
    TR = 0.29
    # bastidor: 2 largueros + 3 travesaños sobre patas niveladoras
    for yy in (cy - 0.30, cy + 0.30):
        a.box((1.22, 0.06, 0.06), (cx, yy, 0.10), "carbon", bevel=0.003)
    for xx in (0.45, 1.0, 1.55):
        a.box((0.06, 0.54, 0.05), (xx, cy, 0.095), "carbon", bevel=0.003)
    for xx in (0.44, 1.56):
        for yy in (cy - 0.30, cy + 0.30):
            a.cyl(0.035, 0.008, (xx, yy, 0.004), (0, 0, 1), "rubber", bevel=0.002)
            a.cyl(0.008, 0.07, (xx, yy, 0.04), (0, 0, 1), "steel", bevel=0, seg=12)
            a.cyl(0.014, 0.01, (xx, yy, 0.03), (0, 0, 1), "steel", bevel=0.001, seg=6)
    # cunas del tanque
    for xx in (0.74, 1.26):
        a.box((0.07, 0.48, 0.16), (xx, cy, 0.20), "carbon", bevel=0.004)
        a.box((0.11, 0.52, 0.012), (xx, cy, 0.126), "carbon", bevel=0.002)
    # tanque receptor horizontal con casquetes elípticos
    prof = [(0, -0.56)]
    for k in range(1, 9):
        th = (pi / 2) * k / 8
        prof.append((TR * sin(th), -0.40 - 0.16 * cos(th)))
    prof += [(TR, 0.40)]
    for k in range(7, -1, -1):
        th = (pi / 2) * k / 8
        prof.append((TR * sin(th), 0.40 + 0.16 * cos(th)))
    a.lathe(prof, (cx, cy, tz), (1, 0, 0), "metal", bevel=0, seg=48)
    # cordones de soldadura circunferenciales
    for xx in (cx - 0.40, cx + 0.40):
        a.torus(TR + 0.001, 0.004, (xx, cy, tz), (1, 0, 0), "metal", seg=48)
    # boquilla de vacío (casquete izquierdo)
    a.cyl(0.03, 0.08, (SKID_ORIGIN.x + 0.05, cy, tz), (1, 0, 0), "steel", bevel=0.001)
    # drenaje
    a.cyl(0.012, 0.06, (cx + 0.2, cy, tz - TR - 0.02), (0, 0, 1), "brass", bevel=0.0008, seg=6)
    # plataforma superior y ménsulas
    pz = tz + TR + 0.05
    a.box((0.72, 0.64, 0.018), (cx - 0.02, cy, pz), "carbon", bevel=0.002)
    for xx in (cx - 0.3, cx + 0.26):
        for yy in (cy - 0.2, cy + 0.2):
            a.box((0.05, 0.05, 0.07), (xx, yy, pz - 0.04), "carbon", bevel=0.002)
    # 2 bombas con motor
    for yy in (cy - 0.165, cy + 0.165):
        mz = pz + 0.009 + 0.095
        a.box((0.24, 0.13, 0.02), (cx - 0.16, yy, pz + 0.02), "carbon", bevel=0.002)  # patas
        mprof = [(0, -0.17), (0.07, -0.17), (0.082, -0.158), (0.082, 0.12), (0.075, 0.13), (0, 0.13)]
        a.lathe(mprof, (cx - 0.16, yy, mz), (1, 0, 0), "carbon", bevel=0, seg=40)
        for k in range(9):  # aletas de refrigeración
            a.torus(0.083, 0.004, (cx - 0.29 + k * 0.03, yy, mz), (1, 0, 0), "carbon", seg=40)
        a.lathe([(0, -0.03), (0.072, -0.03), (0.078, -0.02), (0.078, 0.03), (0, 0.03)],
                (cx - 0.36, yy, mz), (1, 0, 0), "carbon_dark", bevel=0.001, seg=40)  # cubre-ventilador
        a.box((0.07, 0.07, 0.05), (cx - 0.15, yy, mz + 0.1), "carbon", bevel=0.004)  # caja de bornes
        a.cyl(0.05, 0.04, (cx + 0.0, yy, mz), (1, 0, 0), "steel", bevel=0.002)  # acople
        a.lathe([(0, 0.0), (0.098, 0.0), (0.098, 0.13), (0.086, 0.14), (0, 0.14)], (cx + 0.02, yy, mz), (1, 0, 0),
                "steel_bright", bevel=0, seg=40)  # cabezal de bomba
        a.box((0.05, 0.1, 0.06), (cx + 0.09, yy, pz + 0.04), "steel", bevel=0.003)
        a.tube([(cx + 0.16, yy, mz), (cx + 0.36, yy, mz), (cx + 0.36, yy, tz + TR - 0.04)], 0.012, "steel",
               default_r=0.06)
        a.lathe([(0.026, 0), (0.026, 0.016)], (cx + 0.36, yy, tz + TR - 0.03), (0, 0, 1), "steel", seg=6,
                bevel=0.0008, smooth=0)
    # tablero de control sobre postes, mirando a +x
    for yy in (cy - 0.18, cy + 0.18):
        a.box((0.05, 0.05, 1.2), (1.62, yy, 0.72), "carbon", bevel=0.003)
    a.box((0.2, 0.48, 0.56), (1.70, cy, 1.04), "metal", bevel=0.008, seg=3)
    a.box((0.012, 0.44, 0.52), (1.806, cy, 1.04), "metal", bevel=0.004, seg=3)  # puerta
    a.box((0.004, 0.2, 0.11), (1.813, cy, 1.17), "screen", bevel=0.0015)  # pantalla HMI
    for k, yy in enumerate((cy - 0.07, cy, cy + 0.07)):
        a.cyl(0.011, 0.01, (1.815, yy, 1.03), (1, 0, 0), "led" if k == 0 else "carbon", bevel=0.002, seg=24)
    a.box((0.02, 0.03, 0.12), (1.82, cy + 0.17, 0.98), "carbon", bevel=0.004)  # manija
    gauge(a, (1.0, cy - TR - 0.06, tz + 0.05), (0, -1, 0), 0.045)
    a.cyl(0.006, 0.06, (1.0, cy - TR - 0.02, tz + 0.05), (0, 1, 0), "brass", bevel=0)
    return a.done()



def skid_frame(a, cx, cy, tz, TR):
    """Bastidor, patas niveladoras, cunas y tanque receptor horizontal (común a vacío y aire)."""
    for yy in (cy - 0.30, cy + 0.30):
        a.box((1.22, 0.06, 0.06), (cx, yy, 0.10), "carbon", bevel=0.003)
    for xx in (cx - 0.55, cx, cx + 0.55):
        a.box((0.06, 0.54, 0.05), (xx, cy, 0.095), "carbon", bevel=0.003)
    for xx in (cx - 0.56, cx + 0.56):
        for yy in (cy - 0.30, cy + 0.30):
            a.cyl(0.035, 0.008, (xx, yy, 0.004), (0, 0, 1), "rubber", bevel=0.002)
            a.cyl(0.008, 0.07, (xx, yy, 0.04), (0, 0, 1), "steel", bevel=0, seg=12)
            a.cyl(0.014, 0.01, (xx, yy, 0.03), (0, 0, 1), "steel", bevel=0.001, seg=6)
    for xx in (cx - 0.26, cx + 0.26):
        a.box((0.07, 0.48, 0.16), (xx, cy, 0.20), "carbon", bevel=0.004)
        a.box((0.11, 0.52, 0.012), (xx, cy, 0.126), "carbon", bevel=0.002)
    prof = [(0, -0.56)]
    for k in range(1, 9):
        th = (pi / 2) * k / 8
        prof.append((TR * sin(th), -0.40 - 0.16 * cos(th)))
    prof += [(TR, 0.40)]
    for k in range(7, -1, -1):
        th = (pi / 2) * k / 8
        prof.append((TR * sin(th), 0.40 + 0.16 * cos(th)))
    a.lathe(prof, (cx, cy, tz), (1, 0, 0), "metal", bevel=0, seg=48)
    for xx in (cx - 0.40, cx + 0.40):
        a.torus(TR + 0.001, 0.004, (xx, cy, tz), (1, 0, 0), "metal", seg=48)
    a.cyl(0.012, 0.06, (cx + 0.2, cy, tz - TR - 0.02), (0, 0, 1), "brass", bevel=0.0008, seg=6)  # purga


def control_panel(a, cy, x=1.70):
    """Tablero de control sobre postes, mirando a +x (HMI, pilotos, manija)."""
    for yy in (cy - 0.18, cy + 0.18):
        a.box((0.05, 0.05, 1.2), (x - 0.08, yy, 0.72), "carbon", bevel=0.003)
    a.box((0.2, 0.48, 0.56), (x, cy, 1.04), "metal", bevel=0.008, seg=3)
    a.box((0.012, 0.44, 0.52), (x + 0.106, cy, 1.04), "metal", bevel=0.004, seg=3)
    a.box((0.004, 0.2, 0.11), (x + 0.113, cy, 1.17), "screen", bevel=0.0015)
    for k, yy in enumerate((cy - 0.07, cy, cy + 0.07)):
        a.cyl(0.011, 0.01, (x + 0.115, yy, 1.03), (1, 0, 0), "led" if k == 0 else "carbon", bevel=0.002, seg=24)
    a.box((0.02, 0.03, 0.12), (x + 0.12, cy + 0.17, 0.98), "carbon", bevel=0.004)


def build_compressor(col):
    """Planta de aire medicinal: 2 compresores de pistón (cilindros en V con aletas) sobre tanque."""
    a = Asm("equip_compressor", col)
    cx, cy, tz, TR = 1.0, AIR_SKID_Y, 0.50, 0.29
    skid_frame(a, cx, cy, tz, TR)
    pz = tz + TR + 0.05
    a.box((0.72, 0.64, 0.018), (cx - 0.02, cy, pz), "carbon", bevel=0.002)
    for xx in (cx - 0.3, cx + 0.26):
        for yy in (cy - 0.2, cy + 0.2):
            a.box((0.05, 0.05, 0.07), (xx, yy, pz - 0.04), "carbon", bevel=0.002)
    for yy in (cy - 0.165, cy + 0.165):
        mz = pz + 0.009 + 0.085
        a.box((0.22, 0.12, 0.02), (cx - 0.2, yy, pz + 0.02), "carbon", bevel=0.002)
        a.lathe([(0, -0.13), (0.065, -0.13), (0.074, -0.12), (0.074, 0.11), (0.068, 0.12), (0, 0.12)],
                (cx - 0.2, yy, mz), (1, 0, 0), "carbon", bevel=0, seg=40)  # motor
        for k in range(7):
            a.torus(0.075, 0.0035, (cx - 0.3 + k * 0.03, yy, mz), (1, 0, 0), "carbon", seg=40)
        a.lathe([(0, -0.025), (0.066, -0.025), (0.07, -0.015), (0.07, 0.025), (0, 0.025)],
                (cx - 0.355, yy, mz), (1, 0, 0), "carbon_dark", bevel=0.001, seg=40)
        a.box((0.06, 0.06, 0.045), (cx - 0.2, yy, mz + 0.09), "carbon", bevel=0.004)
        a.cyl(0.045, 0.05, (cx - 0.05, yy, mz), (1, 0, 0), "steel", bevel=0.002)  # guarda de acople
        # bloque compresor: cárter + 2 cilindros en V con aletas y culatas
        bx = cx + 0.1
        a.box((0.15, 0.13, 0.11), (bx, yy, mz - 0.01), "steel", bevel=0.01, seg=3)
        for sgn in (-1, 1):
            ax = Vector((0, sgn * sin(radians(32)), cos(radians(32))))
            base = Vector((bx, yy, mz + 0.03)) + ax * 0.03
            a.lathe([(0.04, 0.0), (0.04, 0.11)], base, ax, "steel_bright", bevel=0.001, seg=28)
            for f in range(6):
                a.torus(0.05, 0.004, base + ax * (0.015 + f * 0.017), ax, "steel_bright", seg=28)
            q = Vector((0, 0, 1)).rotation_difference(ax).to_matrix()
            a.box((0.09, 0.09, 0.03), base + ax * 0.125, "carbon", bevel=0.006, rot=q)
        # descarga al tanque
        a.tube([(bx + 0.075, yy, mz + 0.02), (cx + 0.36, yy, mz + 0.02), (cx + 0.36, yy, tz + TR - 0.04)], 0.011,
               "copper", default_r=0.05)
    control_panel(a, cy)
    gauge(a, (1.0, cy - TR - 0.06, tz + 0.05), (0, -1, 0), 0.045)
    a.cyl(0.006, 0.06, (1.0, cy - TR - 0.02, tz + 0.05), (0, 1, 0), "brass", bevel=0)
    a.lathe([(0.014, 0), (0.014, 0.05), (0.022, 0.06), (0.022, 0.09), (0.008, 0.1)], (cx + 0.45, cy - 0.12, tz + TR - 0.02),
            (0, 0, 1), "brass", bevel=0.0008, seg=16)  # válvula de seguridad
    # salida del tanque hacia el secador (tubería de equipo)
    a.tube([(cx + 0.45, cy + 0.1, tz + TR - 0.02), (cx + 0.45, cy + 0.1, 1.36), (cx + 0.45, 4.62, 1.36),
            (0.80, 4.62, 1.36)], 0.012, "steel", default_r=0.08)
    for py in (3.85,):  # soporte de piso del tramo largo (poste + placa base + abrazadera)
        a.box((0.16, 0.16, 0.012), (cx + 0.45, py, 0.006), "galv", bevel=0.002)
        a.box((0.041, 0.041, 1.33), (cx + 0.45, py, 0.012 + 0.665), "galv", bevel=0.0015)
        a.torus(0.015, 0.0025, (cx + 0.45, py, 1.36), (0, 1, 0), "galv", seg=24)
    return a.done()


def build_dryer(col):
    """Secador desecante de doble torre + filtros (aire medicinal seco y filtrado)."""
    a = Asm("equip_dryer", col)
    y, xs = 4.62, (0.30, 0.55)
    a.box((0.52, 0.30, 0.06), (0.425, y, 0.03), "carbon", bevel=0.004)
    for x in xs:
        a.lathe([(0, 0.06), (0.08, 0.06), (0.09, 0.09), (0.09, 1.18), (0.08, 1.22), (0, 1.24)], (x, y, 0), (0, 0, 1),
                "metal", bevel=0, seg=40)
        a.torus(0.091, 0.004, (x, y, 0.95), (0, 0, 1), "metal", seg=40)
    a.box((0.40, 0.14, 0.12), (0.425, y, 1.30), "steel", bevel=0.01, seg=3)  # bloque de válvulas superior
    a.box((0.40, 0.14, 0.08), (0.425, y, 0.12), "steel", bevel=0.01, seg=3)  # bloque inferior
    a.box((0.16, 0.05, 0.20), (0.425, y - 0.1, 0.70), "metal", bevel=0.006, seg=3)  # controlador
    a.box((0.10, 0.004, 0.05), (0.425, y - 0.126, 0.75), "screen", bevel=0.0015)
    a.cyl(0.008, 0.006, (0.39, y - 0.127, 0.66), (0, -1, 0), "led", bevel=0.0015, seg=20)
    # filtro de entrada (coalescente) al costado, con vaso
    fx = 0.78
    a.lathe([(0, 0.95), (0.038, 0.95), (0.045, 0.98), (0.045, 1.24), (0.05, 1.26), (0.05, 1.41), (0, 1.41)],
            (fx, y, 0), (0, 0, 1), "steel_bright", bevel=0.001, seg=28)
    a.cyl(0.008, 0.05, (fx, y, 0.92), (0, 0, 1), "brass", bevel=0, seg=12)
    a.tube([(fx, y, 1.29), (0.65, y, 1.29)], 0.012, "steel")
    # salida de aire seco hacia la estación reguladora
    a.tube([(0.425, y - 0.07, 1.37), (0.425, REG_Y + 0.18, 1.37), (STANDOFF + 0.005, REG_Y + 0.18, 1.37)], 0.0075,
           "copper", default_r=0.06)
    a.cyl(0.012, 0.03, (0.425, y - 0.075, 1.37), (0, 1, 0), "brass", bevel=0.0008, seg=6)
    return a.done()


def bed_parts(a, cx):
    y_head, L, W = ROOM_Y - 0.17, 2.0, 0.92
    y_foot = y_head - L
    cy = (y_head + y_foot) / 2
    a.box((0.62, 1.66, 0.11), (cx, cy, 0.245), "carbon", bevel=0.01, seg=3)
    for dx in (-0.3, 0.3):
        for dy in (-0.78, 0.78):
            a.box((0.05, 0.05, 0.1), (cx + dx, cy + dy, 0.155), "carbon", bevel=0.006)
            a.cyl(0.058, 0.035, (cx + dx, cy + dy + 0.03, 0.062), (1, 0, 0), "rubber", bevel=0.006, seg=32)
            a.cyl(0.03, 0.04, (cx + dx, cy + dy + 0.03, 0.062), (1, 0, 0), "steel", bevel=0.002, seg=24)
    for dy in (-0.45, 0.45):
        a.box((0.14, 0.14, 0.2), (cx, cy + dy, 0.39), "steel", bevel=0.01, seg=3)
    a.box((W, L - 0.04, 0.05), (cx, cy, 0.505), "metal", bevel=0.008, seg=3)
    hinge = y_head - 0.72
    a.box((W - 0.04, hinge - y_foot - 0.02, 0.15), (cx, (hinge + y_foot) / 2, 0.605), "fabric", bevel=0.035, seg=5)
    rot = Matrix.Rotation(radians(28), 3, "X")
    piv = Vector((cx, hinge, 0.53))
    a.box((W - 0.04, 0.70, 0.15), piv + rot @ Vector((0, 0.36, 0.075)), "fabric", bevel=0.035, seg=5, rot=rot)
    a.box((0.56, 0.30, 0.10), piv + rot @ Vector((0, 0.50, 0.20)), "fabric_light", bevel=0.045, seg=5, rot=rot)
    a.box((W + 0.06, 0.04, 0.58), (cx, y_head + 0.04, 0.69), "metal", bevel=0.02, seg=4)
    a.box((W + 0.06, 0.04, 0.42), (cx, y_foot - 0.02, 0.62), "metal", bevel=0.02, seg=4)
    a.box((W - 0.2, 0.006, 0.028), (cx, y_foot - 0.043, 0.76), "accent_strip", bevel=0.002)
    for side in (-1, 1):
        xr = cx + side * (W / 2 + 0.015)
        for y0, y1 in ((y_foot + 0.25, hinge - 0.08), (hinge + 0.05, y_head - 0.12)):
            z0, z1 = 0.62, 0.93
            a.tube([(xr, y0, z0), (xr, y0, z1), (xr, y1, z1), (xr, y1, z0)], 0.013, "steel_bright", default_r=0.07,
                   seg=16)
            a.tube([(xr, y0 + 0.04, 0.78), (xr, y1 - 0.04, 0.78)], 0.008, "steel_bright", seg=12)
            for t in (0.33, 0.66):
                yy = y0 + (y1 - y0) * t
                a.cyl(0.007, z1 - 0.62, (xr, yy, (z1 + 0.62) / 2), (0, 0, 1), "steel_bright", bevel=0, seg=12)
            a.box((0.03, 0.05, 0.06), (xr, (y0 + y1) / 2, 0.55), "carbon", bevel=0.005)


def headwall_parts(a, cx):
    hw = HEADWALL
    w = 2 * hw["half"]
    d = ROOM_Y - hw["y_face"]
    a.box((w, d, hw["z1"] - hw["z0"]), (cx, ROOM_Y - d / 2, (hw["z0"] + hw["z1"]) / 2), "metal", bevel=0.01, seg=4)
    a.box((w - 0.04, 0.006, 0.014), (cx, hw["y_face"] - 0.002, hw["z1"] - 0.03), "light_strip", bevel=0.002)
    a.box((w - 0.02, 0.02, 0.03), (cx, hw["y_face"] - 0.01, hw["z0"] + 0.045), "steel_bright", bevel=0.004)
    for dx in (0.72, 0.78):
        a.box((0.05, 0.006, 0.07), (cx + dx, hw["y_face"] - 0.003, 1.29), "carbon", bevel=0.002)
    a.cyl(0.016, 0.01, (cx - 0.76, hw["y_face"] - 0.005, 1.3), (0, -1, 0), "led", bevel=0.002, seg=24)


def monitor_parts(a, x):
    base = Vector((x, ROOM_Y, 1.80))
    a.box((0.12, 0.02, 0.22), base + Vector((0, -0.01, 0)), "carbon", bevel=0.004, seg=3)
    a.box((0.07, 0.10, 0.07), base + Vector((0, -0.06, 0)), "carbon", bevel=0.008, seg=3)
    p0 = base + Vector((0, -0.1, 0))
    p1 = Vector((x, 4.62, 1.80))
    p2 = Vector((x - 0.16, 4.40, 1.80))
    a.tube([p0, p1], 0.02, "metal")
    a.tube([p1, p2], 0.02, "metal")
    for p in (p1, p2):
        a.cyl(0.032, 0.06, p, (0, 0, 1), "carbon", bevel=0.004, seg=32)
    rot = Matrix.Rotation(radians(28), 3, "Z")
    sc = p2 + Vector((0, 0, 0.02)) + rot @ Vector((0, -0.07, 0))
    a.box((0.07, 0.05, 0.07), p2 + rot @ Vector((0, -0.035, 0.0)), "carbon", bevel=0.006, rot=rot)
    a.box((0.46, 0.045, 0.32), sc, "carbon", bevel=0.01, seg=3, rot=rot)
    a.box((0.41, 0.004, 0.25), sc + rot @ Vector((0, -0.024, 0.01)), "screen", bevel=0.002, rot=rot)
    a.cyl(0.005, 0.004, sc + rot @ Vector((0.19, -0.024, -0.135)), rot @ Vector((0, -1, 0)), "led", bevel=0, seg=16)


def lamp_parts(a, x):
    top = ROOM_H
    y = ROOM_Y - 0.25
    a.lathe([(0, 0), (0.11, 0), (0.11, 0.025), (0.09, 0.04), (0, 0.04)], (x, y, top - 0.04), (0, 0, 1), "metal",
            bevel=0.002)
    a.cyl(0.028, 0.36, (x, y, top - 0.22), (0, 0, 1), "metal", bevel=0.002)
    a.add(bm_sphere(0.045, 32, 16), "carbon", Matrix.Translation((x, y, top - 0.42)), 0)
    a.tube([(x, y, top - 0.42), (x, y - 0.62, top - 0.42)], 0.022, "metal")
    a.add(bm_sphere(0.038, 32, 16), "carbon", Matrix.Translation((x, y - 0.62, top - 0.42)), 0)
    a.cyl(0.016, 0.12, (x, y - 0.62, top - 0.49), (0, 0, 1), "metal", bevel=0.001)
    hz = top - 0.60
    a.lathe([(0, 0.0), (0.22, 0.0), (0.235, 0.012), (0.2, 0.06), (0.12, 0.095), (0.05, 0.11), (0, 0.112)],
            (x, y - 0.62, hz), (0, 0, 1), "metal", bevel=0.002, seg=64)
    a.cyl(0.19, 0.004, (x, y - 0.62, hz - 0.001), (0, 0, 1), "lamp_emit", bevel=0, seg=64)
    a.torus(0.205, 0.006, (x, y - 0.62, hz), (0, 0, 1), "carbon", seg=64)
    a.cyl(0.03, 0.06, (x, y - 0.62, hz - 0.03), (0, 0, 1), "carbon", bevel=0.004)


def iv_parts(a, cx, cy, bed_x):
    c = Vector((cx, cy, 0))
    a.cyl(0.035, 0.05, c + Vector((0, 0, 0.1)), (0, 0, 1), "metal", bevel=0.003)
    for k in range(5):
        ang = 2 * pi * k / 5 + 0.3
        d = Vector((cos(ang), sin(ang), 0))
        a.tube([c + Vector((0, 0, 0.1)), c + d * 0.29 + Vector((0, 0, 0.075))], 0.011, "steel_bright", seg=12)
        e = c + d * 0.29
        a.cyl(0.012, 0.04, e + Vector((0, 0, 0.06)), (0, 0, 1), "carbon", bevel=0.002, seg=16)
        a.cyl(0.022, 0.018, e + Vector((0, 0, 0.023)), d.cross(Vector((0, 0, 1))), "rubber", bevel=0.004, seg=24)
    a.cyl(0.0125, 1.85, c + Vector((0, 0, 1.02)), (0, 0, 1), "steel_bright", bevel=0.001, seg=16)
    a.cyl(0.016, 0.05, c + Vector((0, 0, 1.2)), (0, 0, 1), "carbon", bevel=0.003)
    top = c + Vector((0, 0, 1.94))
    for k in range(4):
        ang = 2 * pi * k / 4 + 0.785
        d = Vector((cos(ang), sin(ang), 0))
        a.tube([top, top + d * 0.12, top + d * 0.14 + Vector((0, 0, 0.04))], 0.005, "steel_bright", default_r=0.02,
               seg=10)
    bag_c = top + Vector((-0.10, -0.03, -0.17))
    a.cyl(0.004, 0.05, top + Vector((-0.10, -0.03, -0.02)), (0, 0, 1), "steel", bevel=0, seg=8)
    a.box((0.13, 0.035, 0.22), bag_c, "bag", bevel=0.016, seg=4)
    a.cyl(0.009, 0.05, bag_c + Vector((0, 0, -0.14)), (0, 0, 1), "bag", bevel=0.002, seg=16)
    a.tube([bag_c + Vector((0, 0, -0.165)), bag_c + Vector((0, 0, -0.75)), Vector((bed_x - 0.58, cy + 0.28, 0.98)),
            Vector((bed_x - 0.34, cy + 0.40, 0.78))], 0.0022, "bag", default_r=0.2, seg=8, bevel=0)


def stage_equipment():
    col = collection("Equipment")
    build_skid(col)  # vacío (idéntico al escenario base)
    build_compressor(col)
    build_dryer(col)
    groups = {n: Asm(n, col) for n in ("equip_beds", "equip_headwalls", "equip_monitors", "equip_lamps",
                                       "equip_iv_stands")}
    for bx in BEDS:
        bed_parts(groups["equip_beds"], bx)
        headwall_parts(groups["equip_headwalls"], bx)
        monitor_parts(groups["equip_monitors"], bx + 1.02 if bx != BEDS[-1] else ROOM_X - 0.1)
        lamp_parts(groups["equip_lamps"], bx - 0.08)
        iv_parts(groups["equip_iv_stands"], bx - 0.75, 3.72, bx)
    for g in groups.values():
        g.done()

# ═════════════════════════════ D · materiales, luz y render ═════════════════════════════
def srgb(h):
    h = h.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple((v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for v in c) + (1.0,)


PBR = {
    # arquitectura: azul-gris oscuro mate
    "arch_wall": dict(base="#212836", rough=0.82),
    "arch_floor": dict(base="#171c27", rough=0.6, coat=0.15),
    "arch_cut": dict(base="#2c3341", rough=0.88),
    "arch_cut_light": dict(base="#4a5366", rough=0.85),
    "arch_baseboard": dict(base="#2b3240", rough=0.55),
    # red de gases
    "copper": dict(base="#b8704f", metal=1.0, rough=0.35),
    "brass": dict(base="#b39253", metal=1.0, rough=0.38),
    "galv": dict(base="#8f949c", metal=1.0, rough=0.48),
    "steel": dict(base="#a5a9b0", metal=1.0, rough=0.34),
    "steel_bright": dict(base="#c9ccd2", metal=1.0, rough=0.22),
    # equipos: Carbon / Metal / Cinza / Ônix
    "carbon": dict(base="#343434", rough=0.45, coat=0.25),
    "carbon_dark": dict(base="#202124", rough=0.55),
    "metal": dict(base="#E6E6ED", rough=0.38, coat=0.2),
    "onix": dict(base="#A8A5A0", rough=0.5),
    "fabric": dict(base="#DCDCDE", rough=0.92, sheen=0.4),
    "fabric_light": dict(base="#eeeef2", rough=0.92, sheen=0.4),
    "rubber": dict(base="#151517", rough=0.75),
    "dial": dict(base="#f2f2f4", rough=0.4),
    "accent_handle": dict(base="#005CFF", rough=0.4),
    "accent_ring": dict(base="#A8A5A0", metal=0.6, rough=0.35),
    "accent_strip": dict(base="#005CFF", rough=0.35, emit="#005CFF", emit_s=1.5),
    # emisivos / vidrio
    "screen": dict(base="#05070d", rough=0.15, emit="#123a8c", emit_s=1.2),
    "led": dict(base="#005CFF", rough=0.3, emit="#005CFF", emit_s=6.0),
    "light_strip": dict(base="#ffffff", rough=0.3, emit="#dfe8ff", emit_s=4.0),
    "lamp_emit": dict(base="#ffffff", rough=0.3, emit="#f4f6ff", emit_s=6.0),
    "glass": dict(base="#dfe6f2", rough=0.04, transmission=1.0, ior=1.5, alpha=0.25),
    "bag": dict(base="#e8eef8", rough=0.12, transmission=0.85, ior=1.4, alpha=0.6),
}


def stage_materials():
    for name, p in PBR.items():
        m = mat(name)
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = srgb(p["base"])
        b.inputs["Metallic"].default_value = p.get("metal", 0.0)
        b.inputs["Roughness"].default_value = p["rough"]
        b.inputs["Coat Weight"].default_value = p.get("coat", 0.0)
        b.inputs["Coat Roughness"].default_value = 0.25
        b.inputs["Sheen Weight"].default_value = p.get("sheen", 0.0)
        if "emit" in p:
            b.inputs["Emission Color"].default_value = srgb(p["emit"])
            b.inputs["Emission Strength"].default_value = p["emit_s"]
        if "transmission" in p:
            b.inputs["Transmission Weight"].default_value = p["transmission"]
            b.inputs["IOR"].default_value = p["ior"]
            b.inputs["Alpha"].default_value = p.get("alpha", 1.0)
        m.diffuse_color = srgb(p["base"])  # vista sólida / fallback glTF
        m.metallic = p.get("metal", 0.0)
        m.roughness = p["rough"]


def area(name, loc, target, energy, size, color=(1, 1, 1), shape="RECTANGLE", size_y=None):
    d = bpy.data.lights.new(name, "AREA")
    d.energy = energy
    d.color = color[:3]
    d.shape = shape
    d.size = size
    d.size_y = size_y or size
    o = bpy.data.objects.new(name, d)
    collection("Rig").objects.link(o)
    o.location = loc
    look_at(o, target)
    return o


def world(color_hex, strength=1.0):
    w = bpy.data.worlds.new("World")
    w.use_nodes = True
    bg = w.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = srgb(color_hex)
    bg.inputs["Strength"].default_value = strength
    bpy.context.scene.world = w
    return w


PBR.update({
    "arch_floor_tech": dict(base="#1f2530", rough=0.42, coat=0.35),  # epóxico del cuarto técnico
})


def stage_lighting():
    world("#0a0f1e", 1.0)
    c = Vector((4.4, 2.6, 1.0))
    dx = Vector((2.3, 0, 0))  # misma luz que el escenario base, centrada en la sala ampliada
    area("key", Vector((0.6, -2.6, 6.2)) + dx, c, 4200, 7.0, srgb("#fff6ec"))
    area("fill", Vector((9.0, -5.5, 2.2)) + dx, c, 650, 6.0, srgb("#dfe6ff"))
    area("rim", Vector((6.6, 6.4, 4.2)) + dx * 1.6, Vector((5.6, 3.4, 1.4)), 1300, 3.0, srgb("#005CFF"))
    area("rim_low", Vector((7.5, 1.8, 0.8)) + dx * 1.6, Vector((5.6, 3.8, 0.7)), 220, 2.0, srgb("#2f6bff"))
    for x in (1.3, 4.6, 7.4):  # luz interior: una por ambiente
        area(f"ceiling_{x}", (x, 2.6, ROOM_H - 0.05), Vector((x, 2.6, 0)), 110, 2.2, srgb("#eef2ff"))


def setup_render(res, samples, preview_light=False):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dev in ("HIP", "CUDA", "OPTIX", "ONEAPI"):
            try:
                prefs.compute_device_type = dev
            except TypeError:
                continue
            prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == dev]
            if gpus:
                for d in prefs.devices:
                    d.use = d.type == dev
                sc.cycles.device = "GPU"
                print(f"  GPU {dev}: {[g.name for g in gpus]}")
                break
    except Exception as e:  # noqa
        print("  GPU no disponible:", e)
    sc.cycles.samples = samples
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.adaptive_threshold = 0.02
    sc.cycles.use_denoising = True
    sc.cycles.denoiser = "OPENIMAGEDENOISE"
    sc.cycles.max_bounces = 8
    sc.cycles.transparent_max_bounces = 8
    sc.cycles.caustics_reflective = False
    sc.cycles.caustics_refractive = False
    sc.cycles.blur_glossy = 0.6
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.resolution_percentage = 100
    # D: fondo transparente y composición exacta sobre #0a0f1e al guardar (AgX oscurece el mundo)
    sc.render.film_transparent = not preview_light
    sc.view_settings.view_transform = "AgX"
    try:
        sc.view_settings.look = "AgX - Medium High Contrast"
    except TypeError:
        pass
    sc.view_settings.exposure = 0.0
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_depth = "8"
    if preview_light:  # A–C: luz neutra de trabajo para juzgar forma
        world("#30343c", 1.0)
        s = bpy.data.lights.new("sun", "SUN")
        s.energy = 3.5
        s.angle = radians(8)
        o = bpy.data.objects.new("sun", s)
        collection("Rig").objects.link(o)
        o.rotation_euler = (radians(50), 0, radians(-35))


def stage_look():
    stage_materials()
    stage_lighting()


# ═════════════════════════════ E · exportación ═════════════════════════════
def stage_export(path):
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # la luz no se exporta (se recrea en Three.js); tampoco cámara ni el rig
    for o in bpy.data.objects:
        o.select_set(o.type == "MESH")
    bpy.ops.export_scene.gltf(
        filepath=path,
        export_format="GLB",
        use_selection=True,
        export_apply=True,
        export_yup=True,
        export_texcoords=False,
        export_normals=True,
        export_materials="EXPORT",
        export_cameras=False,
        export_lights=False,
        export_draco_mesh_compression_enable=True,
        export_draco_mesh_compression_level=7,
        export_draco_position_quantization=14,
        export_draco_normal_quantization=10,
        export_draco_generic_quantization=12,
    )
    size = os.path.getsize(path) / 1024 / 1024
    tris = 0
    dg = bpy.context.evaluated_depsgraph_get()
    for o in bpy.data.objects:
        if o.type == "MESH":
            me = o.evaluated_get(dg).to_mesh()
            me.calc_loop_triangles()
            tris += len(me.loop_triangles)
            o.evaluated_get(dg).to_mesh_clear()
    print(f"  GLB {path}: {size:.2f} MB · {tris:,} triángulos")
    return size


def decimate_architecture(ratio):
    for o in COLL["Architecture"].objects:
        m = o.modifiers.new("Decimate", "DECIMATE")
        m.ratio = ratio


def composite_bg(path, hex_bg):
    """Alpha-over del render (sRGB, alfa recto) sobre el color exacto de la sección."""
    import numpy as np

    img = bpy.data.images.load(os.path.abspath(path))
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(-1, 4)
    bg = np.array([int(hex_bg[i:i + 2], 16) / 255 for i in (1, 3, 5)], dtype=np.float32)
    a = px[:, 3:4]
    px[:, :3] = px[:, :3] * a + bg * (1 - a)
    px[:, 3] = 1.0
    img.pixels.foreach_set(px.ravel())
    sc = bpy.context.scene
    sc.render.image_settings.color_mode = "RGB"
    vt = sc.view_settings.view_transform
    sc.view_settings.view_transform = "Standard"  # los píxeles ya están en sRGB de pantalla
    sc.view_settings.look = "None"
    img.save_render(os.path.abspath(path), scene=sc)
    sc.view_settings.view_transform = vt
    bpy.data.images.remove(img)


def make_poster(src, dst, width=1920):
    img = bpy.data.images.load(os.path.abspath(src))
    w, h = img.size
    img.scale(width, round(h * width / w))
    sc = bpy.context.scene
    sc.render.image_settings.file_format = "WEBP"
    sc.render.image_settings.quality = 82
    sc.render.image_settings.color_mode = "RGB"
    sc.view_settings.view_transform = "Standard"
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    img.save_render(os.path.abspath(dst), scene=sc)
    print(f"  póster {dst}: {os.path.getsize(dst) / 1024:.0f} KB")



# ═════════════════════════════ main ═════════════════════════════
def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if POSTER:
        make_poster(*POSTER)
        return
    stages = [("A", stage_architecture), ("B", stage_pipes), ("C", stage_equipment), ("D", stage_look)]
    for key, fn in stages:
        if key > STAGE:
            break
        print(f"── etapa {key}: {fn.__name__}")
        fn()
    if RENDER:
        setup_render(RES, SAMPLES, preview_light=STAGE < "D")
        sc = bpy.context.scene
        if CAM:
            v = [float(c) for c in CAM.split(",")]
            sc.camera.location = v[:3]
            look_at(sc.camera, v[3:6])
            sc.camera.data.lens = v[6]
        sc.render.filepath = os.path.abspath(RENDER)
        if sc.render.film_transparent:
            sc.render.image_settings.color_mode = "RGBA"
        bpy.ops.render.render(write_still=True)
        if sc.render.film_transparent:
            composite_bg(RENDER, "#0a0f1e")
        print(f"  render -> {RENDER}")
    if SAVE:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(SAVE))
    if EXPORT:
        size = stage_export(EXPORT)
        if size > 3.0:  # presupuesto: decima la arquitectura primero
            print("  > 3 MB: decimando arquitectura")
            decimate_architecture(0.5)
            stage_export(EXPORT)


main()
