"""Wristband 3D assembly model, v2 (actual build, battery on the back with foam tape).

Run:  python cad/make_model.py
Out:  cad/wristband_assembly_v2.stl  (one mesh, for printing/CAD reference)
      cad/wristband_assembly_v2.glb  (colored, opens in Windows 3D Viewer / Blender)
      cad/parts/*.stl                (each part separately)
      cad/preview_*.png              (rendered views)

Coordinates in mm. Origin = bottom-left corner of the perfboard TOP surface.
X = board width (40), Y = board length (60, USB-C edge at Y = 60), Z up (components side).
Part positions were measured from docs/build_photo.jpeg using the XIAO (21 x 17.8 mm) and the
2.54 mm hole pitch as scale, and are placed relative to the USB-C edge. The board is 40 x 60 mm
(silkscreen "40*60MM", confirmed from board photos 2026-11-26; 40 x 90 was an earlier mistake).
"""
from pathlib import Path

import numpy as np
import trimesh

OUT = Path(__file__).resolve().parent
(OUT / "parts").mkdir(exist_ok=True)

# ---------------- dimensions (mm) ----------------
BOARD = (40.0, 60.0, 1.6)        # perfboard 40 x 60 mm (silkscreen, 2026-11-26)
HEADER_H = 2.5                   # black plastic spacer of the pin headers under the modules
TAPE_T = 1.6                     # double-sided foam tape (use >= 1.5 mm to clear solder joints)
BATT = (20.0, 30.0, 6.0)         # LiPo 602030: 6 x 20 x 30 mm

COLORS = {
    "perfboard": "#1d4fb8", "header": "#111111", "xiao_pcb": "#151515", "xiao_module": "#e9e9e9",
    "usb_c": "#b8b8b8", "bmi270": "#141414", "chip": "#2b2b2b", "max30102": "#4b2a7b",
    "max_sensor": "#050505", "tmp117": "#121212", "jst": "#f4f4f0", "pogo": "#151515",
    "pogo_pin": "#d4a017", "tape": "#f2f2f2", "battery": "#aeb6bf", "batt_label": "#1f6feb",
    "hole": "#c9a227",
}

parts = []   # (name, mesh, color)


def box(name, x0, y0, z0, sx, sy, sz, color):
    m = trimesh.creation.box(extents=(sx, sy, sz))
    m.apply_translation((x0 + sx / 2, y0 + sy / 2, z0 + sz / 2))
    parts.append((name, m, color))
    return m


def cyl(name, cx, cy, z0, r, h, color, axis="z"):
    m = trimesh.creation.cylinder(radius=r, height=h, sections=32)
    if axis == "y":
        m.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, (1, 0, 0)))
        m.apply_translation((cx, cy, z0))
    else:
        m.apply_translation((cx, cy, z0 + h / 2))
    parts.append((name, m, color))
    return m


def py(y_from_top):
    """Convert a distance measured from the USB (top) edge in the photo to model Y."""
    return BOARD[1] - y_from_top


# ---------------- perfboard ----------------
box("perfboard", 0, 0, -BOARD[2], BOARD[0], BOARD[1], BOARD[2], COLORS["perfboard"])
for cx, cy in [(2.2, 2.2), (BOARD[0] - 2.2, 2.2), (2.2, BOARD[1] - 2.2), (BOARD[0] - 2.2, BOARD[1] - 2.2)]:
    cyl("mount_ring", cx, cy, 0, 1.6, 0.05, COLORS["hole"])   # corner holes (copper ring marker)

# ---------------- XIAO nRF52840 (top left, USB-C at the top edge) ----------------
xx, xw, xl = 2.5, 17.8, 21.0
xy = py(1.5) - xl                                   # 1.5 mm from the top edge
box("xiao_header_L", xx, xy, 0, 2.5, xl, HEADER_H, COLORS["header"])
box("xiao_header_R", xx + xw - 2.5, xy, 0, 2.5, xl, HEADER_H, COLORS["header"])
z = HEADER_H
box("xiao_pcb", xx, xy, z, xw, xl, 1.2, COLORS["xiao_pcb"])
box("xiao_module", xx + 1.0, xy + 2.5, z + 1.2, 15.8, 11.5, 1.6, COLORS["xiao_module"])
box("xiao_usb_c", xx + (xw - 9.0) / 2, xy + xl - 6.0, z + 1.2, 9.0, 7.4, 3.2, COLORS["usb_c"])

# ---------------- BMI270 (top right, flat) ----------------
bx, bw, bl = 25.5, 12.0, 22.0
by = py(4.5) - bl
box("bmi270_header", bx, by, 0, 2.5, bl, HEADER_H, COLORS["header"])
box("bmi270_pcb", bx, by, HEADER_H, bw, bl, 1.6, COLORS["bmi270"])
box("bmi270_chip", bx + bw / 2 - 1.5, by + bl - 8.0, HEADER_H + 1.6, 3.0, 2.5, 0.8, COLORS["chip"])
box("bmi270_reg", bx + bw / 2 - 1.5, by + bl - 15.0, HEADER_H + 1.6, 3.0, 3.0, 1.1, COLORS["chip"])

# ---------------- MAX30102 (middle left, sensor window up) ----------------
mx, mw, ml = 0.0, 14.5, 15.0          # board photo 2026-11-26: module at the left edge
my = py(33.0) - ml
box("max30102_header", mx + mw - 2.5, my, 0, 2.5, ml, HEADER_H, COLORS["header"])
box("max30102_pcb", mx, my, HEADER_H, mw, ml, 1.6, COLORS["max30102"])
box("max30102_sensor", 1.4 - 1.65, py(43.2), HEADER_H + 1.6, 3.3, 5.6, 1.5, COLORS["max_sensor"])   # center x 1.4, 40.4 below top

# ---------------- TMP117 (middle right) ----------------
tx, tw, tl = 20.8, 17.8, 25.4
ty = py(29.3) - tl                 # top edge 29.3 mm below the USB edge (board photo 2026-11-26)
box("tmp117_header", tx, ty + 6, 0, 2.5, 12.7, HEADER_H, COLORS["header"])
box("tmp117_pcb", tx, ty, HEADER_H, tw, tl, 1.6, COLORS["tmp117"])
box("tmp117_chip", tx + tw / 2 - 1.0, ty + tl / 2 - 1.0, HEADER_H + 1.6, 2.0, 2.0, 0.8, COLORS["chip"])
box("tmp117_jst_top", tx + 7.5, ty + tl - 5.2, HEADER_H + 1.6, 6.0, 4.3, 2.9, COLORS["jst"])
box("tmp117_jst_bottom", tx + 6.5, ty + 0.6, HEADER_H + 1.6, 4.3, 6.0, 2.9, COLORS["jst"])

# ---------------- magnetic pogo connector (bottom edge, centered) ----------------
pw, pd, ph = 14.0, 5.0, 4.5
px = 21.0 - pw / 2
box("pogo_body", px, -3.0, -BOARD[2], pw, pd, ph, COLORS["pogo"])
for dx in (-2.5, 2.5):
    cyl("pogo_pin", 21.0 + dx, -3.0, -BOARD[2] + ph / 2, 0.9, 0.6, COLORS["pogo_pin"], axis="y")

# ---------------- back side: foam tape + LiPo battery ----------------
bcx, bcy = 26.6, 19.5                            # battery position measured from the back photo (lower right)
z_tape = -BOARD[2] - TAPE_T
box("foam_tape", bcx - (BATT[0] - 2) / 2, bcy - (BATT[1] - 4) / 2, z_tape, BATT[0] - 2, BATT[1] - 4, TAPE_T,
    COLORS["tape"])
z_batt = z_tape - BATT[2]
box("battery", bcx - BATT[0] / 2, bcy - BATT[1] / 2, z_batt, BATT[0], BATT[1], BATT[2], COLORS["battery"])
box("battery_label", bcx - BATT[0] / 2 + 2, bcy - BATT[1] / 2 + 4, z_batt - 0.3, BATT[0] - 4, BATT[1] - 12, 0.3,
    COLORS["batt_label"])

# ---------------- export ----------------
scene = trimesh.Scene()
meshes = []
for name, m, col in parts:
    m = m.copy()
    rgba = trimesh.visual.color.hex_to_rgba(col)
    m.visual.face_colors = rgba
    scene.add_geometry(m, node_name=f"{name}_{len(meshes)}")
    meshes.append(m)
merged = trimesh.util.concatenate(meshes)
merged.export(OUT / "wristband_assembly_v2.stl")
scene.export(OUT / "wristband_assembly_v2.glb")
groups = {}
for (name, _, _), m in zip(parts, meshes):
    key = name.split("_")[0] if not name.startswith(("foam", "battery", "pogo")) else name.split("_")[0]
    groups.setdefault(key, []).append(m)
for key, ms in groups.items():
    trimesh.util.concatenate(ms).export(OUT / "parts" / f"{key}.stl")

lo, hi = merged.bounds
print(f"overall size: {hi[0]-lo[0]:.1f} x {hi[1]-lo[1]:.1f} x {hi[2]-lo[2]:.1f} mm "
      f"(X {lo[0]:.1f}..{hi[0]:.1f}, Y {lo[1]:.1f}..{hi[1]:.1f}, Z {lo[2]:.1f}..{hi[2]:.1f})")
print(f"top side above board: {hi[2]:.1f} mm, back side below board: {-BOARD[2]-lo[2]:.1f} mm")

# ---------------- previews ----------------
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
from matplotlib.colors import to_rgb

# Small faces + back-face culling + depth sort (painter's algorithm). matplotlib's own 3D
# axes can't hide parts behind the large board, so the projection is done here.
fine = []
for (name, _, col), m in zip(parts, meshes):
    v, f = trimesh.remesh.subdivide_to_size(m.vertices, m.faces, max_edge=1.5)
    fm = trimesh.Trimesh(v, f, process=False)
    fine.append((fm, np.array(to_rgb(col))))


def render(fname, elev, azim, title):
    e, a = np.radians(elev), np.radians(azim)
    view = np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])   # towards the camera
    right = np.array([-np.sin(a), np.cos(a), 0.0])
    up = np.cross(view, right)
    light = view * 0.6 + up * 0.5 + right * 0.3; light /= np.linalg.norm(light)
    polys, cols, depth = [], [], []
    for fm, rgb in fine:
        tri = fm.vertices[fm.faces]
        n = fm.face_normals
        keep = n @ view > 1e-6                                  # faces turned towards the camera
        for t, nn in zip(tri[keep], n[keep]):
            polys.append(np.stack([t @ right, t @ up], axis=1))
            shade = 0.6 + 0.4 * max(0.0, float(nn @ light))
            cols.append(np.clip(rgb * shade, 0, 1))
            depth.append(float(t.mean(axis=0) @ view))
    order = np.argsort(depth)
    fig, ax = plt.subplots(figsize=(6, 7))
    ax.add_collection(PolyCollection([polys[i] for i in order], facecolors=[cols[i] for i in order],
                                     edgecolors=[cols[i] for i in order], linewidths=0.3))
    allp = np.concatenate(polys)
    ax.set_xlim(allp[:, 0].min() - 3, allp[:, 0].max() + 3)
    ax.set_ylim(allp[:, 1].min() - 3, allp[:, 1].max() + 3)
    ax.set_aspect("equal"); ax.axis("off"); ax.set_title(title, fontsize=11)
    fig.tight_layout(); fig.savefig(OUT / fname, dpi=170, bbox_inches="tight"); plt.close(fig)


render("preview_top_iso.png", 40, -125, "v2: component side (top)")
render("preview_back_iso.png", -40, -125, "v2: back side, battery on foam tape")
render("preview_side.png", 0, 0, "v2: side view (USB-C at the top)")
print("done")
