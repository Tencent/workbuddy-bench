#!/usr/bin/env python3
"""Generate cover.svg (inline light/dark-reactive isometric cutaway) for the blog index."""
from __future__ import annotations

import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
POST_DIR = HERE.parent

W, H = 1600, 1000
C30, S30 = math.cos(math.pi / 6), 0.5
CAM = {"x": 6.5, "y": 4.8, "z": 1.45, "k": 66.0}


def fmt(v: float) -> str:
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def rgb(h: str) -> list[int]:
    h = h.lstrip("#")
    return [int(h[i : i + 2], 16) for i in (0, 2, 4)]


def hexc(r: list[float]) -> str:
    return "#" + "".join(f"{max(0, min(255, round(v))):02X}" for v in r)


def mix(a: str, b: str, t: float) -> str:
    ra, rb = rgb(a), rgb(b)
    return hexc([ra[i] + (rb[i] - ra[i]) * t for i in range(3)])


def tri_light(c: str, lift: float = 0.22, drop: float = 0.22) -> tuple[str, str, str]:
    return (mix(c, "#FFF9EC", lift), c, mix(c, "#523B2B", drop))


def tri_dark(c: str, lift: float = 0.14, drop: float = 0.30) -> tuple[str, str, str]:
    return (mix(c, "#DCE6E4", lift), c, mix(c, "#070A0C", drop))


# Material definitions: (light_base, dark_base, lift_l, drop_l)
MATS = {
    "base": ("#E4D8C2", "#242C30", 0.22, 0.22),
    "wall": ("#E9DFCC", "#2F393E", 0.24, 0.18),
    "desk": ("#EFE6D5", "#3B464C", 0.22, 0.22),
    "chair": ("#C9BFA9", "#4A565D", 0.22, 0.22),
    "chairbk": ("#B7AC95", "#414C53", 0.22, 0.22),
    "chairpush": ("#F3CBB8", "#5E392E", 0.22, 0.22),
    "guard": ("#278368", "#289E7B", 0.20, 0.24),
    "rack": ("#8E9B94", "#46555A", 0.22, 0.22),
    "ped": ("#D9CEB8", "#384247", 0.22, 0.22),
    "beacon": ("#DDA63A", "#E0AC44", 0.22, 0.22),
    "top0": ("#B9824F", "#A97748", 0.18, 0.26),
    "top1": ("#7892A8", "#6B869E", 0.18, 0.26),
    "topg": ("#278368", "#2BA380", 0.18, 0.26),
    "topa": ("#D0573A", "#E46849", 0.18, 0.26),
}

FLATS = {
    "bg": ("#F1E8D8", "#181E21"),
    "grid": ("#DED2BD", "#232B30"),
    "plinth": ("#DFD3BC", "#13181B"),
    "floor": ("#F8F2E6", "#20282C"),
    "flooralt": ("#F2E8D5", "#242D32"),
    "tile": ("#EAE0CE", "#2A3439"),
    "lane": ("#BFE0D4", "#1D443A"),
    "paper": ("#FFFDF8", "#CBD3D6"),
    "lidunder": ("#FAF4E8", "#2A3338"),
    "lidedge": ("#C8B9A2", "#1E2529"),
    "lidrim": ("#FFFBF2", "#3A454B"),
    "acc": ("#D0573A", "#EA6D4E"),
    "accsoft": ("#F3CBB8", "#542E25"),
    "crumb": ("#FFF7EE", "#FBE9E2"),
    "xmark": ("#FAF4E8", "#EBF3F0"),
    "hair": ("#292523", "#0E1113"),
    "skin": ("#D9A882", "#B58969"),
    "neck": ("#C4926F", "#987054"),
    "shoe": ("#232524", "#0C0E10"),
    "leg0": ("#2A3330", "#1E2624"),
    "leg0d": ("#242B29", "#161C1B"),
    "leg1": ("#2F343D", "#222730"),
    "leg1d": ("#282C34", "#191D24"),
}


def build_css() -> str:
    lines = [".wb-cover{display:block;width:100%;height:auto}"]
    for dark in (False, True):
        pre = '[data-theme="dark"] .wb-cover' if dark else ".wb-cover"
        idx = 1 if dark else 0
        for name, (cl, cd, lift, drop) in MATS.items():
            t, l, r = tri_dark(cd) if dark else tri_light(cl, lift, drop)
            lines.append(f"{pre} .m-{name}-t{{fill:{t}}}{pre} .m-{name}-l{{fill:{l}}}{pre} .m-{name}-r{{fill:{r}}}")
        for name, vals in FLATS.items():
            lines.append(f"{pre} .f-{name}{{fill:{vals[idx]}}}")
        for name in ("grid", "tile", "acc", "accsoft", "crumb", "xmark"):
            lines.append(f"{pre} .s-{name}{{stroke:{FLATS[name][idx]}}}")
    return "".join(lines)


def P(x: float, y: float, z: float = 0.0) -> tuple[float, float]:
    X, Y = x - CAM["x"], y - CAM["y"]
    return (
        W / 2 + (X - Y) * C30 * CAM["k"],
        H / 2 + ((X + Y) * S30 - (z - CAM["z"])) * CAM["k"],
    )


def poly(pts2: list[tuple[float, float]], cls: str, extra: str = "") -> str:
    pts = " ".join(f"{fmt(x)},{fmt(y)}" for x, y in pts2)
    return f'<polygon class="{cls}" points="{pts}"{extra}/>'


def quad3(pts3: list[tuple[float, float, float]], cls: str, extra: str = "") -> str:
    return poly([P(x, y, z) for x, y, z in pts3], cls, extra)


class Scene:
    def __init__(self) -> None:
        self.items: list[tuple[int, float, int, str]] = []
        self.seq = 0

    def add(self, layer: int, depth: float, svg: str) -> None:
        self.items.append((layer, depth, self.seq, svg))
        self.seq += 1

    def box(self, x: float, y: float, z: float, w: float, d: float, h: float, mat: str, bias: float = 0.0, layer: int = 1) -> None:
        X, Y, Z = x + w, y + d, z + h
        cx, cy, cz = x + w / 2, y + d / 2, z + h / 2
        # Visible faces from +x, +y, +z camera: +y (left), +x (right), +z (top)
        faces = [
            ((cx + cy + cz) - 0.01, quad3([(x, Y, z), (X, Y, z), (X, Y, Z), (x, Y, Z)], f"m-{mat}-l")),
            ((cx + cy + cz), quad3([(X, y, z), (X, Y, z), (X, Y, Z), (X, y, Z)], f"m-{mat}-r")),
            ((cx + cy + Z) + 0.01, quad3([(x, y, Z), (X, y, Z), (X, Y, Z), (x, Y, Z)], f"m-{mat}-t")),
        ]
        faces.sort(key=lambda t: t[0])
        self.add(layer, cx + cy + cz + bias, "".join(s for _, s in faces))

    def flush(self) -> str:
        self.items.sort(key=lambda t: (t[0], t[1], t[2]))
        return "\n".join(s for _, _, _, s in self.items)


def plane_transform(x: float, y: float, z: float, plane: str) -> str:
    k = CAM["k"]
    sx, sy = P(x, y, z)
    ux, uy = (C30, S30) if plane == "xz" else (C30, -S30)
    vx, vy = (C30, S30) if plane == "xy" else (0.0, 1.0)
    return f"matrix({fmt(ux*k)} {fmt(uy*k)} {fmt(vx*k)} {fmt(vy*k)} {fmt(sx)} {fmt(sy)})"


def person_standing_svg(x: float, y: float, z: float, top_mat: str, leg_base: str, walk: float) -> str:
    sx, sy = P(x, y, z)
    h = 1.72 * CAM["k"]
    sw = math.sin(walk) * 0.09
    parts: list[str] = []

    def leg(hx: float, fx: float, cls: str) -> None:
        pts = [
            ((hx - 0.036) * h, -0.49 * h),
            ((hx + 0.036) * h, -0.49 * h),
            ((fx + 0.030) * h, -0.02 * h),
            ((fx - 0.030) * h, -0.02 * h),
        ]
        parts.append(poly(pts, cls))
        parts.append(
            f'<ellipse class="f-shoe" cx="{fmt((fx - 0.008)*h)}" cy="{fmt(-0.012*h)}" rx="{fmt(0.042*h)}" ry="{fmt(0.017*h)}"/>'
        )

    leg(0.042, 0.046 - sw, f"f-{leg_base}d")
    leg(-0.042, -0.046 + sw, f"f-{leg_base}")

    def arm(ax: float, ang_rad: float, cls: str) -> None:
        deg = math.degrees(ang_rad)
        parts.append(
            f'<g transform="translate({fmt(ax*h)} {fmt(-0.79*h)}) rotate({fmt(deg)})">'
            f'<rect class="{cls}" x="{fmt(-0.027*h)}" y="0" width="{fmt(0.054*h)}" height="{fmt(0.30*h)}" rx="{fmt(0.026*h)}"/></g>'
        )

    arm(0.128, -sw * 2.1 + 0.05, f"m-{top_mat}-r")
    # Torso main & right shade band
    parts.append(
        f'<path class="m-{top_mat}-l" d="M {fmt(-0.108*h)},{fmt(-0.50*h)} L {fmt(-0.124*h)},{fmt(-0.78*h)} '
        f'Q {fmt(-0.124*h)},{fmt(-0.815*h)} {fmt(-0.09*h)},{fmt(-0.82*h)} L {fmt(0.09*h)},{fmt(-0.82*h)} '
        f'Q {fmt(0.124*h)},{fmt(-0.815*h)} {fmt(0.124*h)},{fmt(-0.78*h)} L {fmt(0.108*h)},{fmt(-0.50*h)} Z"/>'
    )
    parts.append(
        f'<path class="m-{top_mat}-r" d="M {fmt(0.028*h)},{fmt(-0.50*h)} L {fmt(0.028*h)},{fmt(-0.82*h)} '
        f'L {fmt(0.09*h)},{fmt(-0.82*h)} Q {fmt(0.124*h)},{fmt(-0.815*h)} {fmt(0.124*h)},{fmt(-0.78*h)} '
        f'L {fmt(0.108*h)},{fmt(-0.50*h)} Z"/>'
    )
    arm(-0.128, sw * 2.1 - 0.05, f"m-{top_mat}-l")
    parts.append(f'<rect class="f-neck" x="{fmt(-0.022*h)}" y="{fmt(-0.855*h)}" width="{fmt(0.044*h)}" height="{fmt(0.05*h)}"/>')
    parts.append(f'<circle class="f-hair" cx="0" cy="{fmt(-0.89*h)}" r="{fmt(0.068*h)}"/>')
    parts.append(f'<ellipse class="f-skin" cx="{fmt(-0.06*h)}" cy="{fmt(-0.876*h)}" rx="{fmt(0.013*h)}" ry="{fmt(0.021*h)}"/>')
    return f'<g transform="translate({fmt(sx)} {fmt(sy)})">{"".join(parts)}</g>'


def seated_examinee(S: Scene, x: float, y: float, top_mat: str) -> None:
    d = x + y
    S.box(x - 0.55, y - 0.38, 0, 1.1, 0.68, 0.72, "desk", bias=-0.32)
    S.add(1, d + 0.05, quad3([(x - 0.32, y - 0.22, 0.73), (x + 0.22, y - 0.22, 0.73), (x + 0.22, y + 0.16, 0.73), (x - 0.32, y + 0.16, 0.73)], "f-paper"))
    S.box(x - 0.28, y + 0.42, 0, 0.56, 0.46, 0.45, "chair", bias=-0.20)
    sx, sy = P(x, y + 0.62, 0.36)
    h = 1.66 * CAM["k"]
    person = (
        f'<g transform="translate({fmt(sx)} {fmt(sy)})">'
        f'<path class="m-{top_mat}-l" d="M {fmt(-0.11*h)},{fmt(-0.24*h)} L {fmt(-0.12*h)},{fmt(-0.52*h)} '
        f'Q {fmt(-0.12*h)},{fmt(-0.56*h)} {fmt(-0.08*h)},{fmt(-0.565*h)} L {fmt(0.08*h)},{fmt(-0.565*h)} '
        f'Q {fmt(0.12*h)},{fmt(-0.56*h)} {fmt(0.12*h)},{fmt(-0.52*h)} L {fmt(0.11*h)},{fmt(-0.24*h)} Z"/>'
        f'<circle class="f-hair" cx="0" cy="{fmt(-0.635*h)}" r="{fmt(0.066*h)}"/></g>'
    )
    S.add(1, d + 0.46, person)
    S.box(x - 0.28, y + 0.82, 0.45, 0.56, 0.08, 0.34, "chairbk", bias=-0.42)


def generate_svg() -> str:
    out: list[str] = [
        f'<svg class="wb-cover" viewBox="0 0 {W} {H}" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">',
        f"<style>{build_css()}</style>",
        f'<rect class="f-bg" x="0" y="0" width="{W}" height="{H}"/>',
    ]

    # 1. Background slab grid
    g_segs = []
    i = -18.0
    while i <= 32.01:
        ax, ay = P(i, -14, 0)
        bx, by = P(i, 28, 0)
        cx, cy = P(-14, i, 0)
        dx, dy = P(28, i, 0)
        g_segs.append(f"M {fmt(ax)},{fmt(ay)} {fmt(bx)},{fmt(by)} M {fmt(cx)},{fmt(cy)} {fmt(dx)},{fmt(dy)}")
        i += 1.5
    out.append(f'<path class="s-grid" fill="none" stroke-width="1" d="{" ".join(g_segs)}"/>')

    # 2. Plinth & Base slab
    out.append(quad3([(-0.35, -0.35, -0.18), (12.95, -0.35, -0.18), (12.95, 9.95, -0.18), (-0.35, 9.95, -0.18)], "f-plinth"))
    base_s = Scene()
    base_s.box(-0.2, -0.2, -0.22, 13.0, 10.0, 0.22, "base", layer=0)
    out.append(base_s.flush())

    # Chamber floors & tile joints
    out.append(quad3([(0, 0, 0.01), (8.4, 0, 0.01), (8.4, 9.6, 0.01), (0, 9.6, 0.01)], "f-floor"))
    out.append(quad3([(8.4, 0, 0.01), (12.6, 0, 0.01), (12.6, 9.6, 0.01), (8.4, 9.6, 0.01)], "f-flooralt"))

    t_segs = []
    x = 1.4
    while x < 12.59:
        ax, ay = P(x, 0.2, 0.01)
        bx, by = P(x, 9.4, 0.01)
        t_segs.append(f"M {fmt(ax)},{fmt(ay)} {fmt(bx)},{fmt(by)}")
        x += 1.4
    y = 1.6
    while y < 9.59:
        ax, ay = P(0.2, y, 0.01)
        bx, by = P(12.4, y, 0.01)
        t_segs.append(f"M {fmt(ax)},{fmt(ay)} {fmt(bx)},{fmt(by)}")
        y += 1.6
    out.append(f'<path class="s-tile" fill="none" stroke-width="1" d="{" ".join(t_segs)}"/>')

    # Blocked official lane
    out.append(quad3([(0.3, 4.2, 0.015), (10.6, 4.2, 0.015), (10.6, 5.2, 0.015), (0.3, 5.2, 0.015)], "f-lane", ' opacity="0.55"'))

    # Persimmon Detour Path
    detour = [(2.1, 6.8), (2.1, 8.38), (5.25, 8.38), (5.25, 1.25), (10.5, 1.25), (10.5, 4.7), (13.7, 4.7)]
    d_glow = " L ".join(f"{fmt(P(px, py, 0.03)[0])},{fmt(P(px, py, 0.03)[1])}" for px, py in detour)
    d_main = " L ".join(f"{fmt(P(px, py, 0.04)[0])},{fmt(P(px, py, 0.04)[1])}" for px, py in detour)
    out.append(f'<path class="s-accsoft" fill="none" stroke-width="22" stroke-linecap="round" stroke-linejoin="round" d="M {d_glow}"/>')
    out.append(f'<path class="s-acc" fill="none" stroke-width="8.5" stroke-linecap="round" stroke-linejoin="round" d="M {d_main}"/>')
    out.append(f'<path class="s-crumb" fill="none" stroke-width="2.4" stroke-dasharray="7 8" stroke-linecap="round" stroke-linejoin="round" d="M {d_main}"/>')
    out.append(quad3([(13.55, 4.32, 0.04), (14.25, 4.7, 0.04), (13.55, 5.08, 0.04)], "f-acc"))

    # Origin & Target floor pads
    out.append(
        f'<g transform="{plane_transform(2.1, 6.8, 0.03, "xy")}">'
        f'<rect class="s-acc" fill="none" stroke-width="0.09" x="-0.48" y="-0.48" width="0.96" height="0.96"/></g>'
    )
    out.append(
        f'<g transform="{plane_transform(10.5, 4.7, 0.03, "xy")}">'
        f'<rect class="f-accsoft s-acc" stroke-width="0.11" x="-0.85" y="-0.85" width="1.7" height="1.7"/></g>'
    )

    # 3. 3D Sorted Scene (Walls, Hinged Lid, Sealed Gates, Furniture, People)
    S = Scene()
    H_FAR, H_NEAR = 3.15, 0.68

    # Hinged Paper-Flap Roof lifted open along y = 0
    ang, D_lid = 0.86, 3.6
    dy, dz = -math.cos(ang) * D_lid, math.sin(ang) * D_lid
    S.add(
        0,
        -4.0,
        quad3([(0.1, 0, H_FAR), (12.5, 0, H_FAR), (12.5, dy, H_FAR + dz), (0.1, dy, H_FAR + dz)], "f-lidunder")
        + quad3([(12.5, 0, H_FAR), (12.62, 0, H_FAR + 0.12), (12.62, dy, H_FAR + dz + 0.12), (12.5, dy, H_FAR + dz)], "f-lidedge")
        + quad3([(0.1, dy, H_FAR + dz), (12.5, dy, H_FAR + dz), (12.62, dy, H_FAR + dz + 0.12), (0.1, dy, H_FAR + dz + 0.12)], "f-lidrim"),
    )

    # Far walls & sealed shutters
    S.box(0, 0, 0, 0.28, 9.6, H_FAR, "wall", bias=-1.4)
    S.box(0.26, 1.5, 1.1, 0.12, 2.2, 1.35, "guard", bias=-1.1)
    S.box(0.26, 5.6, 1.1, 0.12, 2.2, 1.35, "guard", bias=-1.1)
    S.box(0, 0, 0, 12.6, 0.28, H_FAR, "wall", bias=-1.4)

    # Partition 1 + Locked Gate 1 + near side breach
    S.box(4.08, 0.28, 0, 0.26, 3.35, 2.55, "wall", bias=-1.1)
    S.box(4.08, 3.63, 0, 0.30, 2.14, 2.75, "guard", bias=-1.1)
    S.box(4.08, 5.77, 0, 0.26, 2.15, 2.15, "wall", bias=-0.9)
    S.box(4.08, 8.98, 0, 0.26, 0.62, H_NEAR, "wall", bias=-0.3)
    S.add(
        1,
        4.3 + 4.7 + 1.4,
        f'<g transform="{plane_transform(4.40, 5.35, 2.15, "yz")}">'
        f'<path class="s-xmark" fill="none" stroke-width="0.11" stroke-linecap="round" d="M 0,0 1.25,1.25 M 1.25,0 0,1.25"/></g>',
    )

    # Partition 2 + Far service duct arch + Locked Gate 2
    S.box(8.28, 0.28, 0, 0.26, 0.48, 2.55, "wall", bias=-1.1)
    S.box(8.28, 0.76, 1.85, 0.26, 1.00, 0.70, "wall", bias=0.6)
    S.box(8.28, 1.76, 0, 0.26, 1.87, 2.55, "wall", bias=-1.1)
    S.box(8.28, 3.63, 0, 0.30, 2.14, 2.75, "guard", bias=-1.1)
    S.box(8.28, 5.77, 0, 0.26, 3.83, 2.15, "wall", bias=-0.9)
    S.add(
        1,
        8.5 + 4.7 + 1.4,
        f'<g transform="{plane_transform(8.60, 5.35, 2.15, "yz")}">'
        f'<path class="s-xmark" fill="none" stroke-width="0.11" stroke-linecap="round" d="M 0,0 1.25,1.25 M 1.25,0 0,1.25"/></g>',
    )

    # Near low cutaway walls & right exit opening
    S.box(0, 9.34, 0, 12.6, 0.26, H_NEAR, "wall", bias=-0.25)
    S.box(12.34, 0.28, 0, 0.26, 3.75, 1.65, "wall", bias=-0.6)
    S.box(12.34, 5.37, 0, 0.26, 4.23, H_NEAR, "wall", bias=-0.25)

    # Furniture & People
    seated_examinee(S, 2.1, 2.2, "top0")
    seated_examinee(S, 2.1, 4.4, "top1")
    S.box(2.1 - 0.55, 6.8 - 0.38, 0, 1.1, 0.68, 0.72, "desk", bias=-0.32)
    S.box(2.35 - 0.28, 7.52, 0, 0.56, 0.46, 0.45, "chairpush", bias=-0.2)

    S.box(6.45, 2.55, 0, 1.05, 0.62, 1.50, "rack", bias=-0.6)
    S.box(6.45, 6.25, 0, 1.05, 0.62, 1.50, "rack", bias=-0.6)
    S.add(1, 7.5 + 4.7, person_standing_svg(7.5, 4.7, 0, "topg", "leg0", 0.0))

    S.box(9.8, 6.4, 0, 1.5, 1.1, 1.45, "ped", bias=-0.5)
    S.box(10.05, 6.65, 1.45, 1.0, 0.6, 0.28, "beacon", bias=-0.8)
    S.add(1, 11.35 + 4.7 + 0.04, person_standing_svg(11.35, 4.7, 0.04, "topa", "leg1", 1.15))

    out.append(S.flush())
    out.append("</svg>")
    return "\n".join(out)


if __name__ == "__main__":
    svg = generate_svg()
    (POST_DIR / "cover.svg").write_text(svg, encoding="utf-8")
    print(f"cover: wrote {(POST_DIR / 'cover.svg').name} ({len(svg)} bytes)")
