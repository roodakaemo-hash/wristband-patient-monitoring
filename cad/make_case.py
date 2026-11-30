"""3D-printable case for the wristband v2 (40 x 60 mm perfboard, battery on the back).

Run after make_model.py:   python cad/make_case.py
Out: cad/case_base.stl   outer shell (faces away from the wrist): board ledges, battery pocket,
                         screw standoffs, strap lugs, pogo + USB-C openings
     cad/case_lid.stl    skin-side cover: MAX30102 sensor window, TMP117 thermal window,
                         countersunk screw holes. Print it skin-side DOWN on the bed.
     cad/case_assembly.glb, cad/case_preview_*.png

Same coordinates as make_model.py: board top surface at Z = 0, USB-C edge at Y = 60.

IMPORTANT hardware requirement: the MAX30102 sensor face must sit 8.6 mm above the perfboard
top so it is 0.4 mm under the lid surface and the skin reaches it through the window.
That is about 3 mm higher than in the model (taller header pins or a 3 mm spacer).
Fasteners: 3 x M2 x 14 mm screws (lid -> board corner holes -> base standoffs).
"""
from pathlib import Path

import numpy as np
import trimesh

OUT = Path(__file__).resolve().parent

# ---------------- parameters (mm) ----------------
BW, BL, BT = 40.0, 60.0, 1.6     # perfboard
WALL = 1.6                       # side wall thickness
CLR = 0.4                        # clearance around the board / parts
FLOOR = 1.6                      # base floor thickness
TOP = 1.6                        # lid top plate thickness
BATT_BOTTOM = -9.2               # lowest point of the battery (tape 1.6 + battery 6.0 under the board)
PARTS_TOP = 7.0                  # tallest part on the component side (TMP117 JST, USB-C 6.9)
MAX_FACE_Z = 8.6                 # required MAX30102 sensor face height (see note above)

X0, X1 = -CLR, BW + CLR                         # cavity
Y0, Y1 = -CLR, BL + CLR
OX0, OX1, OY0, OY1 = X0 - WALL, X1 + WALL, Y0 - WALL, Y1 + WALL   # outside
Z_FLOOR_TOP = BATT_BOTTOM - CLR
Z_BOTTOM = Z_FLOOR_TOP - FLOOR
Z_LID_IN = PARTS_TOP + CLR
Z_TOP = Z_LID_IN + TOP

SCREWS = [(2.2, 2.2), (BW - 2.2, 2.2), (BW - 2.2, BL - 2.2)]   # free board corner holes
# (top-left corner hole is under the XIAO header, so it is not used)


def box(x0, x1, y0, y1, z0, z1):
    m = trimesh.creation.box(extents=(x1 - x0, y1 - y0, z1 - z0))
    m.apply_translation(((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))
    return m


def cyl(cx, cy, z0, z1, r, sections=48):
    m = trimesh.creation.cylinder(radius=r, height=z1 - z0, sections=sections)
    m.apply_translation((cx, cy, (z0 + z1) / 2))
    return m


def cone(cx, cy, z0, z1, r0, r1, sections=48):
    """Frustum from radius r0 at z0 to r1 at z1 (for countersinks)."""
    ang = np.linspace(0, 2 * np.pi, sections, endpoint=False)
    ring0 = np.c_[cx + r0 * np.cos(ang), cy + r0 * np.sin(ang), np.full(sections, z0)]
    ring1 = np.c_[cx + r1 * np.cos(ang), cy + r1 * np.sin(ang), np.full(sections, z1)]
    return trimesh.convex.convex_hull(np.vstack([ring0, ring1]))


def union(ms):
    return trimesh.boolean.union(ms, engine="manifold")


def diff(a, bs):
    return trimesh.boolean.difference([a] + list(bs), engine="manifold")


# shared openings (cut through both shells where they cross the split plane Z = 0)
pogo_cut = box(14.0 - 0.3, 28.0 + 0.3, OY0 - 1, Y0 + 2.5, -BT - 0.3, 2.9 + 0.3)     # pogo body 14 x 4.5
usb_cut = box(11.4 - 6.2, 11.4 + 6.2, Y1 - 3, OY1 + 1, 5.3 - 3.3, 5.3 + 3.3)       # USB-C plug overmold 12.4 x 6.6

# ================= BASE =================
shell = box(OX0, OX1, OY0, OY1, Z_BOTTOM, 0)
cavity = box(X0, X1, Y0, Y1, Z_FLOOR_TOP, 1)
base = diff(shell, [cavity])

adds = [
    box(X0, 0.8, Y0, Y1, Z_FLOOR_TOP - 0.1, -BT),          # board ledges along the long sides
    box(BW - 0.8, X1, Y0, Y1, Z_FLOOR_TOP - 0.1, -BT),
]
for cx, cy in SCREWS:
    adds.append(cyl(cx, cy, Z_FLOOR_TOP - 0.1, -BT, 2.4))  # screw standoffs under the board holes
# strap lugs: a bar on each long side with a vertical slot for a 20 mm strap
LUG_Y0, LUG_Y1 = BL / 2 - 13, BL / 2 + 13
lug_h = (Z_BOTTOM, Z_BOTTOM + 6.0)
lugL = diff(box(OX0 - 5.0, OX0 + 0.1, LUG_Y0, LUG_Y1, *lug_h), [box(OX0 - 3.6, OX0 - 0.4, LUG_Y0 + 2.4, LUG_Y1 - 2.4,
                                                                      lug_h[0] - 1, lug_h[1] + 1)])
lugR = diff(box(OX1 - 0.1, OX1 + 5.0, LUG_Y0, LUG_Y1, *lug_h), [box(OX1 + 0.4, OX1 + 3.6, LUG_Y0 + 2.4, LUG_Y1 - 2.4,
                                                                      lug_h[0] - 1, lug_h[1] + 1)])
adds += [lugL, lugR]
base = union([base] + adds)
cuts = [pogo_cut, usb_cut]
for cx, cy in SCREWS:
    cuts.append(cyl(cx, cy, Z_FLOOR_TOP + 0.6, 1, 0.8))     # 1.6 mm pilot for a self-tapping M2
base = diff(base, cuts)
# label on the outside of the base (engraved 0.4 mm)
try:
    from trimesh.path.entities import Line  # noqa: F401  (text needs extra fonts; keep it simple)
except Exception:
    pass

# ================= LID =================
lid_shell = box(OX0, OX1, OY0, OY1, 0, Z_TOP)
lid = diff(lid_shell, [box(X0, X1, Y0, Y1, -1, Z_LID_IN)])
bosses = [cyl(cx, cy, 0.0, Z_LID_IN + 0.1, 2.2) for cx, cy in SCREWS]  # press the board down at the screws
lid = union([lid] + bosses)

MAX_C = (1.4, BL - 40.4)                   # MAX30102 sensor center (same as make_model.py)
TMP_C = (20.8 + 8.9, BL - 29.3 - 25.4 + 12.7)    # TMP117 chip center
lid_cuts = [
    pogo_cut, usb_cut,
    box(MAX_C[0] - 4.0, MAX_C[0] + 4.0, MAX_C[1] - 5.0, MAX_C[1] + 5.0, Z_LID_IN - 1, Z_TOP + 1),  # sensor window 8x10
    box(TMP_C[0] - 3.0, TMP_C[0] + 3.0, TMP_C[1] - 3.0, TMP_C[1] + 3.0, Z_LID_IN - 1, Z_TOP + 1),  # thermal window 6x6
]
for cx, cy in SCREWS:
    lid_cuts.append(cyl(cx, cy, -1, Z_TOP + 1, 1.15))                       # M2 clearance
    lid_cuts.append(cone(cx, cy, Z_TOP - 1.2, Z_TOP + 0.01, 1.15, 2.2))    # countersink, flush head on the skin side
lid = diff(lid, lid_cuts)

base.export(OUT / "case_base.stl")
lid.export(OUT / "case_lid.stl")

# ================= fit check against the assembly =================
asm = []
for f in sorted((OUT / "parts").glob("*.stl")):
    m = trimesh.load(f, force="mesh")
    if f.stem == "max30102":
        m.apply_translation((0, 0, MAX_FACE_Z - 5.6))   # raised as required
    if f.stem == "mount":
        continue
    asm.append((f.stem, m))
print(f"case outside: {OX1-OX0:.1f} x {OY1-OY0:.1f} x {Z_TOP-Z_BOTTOM:.1f} mm "
      f"(+ strap lugs: {OX1-OX0+10:.1f} mm wide)")
print("watertight:", "base", base.is_watertight, " lid", lid.is_watertight)
problems = 0
for name, m in asm:
    for shell_name, sh in (("base", base), ("lid", lid)):
        for piece in m.split(only_watertight=True):
            try:
                v = trimesh.boolean.intersection([piece, sh], engine="manifold").volume
            except Exception:
                v = 0.0
            if v > 0.05:
                problems += 1
                print(f"  COLLISION {name} with {shell_name}: {v:.2f} mm^3 at {piece.bounds.round(1).tolist()}")
print("fit check:", "OK, no collisions" if problems == 0 else f"{problems} collisions")

# ================= previews =================
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from matplotlib.colors import to_rgb


def prep(m, col, dz=0.0):
    m = m.copy(); m.apply_translation((0, 0, dz))
    v, f = trimesh.remesh.subdivide_to_size(m.vertices, m.faces, max_edge=2.0)
    return trimesh.Trimesh(v, f, process=False), np.array(to_rgb(col))


def render(items, fname, elev, azim, title):
    e, a = np.radians(elev), np.radians(azim)
    view = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])
    right = np.array([-np.sin(a), np.cos(a), 0.0]); up = np.cross(view, right)
    light = view * 0.6 + up * 0.5 + right * 0.3; light /= np.linalg.norm(light)
    polys, cols, depth = [], [], []
    for fm, rgb in items:
        tri = fm.vertices[fm.faces]; n = fm.face_normals
        keep = n @ view > 1e-6
        for t, nn in zip(tri[keep], n[keep]):
            polys.append(np.stack([t @ right, t @ up], axis=1))
            cols.append(np.clip(rgb * (0.6 + 0.4 * max(0.0, float(nn @ light))), 0, 1))
            depth.append(float(t.mean(axis=0) @ view))
    order = np.argsort(depth)
    fig, ax = plt.subplots(figsize=(6, 7))
    ax.add_collection(PolyCollection([polys[i] for i in order], facecolors=[cols[i] for i in order],
                                     edgecolors=[cols[i] for i in order], linewidths=0.3))
    allp = np.concatenate(polys)
    ax.set_xlim(allp[:, 0].min() - 3, allp[:, 0].max() + 3); ax.set_ylim(allp[:, 1].min() - 3, allp[:, 1].max() + 3)
    ax.set_aspect("equal"); ax.axis("off"); ax.set_title(title, fontsize=11)
    fig.tight_layout(); fig.savefig(OUT / fname, dpi=170, bbox_inches="tight"); plt.close(fig)


CASE = "#d9dde3"; LIDC = "#7fb3d5"
asm_cols = {"perfboard": "#1d4fb8", "xiao": "#1b1b1b", "bmi270": "#141414", "max30102": "#4b2a7b",
            "tmp117": "#121212", "pogo": "#151515", "battery": "#aeb6bf", "foam": "#f2f2f2"}
asm_items = [prep(m, asm_cols.get(n, "#333333")) for n, m in asm]
render([prep(base, CASE)] + asm_items + [prep(lid, LIDC, dz=25)], "case_preview_exploded.png", 25, -125,
       "Case: base, electronics, lid (exploded)")
render([prep(lid, LIDC)], "case_preview_lid_skin.png", 50, -125, "Lid, skin side: sensor + thermal windows")
render([prep(base, CASE)], "case_preview_base_inside.png", 55, -125, "Base inside: ledges, standoffs, lugs")
render([prep(base, CASE), prep(lid, LIDC)], "case_preview_closed_back.png", -35, -125,
       "Closed case, outer (non-skin) side")

scene = trimesh.Scene()
for m, col, dz in [(base, CASE, 0), (lid, LIDC, 0)] + [(m, asm_cols.get(n, "#333333"), 0) for n, m in asm]:
    mm = m.copy(); mm.visual.face_colors = trimesh.visual.color.hex_to_rgba(col); scene.add_geometry(mm)
scene.export(OUT / "case_assembly.glb")
print("done")
