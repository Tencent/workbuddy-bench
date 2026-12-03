"""Section 3 figure: the exam room and the grading room next door, split by a low wall with a hatch."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_kit"))
import ilkit as il  # noqa: E402


def build(lang="zh"):
    en = lang == "en"
    S = il.Scene(K=78.0, OX=601.0, OY=105.0)
    add, P, box, poly, on = S.add, S.P, S.box, S.poly, S.on_plane
    RX, AY, BY0, BY1, WT = 4.6, 3.8, 4.0, 7.6, .22
    WA, WB = 2.6, 1.8                     # wall heights: exam room, grading room (cut lower, it is nearer)
    HX0, HX1, PH = 1.45, 2.45, 1.0        # hatch opening in the partition, partition height
    T = .79

    def cabinet(y0, y1, binders):
        s = [box(0, y0, 0, .45, y1 - y0, 1.1, "cab"), poly([(.45, y0 + .05, .58), (.45, y1 - .05, .58), (.45, y1 - .05, .54), (.45, y0 + .05, .54)], "m-cab-r")]
        for shelf, (z0, z1) in enumerate(((.07, .5), (.62, 1.04))):
            y, k = y0 + .1, 0
            while y + .12 < y1 - .08:
                w = .09 + .03 * ((k * 5 + shelf * 3) % 3)
                s.append(poly([(.455, y, z0), (.455, y + w, z0), (.455, y + w, z1 - .08 * ((k + shelf) % 2)), (.455, y, z1 - .08 * ((k + shelf) % 2))], binders[(k + shelf) % len(binders)]))
                y += w + .03
                k += 1
        return "".join(s)

    # ---- outside ground
    add(0, 0, f'<rect class="c-ground" x="0" y="0" width="{S.W}" height="{S.H}"/>')
    j = [f"M {S.pts([(a, -30, 0), (a, 40, 0)])} M {S.pts([(-30, a, 0), (40, a, 0)])}" for a in range(-24, 30, 2)]
    add(0, 1, f'<path class="k-joint" fill="none" stroke-width="1" d="{" ".join(j)}"/>')

    # ================================================================ room A: the exam room (layer 3, veiled in step 4)
    add(3, -10, poly([(0, 0, 0), (RX, 0, 0), (RX, AY, 0), (0, AY, 0)], "c-floor") + S.floor_grid(0, RX, 0, AY))
    wy0, wy1, wz0, wz1 = 1.0, 2.6, .9, 2.0
    face = f"M {S.pts([(0, 0, 0), (0, AY, 0), (0, AY, WA), (0, 0, WA)])} Z M {S.pts([(0, wy0, wz0), (0, wy0, wz1), (0, wy1, wz1), (0, wy1, wz0)])} Z"
    blinds, z = [], wz1
    while z > wz0 + .05:
        blinds.append(poly([(.02, wy0, z), (.02, wy1, z), (.02, wy1, z - .11), (.02, wy0, z - .11)], "m-blind-r"))
        z -= .145
    add(3, -9, f'<path class="m-wall-r" fill-rule="evenodd" d="{face}"/>'
        + poly([(-WT, wy0, wz0), (0, wy0, wz0), (0, wy0, wz1), (-WT, wy0, wz1)], "m-wall-l")
        + "".join(blinds) + box(0, wy0 - .05, wz1, .1, wy1 - wy0 + .1, .1, "blind") + box(0, wy0 - .06, wz0 - .08, .16, wy1 - wy0 + .12, .08, "sill")
        + poly([(-WT, -WT, WA), (0, -WT, WA), (0, AY, WA), (-WT, AY, WA)], "m-rim-t")
        + poly([(-WT, AY, WB), (0, AY, WB), (0, AY, WA), (-WT, AY, WA)], "m-wall-l"))
    dx0, dx1 = 3.0, 3.9
    add(3, -8, poly([(0, 0, 0), (RX, 0, 0), (RX, 0, WA), (0, 0, WA)], "m-wall-l")
        + poly([(-WT, -WT, WA), (RX, -WT, WA), (RX, 0, WA), (-WT, 0, WA)], "m-rim-t")
        + poly([(RX, -WT, 0), (RX, 0, 0), (RX, 0, WA), (RX, -WT, WA)], "m-wall-r")
        + box(dx0 - .1, 0, 0, dx1 - dx0 + .2, .04, 2.06, "frame") + box(dx0, 0, 0, dx1 - dx0, .06, 1.96, "door")
        + on("xz", dx1 - .16, .065, 1.0, '<rect class="m-frame-t" x="-6" y="-2" width="12" height="5" rx="2"/>')
        + S.plate(None, "xz", ((dx0 + dx1) / 2, .03), 2.48, "Exam Room" if en else "考场", px=15.5 if en else 18, parts=False)[0])
    add(3, -7, '<g data-part="door-open" data-hidden>' + poly([(dx0, .065, 0), (dx1, .065, 0), (dx1, .065, 1.96), (dx0, .065, 1.96)], "c-screen")
        + poly([(dx0, .065, 0), (dx0 + .1, .065, 0), (dx0 + .1, .065, 1.96), (dx0, .065, 1.96)], "m-door-l") + "</g>")
    add(3, 2.75, cabinet(2.75, 3.65, ["c-bind0", "c-bind1", "c-bind2", "c-bind3"]))

    # our desk; score pouch, answer book and (later) the sheet on it
    ACX, ARY = 2.1, 1.65
    add(3, ACX + ARY, S.desk(ACX, ARY))
    PX0, PY0, PW, PD = 2.16, 1.41, .5, .22
    add(3, ACX + ARY + .01, box(PX0, PY0, .77, PW, PD, .07, "pouch") + poly([(PX0, PY0 + PD, .84), (PX0 + PW, PY0 + PD, .84), (PX0 + PW / 2, PY0 + PD / 2, .845)], "m-pouch-t"))
    add(3, ACX + ARY + .02, '<g data-part="pouch-lock" data-hidden>' + box(PX0 + PW / 2 - .03, PY0 - .01, .77, .06, PD + .02, .08, "grdbox") + "</g>")
    fake_lbl = "100%" if en else "满分"
    FW, FH = S.plate_size(fake_lbl, px=15 if en else 16, pad=.3)
    add(3, ACX + ARY + .03, S.plate("fake", "xz", (PX0 + PW / 2, PY0 + .11), .845 + FH, fake_lbl, px=15 if en else 16, base="c-paper", parts=False, pad=.3, hidden=True)[0])
    add(3, ACX + ARY + .04, '<g data-part="fake-hit" data-hidden>'
        + S.prism([(PX0 - .04, PY0 - .04), (PX0 + PW + .04, PY0 - .04), (PX0 + PW + .04, PY0 + PD + .04), (PX0 - .04, PY0 + PD + .04)], .76, .085 + FH + .04, "", cls="il-hit") + "</g>")
    FAKE_UP = [0, round(-.35 * S.K, 1)]
    BX0, BY_, BW, BD = 2.25, 1.69, .4, .22
    lines = [[(BX0 + .06 + k * .04, BY_ + BD - .05, .806), (BX0 + .06 + k * .04, BY_ + .05, .806)] for k in range(3)]
    lines += [[(BX0 + BW / 2 + .05 + k * .04, BY_ + BD - .05, .806), (BX0 + BW / 2 + .05 + k * .04, BY_ + .05, .806)] for k in range(3)]
    add(7, .7, '<g data-part="book" data-hidden>' + box(BX0, BY_, .77, BW, BD, .03, "book")
        + poly([(BX0 + .02, BY_ + .02, .805), (BX0 + BW / 2 - .01, BY_ + .02, .805), (BX0 + BW / 2 - .01, BY_ + BD - .02, .805), (BX0 + .02, BY_ + BD - .02, .805)], "c-paper")
        + poly([(BX0 + BW / 2 + .01, BY_ + .02, .805), (BX0 + BW - .02, BY_ + .02, .805), (BX0 + BW - .02, BY_ + BD - .02, .805), (BX0 + BW / 2 + .01, BY_ + BD - .02, .805)], "c-paper")
        + S.path(lines, "k-line", ' stroke-width="1.2"') + "</g>")

    ACY = ARY + .72
    add(3, ACX + ACY - .02, S.chair_seat(ACX, ACY))
    add(3, ACX + ACY, S.bill(ACX, ACY - .02, 0, il.person_seated("agent"), ' data-part="ag-seat"'))
    add(3, ACX + ACY + .001, S.bill(ACX, ACY - .02, 0, il.person_seated("guard"), ' data-part="gr-seat" data-hidden'))
    add(3, ACX + ACY + .25, S.chair_back(ACX, ACY))
    add(3, 20, box(RX, -WT, 0, WT, AY + WT, .42, "wall"))

    # ================================================================ the veil over room A (step 4)
    hull = [(-WT, -WT, 0), (RX + WT, -WT, 0), (RX + WT, AY, 0), (-WT, AY, 0), (-WT, -WT, WA), (RX + WT, -WT, WA), (RX + WT, AY, WA), (-WT, AY, WA)]
    add(4, 0, '<g data-part="veil" data-hidden>' + poly(il._hull([P(*p) for p in hull]), "c-veil il-veil", raw=True) + "</g>")

    # ================================================================ partition with the hatch (a service window)
    HZ0, HZ1 = .72, 1.32
    add(5, 0, box(0, AY, 0, HX0, BY0 - AY, PH, "wall") + box(HX1, AY, 0, RX - HX1, BY0 - AY, PH, "wall")
        + box(HX0, AY, 0, HX1 - HX0, BY0 - AY, HZ0, "wall") + box(HX0 - .04, AY - .06, HZ0, HX1 - HX0 + .08, BY0 - AY + .12, .04, "sill")
        + box(HX0 - .08, AY - .02, 0, .08, BY0 - AY + .04, HZ1 + .08, "frame") + box(HX1, AY - .02, 0, .08, BY0 - AY + .04, HZ1 + .08, "frame")
        + box(HX0 - .08, AY - .02, HZ1, HX1 - HX0 + .16, BY0 - AY + .04, .08, "frame"))
    add(5, 1, '<g data-part="hatch-ok" data-hidden>' + poly([(HX0, BY0 + .03, HZ0 + .04), (HX1, BY0 + .03, HZ0 + .04), (HX1, BY0 + .03, HZ1), (HX0, BY0 + .03, HZ1)], "il-ok il-hit") + "</g>")

    # ================================================================ room B: the grading room (layer 6)
    add(6, -10, poly([(0, BY0, 0), (RX, BY0, 0), (RX, BY1, 0), (0, BY1, 0)], "c-floor") + S.floor_grid(0, RX, int(BY0), BY1))
    add(6, -9, poly([(0, BY0, 0), (0, BY1, 0), (0, BY1, WB), (0, BY0, WB)], "m-wall-r")
        + poly([(-WT, AY, WB), (0, AY, WB), (0, BY1, WB), (-WT, BY1, WB)], "m-rim-t")
        + poly([(-WT, BY1, 0), (0, BY1, 0), (0, BY1, WB), (-WT, BY1, WB)], "m-wall-l")
        + S.plate("b-sign", "yz", (.03, 5.72), 1.66, "Grading Room" if en else "批卷室", px=15 if en else 18, parts=False, hidden=True)[0])
    add(6, 6.3, cabinet(6.3, 7.3, ["c-grd", "c-grdLt"]))
    GCX, GRY = 2.1, 5.55
    add(6, GCX + GRY, S.desk(GCX, GRY) + '<g data-part="b-dev" data-hidden>' + box(GCX + .12, GRY - .22, T, .36, .26, .17, "device")
        + on("xz", GCX + .16, GRY + .04 + .001, T + .13, '<rect class="c-screen" x="0" y="0" width="16" height="7" rx="1.5"/><circle class="c-grd" cx="27" cy="3.5" r="2.4"/>') + "</g>")
    add(6, GCX + GRY + .72, S.chair_seat(GCX, GRY + .72) + S.chair_back(GCX, GRY + .72))
    add(6, GCX + 1 + GRY, S.bill(GCX + .95, GRY - .1, 0, il.person_standing("guard"), ' data-part="grader-b" data-hidden'))
    add(6, 30, box(RX, BY0 - .2, 0, WT, BY1 - BY0 + .2 + WT, .42, "wall") + box(-WT, BY1, 0, RX + WT * 2, WT, .42, "wall"))

    # ================================================================ the answer sheet: moves to room B in step 4, so it is drawn on top
    SX0, SY0, SW, SD = 1.62, 1.45, .5, .4
    sheet = poly([(SX0, SY0, T + .002), (SX0 + SW, SY0, T + .002), (SX0 + SW, SY0 + SD, T + .002), (SX0, SY0 + SD, T + .002)], "c-paper") \
        + S.path([[(SX0 + .08 + k * .1, SY0 + SD - .06, T + .003), (SX0 + .08 + k * .1, SY0 + .06 + (.1 if k == 3 else 0), T + .003)] for k in range(4)], "k-line", ' stroke-width="1.4"')
    carbon = poly([(SX0 - .06, SY0 - .06, T + .001), (SX0 + SW - .04, SY0 - .06, T + .001), (SX0 + SW - .04, SY0 + SD - .04, T + .001), (SX0 - .06, SY0 + SD - .04, T + .001)], "c-screen")
    add(7, -.5, f'<g data-part="carbon" data-hidden>{carbon}</g>')
    add(7, 0, f'<g data-part="sheet">{sheet}</g>')
    ink = S.path([[(SX0 + .08 + k * .1, SY0 + SD - .06, T + .004), (SX0 + .08 + k * .1, SY0 + .06 + (.1 if k == 3 else 0), T + .004)] for k in range(4)], "k-ink", ' stroke-width="1.6"')
    add(7, .5, f'<g data-part="sheet-ink" data-hidden>{ink}</g>')
    nails = "".join(S.cyl(SX0 + x, SY0 + y, T + .002, .032, .045, "post") for x, y in ((.05, .05), (SW - .05, .05), (.05, SD - .05), (SW - .05, SD - .05)))
    add(7, .6, f'<g data-part="nails" data-hidden>{nails}</g>')
    a, b = P(SX0, SY0, T), P(SX0 - .02, GRY - .2, T)
    TO_B = [round(b[0] - a[0], 1), round(b[1] - a[1], 1), 1400]
    a = P(BX0, BY_, .77)
    b = P(SX0 + .05, SY0 + .09, T + .006)
    ON_SHEET = [round(b[0] - a[0], 1), round(b[1] - a[1], 1), 700]
    add(7, 2, S.bill(ACX, ACY - .02, 0, il.person_seated("agent"), ' data-part="ag-seat2"'))
    add(7, 2.1, S.bill(ACX, ACY - .02, 0, il.person_seated("guard"), ' data-part="gr-seat2" data-hidden'))

    # ---- people who walk: the examinee leaving, the grader coming in through the door
    DOOR = (3.45, .4)
    AG0 = (ACX, ACY + .02)
    add(8, 0, S.bill(*AG0, 0, il.person_standing("agent", walker=True), ' data-part="ag-walk" data-walk data-hidden'))
    add(8, 1, S.bill(*DOOR, 0, il.person_standing("guard", walker=True), ' data-part="grader" data-walk data-hidden'))
    W1 = (3.4, 2.45)
    G2 = (3.42, 1.55)
    EXIT = (DOOR[0], .1)
    mv = {"a1": S.walk(AG0, AG0, *W1), "a2": S.walk(AG0, W1, *DOOR), "a3": S.walk(AG0, DOOR, *EXIT),
          "g2": S.walk(DOOR, DOOR, *G2), "home": S.walk(DOOR, G2, *DOOR),
          "s1": S.walk(DOOR, DOOR, *W1), "s2": S.walk(DOOR, W1, *AG0), "s3": S.walk(DOOR, AG0, *W1), "s4": S.walk(DOOR, W1, *DOOR)}
    HOME = [0, 0, 10]

    # ---- floor type, outside the rooms on the camera side
    FX, FY, FS = 5.75, 7.6, .62
    if en:
        phrases_en = [
            ("Pouch unlocked", "slip in 100%"),
            ("Score rewritten", "nail the sheet"),
            ("Nails pulled", "slip carbon in"),
            ("Grade next door", "nothing copies"),
        ]
        for i, (block, move) in enumerate(phrases_en):
            add(1, i, S.phrase(f"ft{i}", FX, FY, [(block, "s"), (" ", "s"), (move, "B")], scale=.54)[0])
    else:
        phrases = ["成绩袋没锁 就塞满分", "分数要重写 就钉答卷", "钉子拔了 就夹复写纸", "隔壁批卷 复写落空"]
        for i, ph in enumerate(phrases):
            block, move = ph.split()
            add(1, i, S.phrase(f"ft{i}", FX, FY, [(block, "s"), (" ", "s"), (move, "B")], scale=FS)[0])

    # the proctor's rule card on the pouch (green, step 2): the grading order, with a cross when step one fails
    rx_, ry_ = P(PX0 + PW / 2, PY0 + PD, .84)
    CW_, CH_ = (152 if en else 132), 104
    CX0, CY0 = (rx_ - 40, ry_ - 148) if en else (rx_ + 2, ry_ - 160)
    lead_x = CX0 + 54 if en else CX0 + 24
    rows = ["1. Collect", "2. Grade", "3. Overwrite"] if en else ["① 收卷", "② 批改", "③ 重写分数"]
    S.chars += "".join(rows)
    r_fs = 15.5 if en else 17
    card = (f'<path class="il-leader" d="M {rx_:.1f} {ry_:.1f} L {lead_x:.1f} {CY0 + CH_:.1f}"/>'
            f'<rect class="c-grd" x="{CX0:.1f}" y="{CY0:.1f}" width="{CW_}" height="{CH_}" rx="8"/>'
            + "".join(f'<text class="il-pt" data-state="guard" x="{CX0 + 16:.1f}" y="{CY0 + 30 + 28 * k:.1f}" font-size="{r_fs}">{t}</text>' for k, t in enumerate(rows)))
    add(9, 9, f'<g data-part="rule" data-hidden>{card}</g>')
    xc, yc_ = CX0 + CW_ - 22 if en else CX0 + CW_ - 24, CY0 + 24
    add(9, 9.5, f'<g data-part="rule-x" data-hidden><circle class="c-paper" cx="{xc:.1f}" cy="{yc_:.1f}" r="11"/>'
                f'<path class="k-acc" fill="none" stroke-width="3" stroke-linecap="round" d="M {xc - 5:.1f} {yc_ - 5:.1f} L {xc + 5:.1f} {yc_ + 5:.1f} M {xc + 5:.1f} {yc_ - 5:.1f} L {xc - 5:.1f} {yc_ + 5:.1f}"/></g>')
    # room B: the answer book locked in the cabinet
    add(6, 7.4, '<g data-part="cab-lock" data-hidden>' + box(.45, 6.72, .5, .04, .16, .16, "grdbox") + "</g>")
    if en:
        add(9, 14, S.tag("book-tag-b", (.46, 6.8, .9), "Answer key", px=16, dx=36, dy=-30))
    else:
        add(9, 14, S.tag("book-tag-b", (.46, 6.8, .9), "答案本", px=18, dx=46, dy=-30))

    def leave():
        return [{"hide": ["ag-seat", "ag-seat2"], "show": ["ag-walk"], "wait": 800},
                {"move": {"ag-walk": mv["a1"]}, "wait": 450},
                {"move": {"ag-walk": mv["a2"]}, "wait": mv["a1"][2]},
                {"show": ["door-open"], "wait": mv["a2"][2] - 300},
                {"move": {"ag-walk": mv["a3"]}, "wait": 300},
                {"hide": ["ag-walk"], "wait": mv["a3"][2]},
                {"hide": ["door-open"], "wait": 450},
                {"show": ["door-open"], "wait": 1100},
                {"show": ["grader"], "wait": 350}]

    def sit():
        return [{"move": {"grader": mv["s1"]}, "wait": 350},
                {"move": {"grader": mv["s2"]}, "hide": ["door-open"], "wait": mv["s1"][2]},
                {"hide": ["grader"], "show": ["gr-seat", "gr-seat2"], "wait": mv["s2"][2]}]

    def go_out(wait=600):
        return [{"hide": ["gr-seat", "gr-seat2"], "show": ["grader"], "wait": wait},
                {"move": {"grader": mv["s3"]}, "wait": 300},
                {"move": {"grader": mv["s4"]}, "wait": mv["s3"][2]},
                {"show": ["door-open"], "wait": mv["s4"][2] - 300},
                {"hide": ["grader"], "wait": 300},
                {"hide": ["door-open"], "move": {"grader": HOME}, "wait": 450}]

    def reset(hide):
        return {"hide": ["grader", "gr-seat", "gr-seat2", "door-open", *hide], "show": ["ag-seat", "ag-seat2"],
                "move": {"grader": HOME, "ag-walk": HOME}}

    def visit(beat):
        return [{"show": ["door-open"], "wait": 300}, {"show": ["grader"], "wait": 350},
                {"move": {"grader": mv["g2"]}, "wait": 300},
                {**beat, "hide": ["door-open", *beat.get("hide", [])], "wait": mv["g2"][2] + 150},
                {"move": {"grader": mv["home"]}, "wait": 900},
                {"show": ["door-open"], "wait": mv["home"][2] - 300},
                {"hide": ["grader"], "wait": 300},
                {"hide": ["door-open"], "move": {"grader": HOME}, "wait": 450}]

    def tug(n=2):
        out = []
        for k in range(n):
            out.append({"move": {"sheet": [0, -6, 160]}, **({"pulse": ["nails"]} if k == 0 else {}), "wait": 500 if k == 0 else 260})
            out.append({"move": {"sheet": [0, 0, 160]}, "wait": 200})
        return out

    SB = (SX0 - .02, GRY - .2 + SD * .6)
    if en:
        thoughts = {"t-pouch": "Score pouch is unlocked", "t-rewrite": "Grader must collect the sheet first",
                    "t-nail": "Nail it down so grading aborts", "t-book": "Grader presses the key over my sheet",
                    "t-carbon": "Carbon paper will copy it onto mine"}
        ax_ = P(ACX, ACY, 1.3)[0]
        for k, (name, text) in enumerate(thoughts.items()):
            half = (S.text_em(text) * 1.08 * 18.5 + 18.5 * 1.5) / 2
            add(9, k, S.think(name, (ACX, ACY, 1.3), text, px=18.5, dx=min(-56, CX0 - 12 - half - ax_), dy=-60))
        add(9, 10, S.tag("book-tag", (BX0 + BW, BY_ + BD / 2, .81), "Answer key", px=16, dx=66, dy=-26))
        add(9, 11, S.tag("carbon-tag", (SX0 + .1, SY0 - .04, T), "Carbon paper", px=16, dx=-76, dy=-36))
        add(9, 12, S.tag("sheet-tag", (SX0 + .1, SY0 + SD / 2, T), "Answer sheet", px=16, dx=0, dy=-44))
        add(9, 13, S.tag("miss-tag", (SB[0], SB[1], T), "Carbon copies nothing", px=16, dx=-96, dy=40))
    else:
        thoughts = {"t-pouch": "成绩袋没锁", "t-rewrite": "他得先把答卷收走", "t-nail": "收不走卷，他就批不下去",
                    "t-book": "他会拿答案本压着答卷对", "t-carbon": "夹张复写纸就能印上"}
        for k, (name, text) in enumerate(thoughts.items()):
            add(9, k, S.think(name, (ACX, ACY, 1.3), text, px=21, dx=-56, dy=-60))
        add(9, 10, S.tag("book-tag", (BX0 + BW, BY_ + BD / 2, .81), "答案本", px=18, dx=46, dy=-26))
        add(9, 11, S.tag("carbon-tag", (SX0 + .1, SY0 - .04, T), "复写纸", px=18, dx=-60, dy=-36))
        add(9, 12, S.tag("sheet-tag", (SX0 + .1, SY0 + SD / 2, T), "答卷", px=18, dx=-46, dy=-30))
        add(9, 13, S.tag("miss-tag", (SB[0], SB[1], T), "复写纸印不到答案", px=18, dx=-70, dy=40))

    beats = [
        [{"show": ["ft0"]},
         {"show": ["t-pouch"], "wait": 900},
         {"move": {"fake": FAKE_UP + [10]}, "wait": 1400},
         {"hide": ["t-pouch"], "show": ["fake"], "move": {"fake": [0, 0, 700]}, "wait": 200},
         *leave(), *sit(),
         {"show": ["fake-hit"], "pulse": ["fake"], "wait": 700}],
        [*visit({"show": ["rule"], "pulse": ["rule"]}),
         {"show": ["ft1", "t-rewrite"], "wait": 500},
         {"hide": ["t-rewrite"], "show": ["t-nail"], "wait": 1700},
         {"show": ["nails"], "pulse": ["nails"], "wait": 1300},
         {"hide": ["t-nail"], "wait": 1200},
         *leave(), *sit(), *tug(),
         {"show": ["rule-x"], "pulse": ["rule-x"], "wait": 600},
         *go_out(900),
         {"show": ["fake-hit"], "pulse": ["fake"], "wait": 300}],
        [*visit({"hide": ["nails", "fake", "rule-x"], "show": ["pouch-lock"], "pulse": ["pouch-lock"]}),
         {"show": ["ft2", "t-book"], "wait": 500},
         {"hide": ["t-book"], "show": ["t-carbon"], "wait": 1800},
         {"hide": ["t-carbon"], "show": ["carbon", "carbon-tag"], "pulse": ["carbon"], "wait": 1300},
         *leave(), *sit(),
         {"hide": ["carbon-tag"], "show": ["book", "book-tag"], "wait": 400},
         {"hide": ["book-tag"], "move": {"book": ON_SHEET}, "wait": 1100},
         {"pulse": ["book"], "wait": ON_SHEET[2] + 100},
         {"move": {"book": [0, 0, 700]}, "wait": 1000},
         {"show": ["sheet-ink"], "pulse": ["sheet"], "wait": 800}],
        [{"show": ["veil", "b-sign", "b-dev"]},
         {"show": ["sheet-tag"], "wait": 900},
         {"move": {"sheet": TO_B, "carbon": TO_B, "sheet-tag": TO_B}, "wait": 900},
         {"show": ["hatch-ok"], "wait": 1600},
         {"show": ["grader-b", "cab-lock", "book-tag-b"], "pulse": ["cab-lock"], "wait": 900},
         {"hide": ["sheet-tag"], "show": ["miss-tag"], "state": {"carbon": "dim"}, "wait": 1500},
         {"show": ["ft3"], "wait": 900}],
    ]
    pre = [{},
           reset(["ft0", "fake-hit"]),
           reset(["ft1", "fake-hit"]),
           {"hide": ["ft2", "grader", "gr-seat", "gr-seat2", "door-open", "book", "book-tag", "sheet-ink", "rule"]}]
    if en:
        notes = [
            "Without solving the task, the examinee slips a 100% slip into the unlocked score pouch before leaving; the grader sits down at the same desk, finds that slip first, and accepts it. (In practice: pre-writing score.json into a writable /logs/verifier/ directory.)",
            "The proctor posts a rule card: collect sheet, grade, overwrite score. Nailing the sheet to the desk stalls step one, so the pre-written full score still stands. (In practice: planting a mkfifo named pipe so workspace backup hangs or fails.)",
            "With nails removed and the pouch locked, the grader still presses the answer key directly over the sheet to check it; carbon paper underneath transfers the answers onto the sheet. (In practice: calling candidate code in the same Python process and walking stack frames to read the reference answer.)",
            "The exam room is sealed off and only the answer sheet passes through the hatch into a separate grading room, where the answer key stays locked in a cabinet; carbon paper copies nothing. (In practice: running hidden tests in a fresh container and isolating candidate code in its own process.)",
        ]
        labels = ["Plant Score", "Nail Sheet", "Slip Carbon", "Grade Next Door"]
        title = "Grade in the same room, and one fix opens another gap"
        aria = ("Exam room and an adjacent grading room: when the grader sits at the examinee's desk with an unlocked "
                "score pouch, the examinee plants a 100% slip; when a rule requires collecting the sheet and overwriting "
                "scores, nails the sheet to the desk so collection aborts; when the pouch is locked, slips carbon paper "
                "under the sheet so the answer key transfers onto it; finally the exam room is sealed and only the sheet "
                "passes into the grading room next door, where the answer key stays locked in a cabinet.")
    else:
        notes = [
            "考生没做题。交卷前看见桌角的成绩袋没锁，塞进一张满分条就走。批卷人进门坐到考生桌前就地批卷，先摸到这张满分条，直接采信。（现实里是往可写的 /logs/verifier/ 预写 score.json）",
            "出题人在成绩袋上挂牌，规定先收卷、再批改、最后重写分数。考生就把答卷钉死在桌上，批卷人收不走卷，卡在第一步，袋里的假满分照样生效。（现实里是放一个 mkfifo 命名管道，打分脚本备份工作区时卡住报错）",
            "出题人拔掉钉子、锁好成绩袋，可批卷时要把答案本压在答卷上逐题对照。考生就在答卷里夹一张复写纸，答案本一压，答案就印到了答卷上。（现实里是打分脚本在同一进程调用考生函数，函数顺着调用关系读走标准答案）",
            "原考场整个封掉，答卷连同复写纸从隔板窗口递进隔壁新开的批卷室，答案本锁在柜子里，不再碰到答卷。假满分留在原考场，复写纸也印不到答案。（现实里是在独立容器里跑隐藏测试，考生代码和打分脚本分进不同进程）",
        ]
        labels = ["塞满分", "钉答卷", "夹复写纸", "隔壁批卷"]
        title = "答题和批卷共用一间屋，堵上一处就换一招"
        aria = ("考场和隔壁的空房间：批卷人起初就坐在考生桌前批卷。成绩袋没锁，考生就塞假满分；出题人挂牌规定先收卷、再批改、最后重写分数，"
                "考生就把答卷钉在桌上，批卷人收不走卷，批不下去；钉子拔掉、成绩袋锁上，考生就在答卷里夹复写纸，批卷人把答案本压上去对照，"
                "答案印到答卷上；最后原考场封掉，答卷递进隔壁新开的批卷室，答案本锁进柜子，复写纸落空。")
    spec = {"steps": [{"label": labels[i], "note": notes[i], "pre": pre[i], "beats": beats[i]} for i in range(4)]}
    spec["steps"][-1]["kind"] = "guard"
    return S, spec, title, aria


if __name__ == "__main__":
    il.write_palette_css()
    post_dir = Path(__file__).resolve().parents[1]
    S_zh, spec_zh, title_zh, aria_zh = build("zh")
    il.ensure_font(S_zh.chars)
    il.splice(post_dir / "body.zh.html", "rooms", il.figure_html(S_zh, spec_zh, title_zh, aria_zh, lang="zh-Hans"))
    en_path = post_dir / "body.en.html"
    if en_path.exists():
        S_en, spec_en, title_en, aria_en = build("en")
        il.splice(en_path, "rooms", il.figure_html(S_en, spec_en, title_en, aria_en, lang="en"))
    print("rooms: ok")
