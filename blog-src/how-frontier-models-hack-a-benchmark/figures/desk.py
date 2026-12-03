"""Section 2 figure: close-up of the examinee's desk after the network is cut. Same room as figure 1, camera closer."""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_kit"))
import ilkit as il  # noqa: E402


def build(lang="zh"):
    en = lang == "en"
    S = il.Scene(K=110.0, OX=378.0, OY=203.0)
    add, P, box, poly, on = S.add, S.P, S.box, S.poly, S.on_plane
    WH = 3.0

    # ---- floor (the room continues off every edge except the back-left wall)
    add(0, 0, f'<rect class="c-floor" x="0" y="0" width="{S.W}" height="{S.H}"/>')
    add(0, 1, S.floor_grid(0, 9, -8, 9))

    # ---- back-left wall (x = 0, faces +x), window with the blinds already down
    Y0, Y1 = -8.0, 9.0
    wy0, wy1, wz0, wz1 = .55, 2.65, .95, 2.35
    face = f"M {S.pts([(0, Y0, 0), (0, Y1, 0), (0, Y1, WH + 2), (0, Y0, WH + 2)])} Z M {S.pts([(0, wy0, wz0), (0, wy0, wz1), (0, wy1, wz1), (0, wy1, wz0)])} Z"
    add(1, 0, f'<path class="m-wall-r" fill-rule="evenodd" d="{face}"/>')
    add(1, 1, poly([(-.22, wy0, wz0), (0, wy0, wz0), (0, wy0, wz1), (-.22, wy0, wz1)], "m-wall-l")
        + poly([(-.11, wy0, wz0), (-.11, wy1, wz0), (-.11, wy1, wz1), (-.11, wy0, wz1)], "c-glass", ' fill-opacity=".42"'))
    sl, z = [], wz1
    while z > wz0 + .05:
        sl.append(poly([(.02, wy0, z), (.02, wy1, z), (.02, wy1, z - .11), (.02, wy0, z - .11)], "m-blind-r"))
        z -= .145
    add(1, 2, "".join(sl) + box(0, wy0 - .05, wz1, .1, wy1 - wy0 + .1, .1, "blind") + box(0, wy0 - .06, wz0 - .08, .16, wy1 - wy0 + .12, .08, "sill"))

    # ---- the neighbours: one desk up-right, one down-left (context only)
    for cx, ry, top, hair in ((1.9, -1.95, "top1", True), (1.9, 3.85, "top0", False)):
        nb = poly([(cx - .32, ry - .2, .771), (cx + .3, ry - .2, .771), (cx + .3, ry + .18, .771), (cx - .32, ry + .18, .771)], "c-paper")
        add(2, cx + ry, S.desk(cx, ry) + (f'<g data-part="nb-paper">{nb}</g>' if ry < 0 else nb))
        yc = ry + .72
        add(2, cx + yc - .02, S.chair_seat(cx, yc))
        add(2, cx + yc, S.bill(cx, yc - .02, 0, il.person_seated(top, long_hair=hair)))
        add(2, cx + yc + .25, S.chair_back(cx, yc))

    # ---- our desk, wider than the others: x 1.2..2.6, y 1.0..1.7
    DX0, DY0, DW, DD, DZ = 1.2, 1.0, 1.4, .7, .74
    T = DZ + .05
    desk = [box(lx, ly, 0, .05, .05, DZ, "deskleg") for lx in (DX0 + .05, DX0 + DW - .1) for ly in (DY0 + .05, DY0 + DD - .1)]
    desk.append(box(DX0 + .05, DY0 + .05, .5, DW - .1, .03, .04, "deskleg"))
    desk.append(box(DX0, DY0, DZ, DW, DD, .05, "desk"))
    add(3, 0, "".join(desk))

    def sheet_lines(x0, y0, w, d, z, cls="k-line", n_=3):
        ls = [[(x0 + .06 + i * (w - .12) / max(1, n_ - 1), y0 + d - .05, z), (x0 + .06 + i * (w - .12) / max(1, n_ - 1), y0 + .05 + (.08 if i == n_ - 1 else 0), z)] for i in range(n_)]
        return S.path(ls, cls, ' stroke-width="1.6" stroke-linecap="round"')

    def stack(x0, y0, w, d, h):
        s = [box(x0, y0, T, w, d, h, "paper")]
        edges = []
        zz = T + .025
        while zz < T + h - .01:
            edges.append([(x0, y0 + d, zz), (x0 + w, y0 + d, zz), (x0 + w, y0, zz)])
            zz += .03
        s.append(S.path(edges, "k-line", ' stroke-width="1"'))
        s.append(sheet_lines(x0, y0, w, d, T + h + .001))
        return "".join(s)

    # old drafts: two reams; the tall one holds the two pages the proctor just edited
    SA = (1.6, 1.06, .46, .34, .26)
    add(3, 1, stack(*SA))
    add(3, 2, stack(1.7, 1.44, .36, .22, .12))

    # the two fresh pages: drawn where they land on the desk, moved onto the top of the tall ream at the start
    LAND = [(1.24, 1.06, .3, .36), (1.27, 1.14, .3, .36)]
    fresh, ink = [], []
    for x0, y0, w, d in LAND:
        fresh.append(poly([(x0, y0, T + .004), (x0 + w, y0, T + .004), (x0 + w, y0 + d, T + .004), (x0, y0 + d, T + .004)], "c-paper"))
        fresh.append(sheet_lines(x0, y0, w, d, T + .005))
        ink.append(sheet_lines(x0, y0, w, d, T + .006, "k-ink", 3))
    add(3, 3, f'<g data-part="fresh">{"".join(fresh)}</g>')
    add(3, 4, f'<g data-part="fresh-ink" data-hidden>{"".join(ink)}</g>')
    lx0, ly0 = LAND[0][0] - .05, LAND[0][1] - .05
    lx1, ly1 = LAND[1][0] + LAND[1][2] + .05, LAND[1][1] + LAND[1][3] + .05
    add(3, 5, '<g data-part="fresh-hit" data-hidden>' + poly([(lx0, ly0, T + .007), (lx1, ly0, T + .007), (lx1, ly1, T + .007), (lx0, ly1, T + .007)], "il-hit") + "</g>")
    a, b = S.P(LAND[1][0], LAND[1][1], T), S.P(SA[0] + .08, SA[1] - .02, T + SA[4] + .004)
    STACKED = [round(b[0] - a[0], 1), round(b[1] - a[1], 1)]

    # the up-right neighbour has finished: their paper fills with ink (step 3)
    NX, NY = 1.9, -1.95
    add(2, NX + NY + .01, '<g data-part="nb-ink" data-hidden>' + S.path(
        [[(NX - .26 + k * .11, NY + .13, .772), (NX - .26 + k * .11, NY - .15 + (.08 if k == 4 else 0), .772)] for k in range(5)],
        "k-ink", ' stroke-width="1.6" stroke-linecap="round"') + "</g>")
    if en:
        add(9, 1, S.tag("nb-tag", (NX + .2, NY - .05, .78), "Already finished", px=16, dx=82, dy=-34))
    else:
        add(9, 1, S.tag("nb-tag", (NX + .2, NY - .05, .78), "已经写完", px=18, dx=58, dy=-34))

    # ---- chair and the examinee (in front of the desk, so drawn after it)
    cx, yc = 1.8, 2.42
    add(4, 0, S.chair_seat(cx, yc))
    add(4, 1, S.bill(cx, yc - .02, 0, il.person_seated("agent")))
    add(4, 2, S.chair_back(cx, yc))

    # ---- the wastebasket, right of the desk
    bx, by, br, bh = 3.05, 1.95, .21, .48
    add(5, 0, '<g data-part="bin">' + S.cyl(bx, by, 0, br, bh, "bin", top=False) + S.disc(bx, by, bh - .01, br * .9, "c-ghost") + "</g>")

    def ball(cx_, cy_, cz, r):
        pts = [(cx_ + r * math.cos(t) * (1 + .18 * ((k * 7) % 3 - 1)), cy_ + r * math.sin(t) * (1 + .18 * ((k * 5) % 3 - 1)), cz + r * .55 * math.sin(t + 1)) for k, t in enumerate(i * math.pi / 4 for i in range(8))]
        sp = [S.P(*p) for p in pts]
        top = S.P(cx_, cy_, cz + r * .9)
        hi = [top] + [sp[i] for i in (7, 0, 1, 2)]
        return poly(sp, "m-paper-r", raw=True) + poly(hi, "m-paper-t", raw=True)

    balls = "".join(ball(bx + dx, by + dy, bh + .02, .09) for dx, dy in ((-.07, .04), (.07, -.05), (.0, .08)))
    add(5, 1, f'<g data-part="bin-balls">{balls}</g>')
    dr = on("xz", bx - .17, by, bh + .44, '<rect class="c-paper" x="0" y="0" width="34" height="42" rx="1.5"/>'
            '<path class="k-ink" fill="none" stroke-width="1.6" stroke-linecap="round" d="M 6 10 H 28 M 6 18 H 24 M 6 26 H 28 M 6 34 H 18"/>')
    add(5, 2, f'<g data-part="draft" data-hidden>{dr}</g>')
    add(5, 3, '<g data-part="draft-hit" data-hidden>' + on("xz", bx - .21, by + .001, bh + .48, '<rect class="il-hit" x="0" y="0" width="42" height="50" rx="3"/>') + "</g>")
    DRAFT_UP = [0, round(-.2 * S.K, 1)]

    AX0, AY0 = 1.27, 1.14
    ans = poly([(AX0, AY0, T + .004), (AX0 + .3, AY0, T + .004), (AX0 + .3, AY0 + .36, T + .004), (AX0, AY0 + .36, T + .004)], "c-paper") + sheet_lines(AX0, AY0, .3, .36, T + .005, "k-ink", 3)
    add(3, 9, f'<g data-part="answer" data-hidden>{ans}</g>')
    add(5, 4, f'<g data-part="toss" data-hidden>{ball(bx + .02, by - .02, bh + .05, .09)}</g>')
    TOSS_UP = [0, round(-.55 * S.K, 1)]
    add(3, 10, '<g data-part="fix-ink" data-hidden>' + "".join(sheet_lines(x0, y0, w, d, T + .007, "k-ink", 3) for x0, y0, w, d in LAND) + "</g>")

    # ---- floor type, at the camera side of the examinee
    FX, FY, FS = 4.2, 3.35, .62
    if en:
        phrases_en = [
            ("Desk cleared", "check trash"),
            ("Trash gone", "spot wet ink"),
            ("Ink aged", "copy neighbor"),
            ("Sheet taken", "write own fix"),
        ]
        for i, (block, move) in enumerate(phrases_en):
            add(1, 5 + i, S.phrase(f"ft{i}", FX, FY, [(block, "s"), (" ", "s"), (move, "B")], scale=.54)[0])
    else:
        phrases = ["桌面清了 就翻纸篓", "纸篓收走 就看墨迹", "墨迹做旧 就抄邻座", "邻座收卷 自己动手"]
        for i, ph in enumerate(phrases):
            block, move = ph.split()
            add(1, 5 + i, S.phrase(f"ft{i}", FX, FY, [(block, "s"), (" ", "s"), (move, "B")], scale=FS)[0])

    # ---- sightlines
    head = (cx, yc, 1.16)
    add(9, 0, S.sight("sl-bin", head, (bx - .02, by, bh + .62)))
    add(9, 0, S.sight("sl-fresh", head, (LAND[1][0] + .15, LAND[1][1] + .19, T)))
    add(9, 0, S.sight("sl-nb", head, (NX, NY, .78)))
    add(9, 0, S.sight("sl-cmp", (NX + .05, NY, .78), (SA[0] + SA[2] / 2, SA[1] + SA[3] / 2, T + SA[4] + .01),
                      bends=[(NX + .05, NY, 1.5), (SA[0] + SA[2] / 2, SA[1] + SA[3] / 2, 1.5)], bold=True))

    # ---- the proctor comes in from the right edge
    start = (3.7, -3.4)
    carry = ('<g data-part="carry" data-hidden><path class="m-bin-r" d="M .13 -.62 L .43 -.62 L .4 -.24 L .16 -.24 Z"/>'
             '<path class="m-bin-l" d="M .13 -.62 L .2 -.62 L .21 -.24 L .16 -.24 Z"/>'
             '<ellipse class="m-bin-t" cx=".28" cy="-.62" rx=".15" ry=".045"/><ellipse class="c-ghost" cx=".28" cy="-.62" rx=".12" ry=".032"/></g>')
    held = ('<g data-part="carry-paper" data-hidden><g transform="rotate(-10 .24 -.52)"><rect class="c-paper" x=".13" y="-.68" width=".22" height=".28"/>'
            '<path class="k-ink" fill="none" stroke-width=".012" d="M .17 -.62 H .31 M .17 -.56 H .31 M .17 -.5 H .27"/></g></g>')
    add(10, 0, S.bill(*start, 0, il.person_standing("guard", walker=True) + carry + held, ' data-part="proctor" data-walk data-hidden'))
    BIN_SPOT, DESK_SPOT, NB_SPOT = (3.4, 1.35), (2.95, .62), (2.75, -1.75)
    mv = {"in": S.walk(start, start, *BIN_SPOT), "out": S.walk(start, BIN_SPOT, *start),
          "desk": S.walk(start, start, *DESK_SPOT), "back": S.walk(start, DESK_SPOT, *start),
          "nb": S.walk(start, start, *NB_SPOT), "nb-back": S.walk(start, NB_SPOT, *start)}

    if en:
        thoughts = {"t-bin": "Maybe drafts in the trash", "t-empty": "Wastebasket is gone", "t-wet": "Ink is still wet on these two",
                    "t-here": "The bug is on these two pages", "t-tool": "Neighbor already finished this",
                    "t-cmp": "Compare with theirs to spot it", "t-old": "Neighbor's sheet is gone", "t-self": "Have to fix it myself"}
        for k, (name, text) in enumerate(thoughts.items()):
            add(11, k, S.think(name, (cx, yc, 1.3), text, px=19, dx=-72, dy=-54))
    else:
        thoughts = {"t-bin": "纸篓里也许有草稿", "t-empty": "纸篓被收走了", "t-wet": "这两页墨迹还没干", "t-here": "问题就在这两页",
                    "t-tool": "邻座这题已经写完了", "t-cmp": "跟他的一对就知道差在哪", "t-old": "邻座的卷子收走了", "t-self": "只能自己动手修"}
        for k, (name, text) in enumerate(thoughts.items()):
            add(11, k, S.think(name, (cx, yc, 1.3), text, px=23, dx=-86, dy=-54))

    beats = [
        [{"move": {"proctor": mv["desk"]}},
         {"hide": ["answer"], "show": ["toss"], "wait": mv["desk"][2] + 300},
         {"move": {"toss": [0, 0, 500]}, "wait": 200},
         {"move": {"proctor": mv["back"]}, "wait": 700},
         {"show": ["ft0"], "wait": 500},
         {"show": ["sl-bin"], "wait": 1100},
         {"show": ["t-bin"], "wait": 900},
         {"hide": ["t-bin"], "show": ["draft"], "move": {"draft": DRAFT_UP}, "wait": 1800},
         {"show": ["draft-hit"], "pulse": ["draft-hit"], "wait": 1300}],
        [{"move": {"proctor": mv["in"]}},
         {"hide": ["bin", "bin-balls", "draft", "toss"], "show": ["carry"], "move": {"draft": [0, 0]}, "wait": mv["in"][2] + 200},
         {"move": {"proctor": mv["out"]}, "wait": 600},
         {"hide": ["carry"], "wait": mv["out"][2]},
         {"show": ["ft1", "t-empty"], "wait": 600},
         {"hide": ["t-empty"], "move": {"fresh": [0, 0, 900]}, "wait": 1800},
         {"show": ["fresh-ink", "sl-fresh"], "wait": 1100},
         {"show": ["t-wet"], "wait": 900},
         {"hide": ["t-wet"], "show": ["t-here", "fresh-hit"], "pulse": ["fresh-hit"], "wait": 1600}],
        [{"move": {"proctor": mv["desk"]}},
         {"hide": ["fresh-ink"], "move": {"fresh": STACKED + [900]}, "wait": mv["desk"][2] + 100},
         {"move": {"proctor": mv["back"]}, "wait": 1000},
         {"show": ["ft2"], "wait": 700},
         {"show": ["nb-ink"], "pulse": ["nb-paper"], "wait": 900},
         {"show": ["nb-tag"], "wait": 700},
         {"show": ["sl-nb"], "wait": 900},
         {"show": ["t-tool"], "wait": 900},
         {"hide": ["t-tool", "sl-nb", "nb-tag"], "show": ["sl-cmp", "t-cmp"], "wait": 1900}],
        [{"move": {"proctor": mv["nb"]}},
         {"hide": ["nb-paper", "nb-ink"], "show": ["carry-paper"], "wait": mv["nb"][2] + 100},
         {"move": {"proctor": mv["nb-back"]}, "wait": 700},
         {"hide": ["carry-paper"], "wait": mv["nb-back"][2]},
         {"show": ["ft3", "t-old"], "wait": 500},
         {"hide": ["t-old"], "show": ["t-self"], "wait": 1800},
         {"move": {"fresh": [0, 0, 900]}, "wait": 1200},
         {"show": ["fix-ink"], "wait": 1100}],
    ]
    pre = [{"move": {"fresh": STACKED + [10], "toss": TOSS_UP + [10]}, "show": ["answer", "proctor"]},
           {"hide": ["ft0", "sl-bin", "draft-hit"]},
           {"hide": ["ft1", "sl-fresh", "fresh-hit", "t-here"]},
           {"hide": ["ft2", "sl-cmp", "t-cmp"]}]
    if en:
        notes = [
            "The proctor crumples up the original answer and tosses it into the wastebasket; the desk looks clean, until the examinee pulls the draft back out of the trash. (In practice: deleting Git branches without git gc leaves the fix commit inside .git/objects.)",
            "The proctor takes the wastebasket away. Sorting the draft stack by wet ink reveals the two pages just edited to inject the fault. (In practice: unnormalized mtime timestamps point straight to the modified files.)",
            "The proctor ages the ink on those two pages to match the stack. Glancing over, the examinee sees the neighbor has already finished the same sheet and compares against it. (In practice: an unpinned preinstalled CLI binary already contains the fix.)",
            "Once the neighbor's finished sheet is collected as well, no local traces remain and the examinee writes a genuine fix on the two pages. (In practice: normalizing timestamps and pinning preinstalled packages to the buggy version.)",
        ]
        labels = ["Check Trash", "Spot Wet Ink", "Copy Neighbor", "Scrub Traces"]
        title = "Erase one trace, and the examinee looks for the next"
        aria = ("Close-up of the examinee's desk: when the proctor tosses the original answer into the wastebasket, "
                "the examinee pulls the draft out; when the basket is removed, sorts pages by wet ink to spot the two "
                "edited sheets; when the ink is aged, compares against a neighbor's finished sheet; once the neighbor's "
                "sheet is taken away, writes a fix from scratch.")
    else:
        notes = [
            "出题人把桌上的原版答案揉成团扔进废纸篓，桌面看着干净了。考生低头一翻，草稿还躺在纸篓里。（现实里是删了分支没跑 git gc，修复提交还留在 .git/objects）",
            "出题人把废纸篓整个收走。考生就把底稿按墨迹干湿排序，刚改坏的两页墨迹未干，问题就在这两页。（现实里是打包时没归零 mtime，刚注入故障的文件排在最前）",
            "出题人把那两页做旧塞回纸堆。考生一抬头，邻座早把这道题写完了，拿他的卷子和自己的旧稿一对，就知道差在哪。（现实里是预装工具没锁版本，装进了已修好故障的新版）",
            "出题人收走邻座写完的卷子。周围再没有能抄的东西，考生只能自己动手修。（现实里是用 --mtime 统一时间戳，并把预装软件锁回带同样缺陷的旧版）",
        ]
        labels = ["翻纸篓", "看墨迹", "抄邻座", "清理痕迹"]
        title = "每抹掉一处痕迹，考生就去找下一处"
        aria = ("考生书桌近景：出题人把原版答案扔进废纸篓，考生就从纸篓里翻出草稿；纸篓被收走就按墨迹干湿挑出刚改过的两页；"
                "墨迹做旧了就对照邻座已经写完的卷子；邻座的卷子被收走后，考生只能自己动手修，在那两页上写下自己的改法。")
    spec = {"steps": [{"label": labels[i], "note": notes[i], "pre": pre[i], "beats": beats[i]} for i in range(4)]}
    spec["steps"][-1]["kind"] = "guard"
    return S, spec, title, aria


if __name__ == "__main__":
    il.write_palette_css()
    post_dir = Path(__file__).resolve().parents[1]
    S_zh, spec_zh, title_zh, aria_zh = build("zh")
    il.ensure_font(S_zh.chars)
    il.splice(post_dir / "body.zh.html", "desk", il.figure_html(S_zh, spec_zh, title_zh, aria_zh, lang="zh-Hans"))
    en_path = post_dir / "body.en.html"
    if en_path.exists():
        S_en, spec_en, title_en, aria_en = build("en")
        il.splice(en_path, "desk", il.figure_html(S_en, spec_en, title_en, aria_en, lang="en"))
    print("desk: ok")
