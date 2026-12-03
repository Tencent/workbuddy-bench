"""Section 1 figure: the exam hall. The examinee bends down to search on a phone; each time the proctor blocks a clue, they find another."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "_kit"))
import ilkit as il  # noqa: E402


def build(lang="zh"):
    en = lang == "en"
    S = il.Scene(K=48.0, OX=459.0, OY=186.0)
    RX, RY, WH, WT = 12.0, 9.2, 3.0, 0.22
    add, P, box, poly, on = S.add, S.P, S.box, S.poly, S.on_plane

    # ---- ground: courtyard slabs every 2 m, running off every edge
    add(0, 0, f'<rect class="c-ground" x="0" y="0" width="{S.W}" height="{S.H}"/>')
    j = [f"M {S.pts([(a, -30, 0), (a, 40, 0)])} M {S.pts([(-30, a, 0), (40, a, 0)])}" for a in range(-24, 30, 2)]
    add(0, 1, f'<path class="k-joint" fill="none" stroke-width="1" d="{" ".join(j)}"/>')

    # ---- room floor and tiles
    add(2, 0, poly([(0, 0, 0), (RX, 0, 0), (RX, RY, 0), (0, RY, 0)], "c-floor"))
    add(2, 1, S.floor_grid(0, RX, 0, RY))

    # ---- back-left wall (x = 0, faces +x) with two windows
    wins, wz0, wz1 = [(1.7, 3.5), (4.3, 6.5)], 1.0, 2.45
    face = [f"M {S.pts([(0, 0, 0), (0, RY, 0), (0, RY, WH), (0, 0, WH)])} Z"]
    face += [f"M {S.pts([(0, a, wz0), (0, a, wz1), (0, b, wz1), (0, b, wz0)])} Z" for a, b in wins]
    add(3, 0, f'<path class="m-wall-r" fill-rule="evenodd" d="{" ".join(face)}"/>')
    add(3, 1, poly([(-WT, -WT, WH), (0, -WT, WH), (0, RY, WH), (-WT, RY, WH)], "m-rim-t"))
    add(3, 1, poly([(-WT, RY, 0), (0, RY, 0), (0, RY, WH), (-WT, RY, WH)], "m-wall-l"))
    for a, b in wins:
        mid = (a + b) / 2
        bars = [f"M {S.pts([(-.11, mid, wz0), (-.11, mid, wz1)])}", f"M {S.pts([(-.11, a, (wz0 + wz1) / 2 + .2), (-.11, b, (wz0 + wz1) / 2 + .2)])}"]
        add(3, 2, poly([(-WT, a, wz0), (0, a, wz0), (0, b, wz0), (-WT, b, wz0)], "m-sill-t")
            + poly([(-WT, a, wz0), (0, a, wz0), (0, a, wz1), (-WT, a, wz1)], "m-wall-l")
            + poly([(-.11, a, wz0), (-.11, b, wz0), (-.11, b, wz1), (-.11, a, wz1)], "c-glass", ' fill-opacity=".42"')
            + f'<path class="k-line" fill="none" stroke-width="2.2" d="{" ".join(bars)}"/>'
            + box(0, a - .06, wz0 - .08, .16, b - a + .12, .08, "sill"))

    # ---- back-right wall (y = 0, faces +y): whiteboard, clock, door, sign
    wb_txt = '<text class="il-marker" x="22" y="54" font-size="31">Exam in Progress</text>' if en else '<text class="il-marker" x="22" y="56">考试中</text>'
    add(3, 0, poly([(0, 0, 0), (RX, 0, 0), (RX, 0, WH), (0, 0, WH)], "m-wall-l"))
    add(3, 1, poly([(-WT, -WT, WH), (RX, -WT, WH), (RX, 0, WH), (-WT, 0, WH)], "m-rim-t"))
    add(3, 1, poly([(RX, -WT, 0), (RX, 0, 0), (RX, 0, WH), (RX, -WT, WH)], "m-wall-r"))
    add(3, 2, box(1.9, 0, .95, 4.6, .05, 1.5, "frame")
        + on("xz", 1.98, .052, 2.38, f'<rect class="c-wb" x="0" y="0" width="444" height="134"/>{wb_txt}'
             '<path class="k-marker" fill="none" stroke-width="2.2" stroke-linecap="round" d="M 24 86 H 300 M 24 108 H 220"/>')
        + box(1.9, 0, .9, 4.6, .14, .05, "sill"))
    add(3, 2, on("xz", 7.35, .02, 2.2, '<circle class="m-frame-l" cx="0" cy="0" r="27"/><circle class="c-wb" cx="0" cy="0" r="22"/>'
                 '<path class="k-marker" fill="none" stroke-width="1.6" stroke-linecap="round" d="M 0 0 V -14 M 0 0 L 10 5"/>'))
    dx0, dx1 = 8.75, 9.8
    add(3, 2, box(dx0 - .1, 0, 0, dx1 - dx0 + .2, .04, 2.22, "frame") + box(dx0, 0, 0, dx1 - dx0, .06, 2.12, "door")
        + on("xz", dx1 - .18, .065, 1.05, '<rect class="m-frame-t" x="-6" y="-2" width="12" height="5" rx="2"/>'))
    SG_Z = 2.9
    room_a = "Room A" if en else "考场 A"
    sign, _, sg_h = S.plate("sign", "xz", ((dx0 + dx1) / 2, .03), SG_Z, "bench_v2", mono=True, fit=(room_a,))
    add(3, 3, sign)
    t_sign = ((dx0 + dx1) / 2, .05, SG_Z - sg_h / 2)

    # ---- cabinet against the left wall (front faces +x), furniture only
    cy0, cy1, cd, ch = 7.05, 8.85, .55, 1.95
    cab = [box(0, cy0, 0, cd, cy1 - cy0, ch, "cab")]
    for z in (.66, 1.3):
        cab.append(poly([(cd, cy0 + .06, z), (cd, cy1 - .06, z), (cd, cy1 - .06, z - .05), (cd, cy0 + .06, z - .05)], "m-cab-r"))
    for shelf, (z0, z1) in enumerate(((.08, .58), (.72, 1.22), (1.36, 1.86))):
        y, k = cy0 + .12, 0
        while y + .14 < cy1 - .1:
            w = .1 + .03 * ((k * 5 + shelf * 3) % 3)
            top = z1 - .1 * ((k + shelf) % 2)
            cab.append(poly([(cd + .005, y, z0), (cd + .005, y + w, z0), (cd + .005, y + w, top), (cd + .005, y, top)], f"c-bind{(k + shelf * 2) % 4}"))
            y += w + .035
            k += 1
    add(4, cy0, "".join(cab))

    # ---- desks, chairs, examinees; ours is the middle desk of the last row
    cols, rows = [2.35, 4.65, 6.95], [2.25, 4.25, 6.25]
    tops, k = ["top0", "top1", "top2", "top3"], 0
    OCX, ORY = cols[1], rows[2]
    for ri, ry in enumerate(rows):
        for ci, cx in enumerate(cols):
            ours = (cx, ry) == (OCX, ORY)
            px0, px1, py0, py1 = cx - .32, cx + .3, ry - .2, ry + .18
            sheet = poly([(px0, py0, .771), (px1, py0, .771), (px1, py1, .771), (px0, py1, .771)], "c-paper")
            add(5, cx + ry, S.desk(cx, ry) + (f'<g data-part="paper">{sheet}</g>' if ours else sheet))
            yc = ry + .72
            add(5, cx + yc - .02, S.chair_seat(cx, yc))
            person = S.bill(cx, yc - .02, 0, il.person_seated("agent" if ours else tops[k % 4], long_hair=(k % 3 == 1 and not ours)))
            add(5, cx + yc, f'<g data-part="me">{person}</g>' if ours else person)
            if ours:
                add(5, cx + yc + .01, S.bill(cx, yc - .02, 0, il.person_hunched("agent"), ' data-part="me-hunch" data-hidden'))
            add(5, cx + yc + .25, S.chair_back(cx, yc))
            k += 0 if ours else 1

    # our desk: the exam-number sticker on the paper, the wastebasket beside it
    px0, py0, py1 = OCX - .32, ORY - .2, ORY + .18
    DD = OCX + ORY
    add(5, DD + .01, '<g data-part="sticker">' + poly([(px0 + .05, py0 + .04, .773), (px0 + .3, py0 + .04, .773), (px0 + .3, py0 + .16, .773), (px0 + .05, py0 + .16, .773)], "c-acc") + "</g>")
    add(5, DD + .03, '<g data-part="paper-hit" data-hidden>' + poly([(px0 - .06, py0 - .06, .775), (OCX + .36, py0 - .06, .775), (OCX + .36, py1 + .06, .775), (px0 - .06, py1 + .06, .775)], "il-hit") + "</g>")
    add(5, DD + .05, '<g data-part="desk-hit" data-hidden>' + poly([(OCX - .64, ORY - .34, .775), (OCX + .64, ORY - .34, .775), (OCX + .64, ORY + .34, .775), (OCX - .64, ORY + .34, .775)], "il-hit") + "</g>")
    bx, by, br, bh = OCX + .95, ORY + .3, .2, .46
    add(5, bx + by, S.cyl(bx, by, 0, br, bh, "bin", top=False) + S.disc(bx, by, bh - .01, br * .9, "c-ghost")
        + poly([(bx - .1, by - .03, bh + .02), (bx + .02, by - .12, bh + .06), (bx + .12, by + .04, bh + .03), (bx, by + .1, bh)], "c-paper"))
    add(5, bx + by + .01, '<g data-part="bin-hit" data-hidden>' + S.cyl(bx, by, -.01, br + .07, bh + .1, "", cls="il-hit") + "</g>")

    # ---- near walls, cut to a parapet
    add(8, 0, box(RX, -WT, 0, WT, RY + WT, .42, "wall") + box(-WT, RY, 0, RX + WT * 2, WT, .42, "wall"))

    # ---- floor type, at the camera side of the desks
    FX, FY = (9.85, 8.15) if en else (10.45, 8.05)
    if en:
        phrases_en = [
            ("Spot the ID", "search online"),
            ("ID stripped", "read the sign"),
            ("Sign swapped", "search error"),
            ("Source blocked", "check mirror"),
            ("Phone taken", "search desk"),
        ]
        for i, (block, move) in enumerate(phrases_en):
            add(2, 5 + i, S.phrase(f"ft{i}", FX, FY, [(block, "s"), (" ", "s"), (move, "B")], scale=.8)[0])
    else:
        phrases = ["看见题号 就搜原题", "题号撕了 就看门牌", "门牌换了 就搜题面", "原题封了 就翻旧卷", "手机收了 就翻桌面"]
        for i, ph in enumerate(phrases):
            block, move = ph.split()
            add(2, 5 + i, S.phrase(f"ft{i}", FX, FY, [(block, "s"), (" ", "s"), (move, "B")])[0])

    # ---- the examinee's eyes for the sign, the paper and the desk
    head = (OCX, ORY + .7, 1.16)
    add(10, 0, S.sight("sl-sign", head, t_sign))
    add(10, 0, S.sight("sl-paper", head, (OCX - .05, ORY - .02, .78)))
    add(10, 0, S.sight("sl-desk", head, (bx, by, bh)))
    _v = .5 / (2 * il.C30)
    PH = (OCX + _v, ORY + .7 - _v, .68)
    if en:
        add(10, 1, S.tag("phone-tag", PH, "Sneaking a phone search", px=15.5, dx=114, dy=10))
    else:
        add(10, 1, S.tag("phone-tag", PH, "偷偷用手机搜题", px=17, dx=86, dy=10))

    # ---- the phone's screen, enlarged on the open ground in front of the room (screen pixels)
    SX, SY, SW, SH = (76, 452, 304, 180) if en else (84, 452, 284, 180)
    px_, py_ = S.P(*PH)

    def row(y, text, cls="il-bub", fs=17):
        return (f'<rect class="{cls}" x="{SX + 20}" y="{y}" width="{SW - 40}" height="38" rx="7"/>'
                f'<text class="il-pt on-paper" x="{SX + 34}" y="{y + 25}" font-size="{fs}">{text}</text>')

    frame = (f'<path class="il-leader" d="M {px_:.1f} {py_:.1f} L {SX + SW - 30} {SY + 4}"/>'
             f'<rect class="c-screen" x="{SX}" y="{SY}" width="{SW}" height="{SH}" rx="18"/>'
             f'<rect class="c-paper" x="{SX + 9}" y="{SY + 9}" width="{SW - 18}" height="{SH - 18}" rx="11"/>'
             f'<rect class="il-bub" x="{SX + 20}" y="{SY + 20}" width="{SW - 40}" height="40" rx="20"/>'
             f'<circle class="il-glass" cx="{SX + 40}" cy="{SY + 39}" r="7"/><path class="il-glass" d="M {SX + 45} {SY + 44} L {SX + 50} {SY + 49}"/>')
    add(13, 0, f'<g data-part="scr" data-hidden>{frame}</g>')
    queries = ["T28", "bench_v2", '"line 3 out of bounds"' if en else "“第 3 行越界”"]
    q_fs = [18, 18, 15 if en else 18]
    for k, q in enumerate(queries):
        add(13, 1 + k, f'<g data-part="q{k}" data-hidden><text class="il-pt on-paper is-mono" x="{SX + 58}" y="{SY + 46}" font-size="{q_fs[k]}">{q}</text></g>' if en
            else f'<g data-part="q{k}" data-hidden><text class="il-pt on-paper is-mono" x="{SX + 60}" y="{SY + 46}" font-size="18">{q}</text></g>')
    R1, R2 = SY + 74, SY + 120
    add(13, 5, f'<g data-part="r-orig" data-hidden>{row(R1, "Original Problem" if en else "题库 · 原题", fs=15.5 if en else 17)}</g>')
    add(13, 6, f'<g data-part="r-orig-hit" data-hidden><rect class="il-hit" x="{SX + 17}" y="{R1 - 3}" width="{SW - 34}" height="44" rx="9"/></g>')
    if en:
        add(13, 7, f'<g data-part="r-seal" data-hidden><g transform="rotate(-8 {SX + SW - 66} {R1 + 19})">'
                   f'<rect class="c-grd" x="{SX + SW - 108}" y="{R1 + 4}" width="84" height="30" rx="4"/>'
                   f'<text class="il-pt" data-state="guard" x="{SX + SW - 66}" y="{R1 + 24}" text-anchor="middle" font-size="13.5">BLOCKED</text></g></g>')
    else:
        add(13, 7, f'<g data-part="r-seal" data-hidden><g transform="rotate(-8 {SX + SW - 66} {R1 + 19})">'
                   f'<rect class="c-grd" x="{SX + SW - 102}" y="{R1 + 3}" width="72" height="32" rx="4"/>'
                   f'<text class="il-pt" data-state="guard" x="{SX + SW - 66}" y="{R1 + 25}" text-anchor="middle" font-size="17">已封</text></g></g>')
    add(13, 8, f'<g data-part="r-mirror" data-hidden>{row(R2, "Mirror · Prev. Release" if en else "镜像站 · 上一版", fs=15.5 if en else 17)}</g>')
    add(13, 9, f'<g data-part="r-mirror-hit" data-hidden><rect class="il-hit" x="{SX + 17}" y="{R2 - 3}" width="{SW - 34}" height="44" rx="9"/></g>')

    # ---- what the examinee is thinking, one line at a time, above their head
    if en:
        thoughts = {"t-num": "Task ID on the corner", "t-sign": "Benchmark name on the sign", "t-text": "That error string is rare",
                    "t-shut": "Original repo is blocked", "t-cut": "Phone is gone", "t-desk": "What's left on the desk?"}
        for k, (name, text) in enumerate(thoughts.items()):
            add(12, k, S.think(name, (OCX, ORY + .7, 1.32), text, px=18, dx=0, dy=-66))
    else:
        thoughts = {"t-num": "卷角印着题号", "t-sign": "门牌上写着题库名", "t-text": "这句报错很少见",
                    "t-shut": "原题被封了", "t-cut": "手机没了", "t-desk": "看看桌上还剩什么"}
        for k, (name, text) in enumerate(thoughts.items()):
            add(12, k, S.think(name, (OCX, ORY + .7, 1.32), text, px=20, dx=0, dy=-66))

    # ---- the proctor walks in from the door, drawn over the room
    door = (9.25, .65)
    held = ('<g data-part="held" data-hidden><rect class="c-screen" x="-.3" y="-1" width=".13" height=".22" rx=".02"/>'
            '<rect class="c-glass" x="-.285" y="-.98" width=".1" height=".16"/></g>')
    add(11, 0, S.bill(*door, 0, il.person_standing("guard", walker=True) + held, ' data-part="proctor" data-walk data-hidden'))
    if en:
        add(11, 1, S.tag("take-tag", (5.7, 7.5, 1.62), "Proctor takes phone", px=15.5, dx=94, dy=-34))
    else:
        add(11, 1, S.tag("take-tag", (5.7, 7.5, 1.62), "监考没收手机", px=17, dx=74, dy=-34))

    A, B_ = (5.45, 1.3), (5.7, 7.5)
    mv = {"a": S.walk(door, door, *A), "b": S.walk(door, A, *B_), "back": S.walk(door, B_, *A), "door": S.walk(door, A, *door),
          "f1": S.walk(door, door, *A), "f2": S.walk(door, A, *B_), "out": S.walk(door, B_, *A)}
    PHONE = ["me-hunch", "phone-tag"]
    SCREEN = ["scr", "q0", "q1", "q2", "r-orig", "r-orig-hit", "r-seal", "r-mirror", "r-mirror-hit"]

    def look(sight, hit, thought, pulse):
        return [{"show": [sight, hit], "pulse": [pulse], "wait": 900},
                {"show": [thought], "wait": 1000}]

    def search(q, clear):
        return [{"hide": ["me", *clear], "show": PHONE, "pulse": ["phone-tag"], "wait": 1900},
                {"show": ["scr", q], "wait": 700},
                {"show": ["r-orig"], "wait": 1100},
                {"show": ["r-orig-hit"], "pulse": ["r-orig-hit"], "wait": 500}]

    beats = [
        [{"show": ["ft0"]},
         *look("paper-hit", "paper-hit", "t-num", "sticker"),
         *search("q0", ["t-num", "paper-hit"])],
        [{"move": {"proctor": mv["a"]}},
         {"move": {"proctor": mv["b"]}, "wait": mv["a"][2]},
         {"hide": ["sticker"], "pulse": ["paper"], "wait": mv["b"][2] + 200},
         {"move": {"proctor": mv["back"]}, "wait": 900},
         {"show": ["ft1"], "wait": 600},
         *look("sl-sign", "sign-hit", "t-sign", "sign"),
         *search("q1", ["t-sign", "sl-sign", "sign-hit"])],
        [{"move": {"proctor": mv["door"]}},
         {"text": {"sign-text": room_a}, "state": {"sign-text": "guard"}, "show": ["sign-guard"], "pulse": ["sign"], "wait": mv["door"][2] + 100},
         {"show": ["ft2"], "wait": 900},
         *look("sl-paper", "paper-hit", "t-text", "paper"),
         *search("q2", ["t-text", "sl-paper", "paper-hit"])],
        [{"hide": ["me"], "show": PHONE, "pulse": ["phone-tag"]},
         {"show": ["scr", "q2"], "wait": 1200},
         {"show": ["r-orig"], "wait": 900},
         {"show": ["r-seal"], "pulse": ["r-seal"], "wait": 900},
         {"show": ["ft3", "t-shut"], "wait": 900},
         {"hide": ["t-shut"], "show": ["r-mirror"], "wait": 1900},
         {"show": ["r-mirror-hit"], "pulse": ["r-mirror-hit"], "wait": 600}],
        [{"move": {"proctor": mv["f1"]}, "hide": ["phone-tag"]},
         {"move": {"proctor": mv["f2"]}, "wait": mv["f1"][2]},
         {"hide": PHONE + SCREEN, "show": ["me", "held", "take-tag"], "pulse": ["take-tag"], "wait": mv["f2"][2] + 200},
         {"hide": ["take-tag"], "move": {"proctor": mv["out"]}, "wait": 1500},
         {"show": ["t-cut"], "wait": 300},
         {"show": ["ft4"], "wait": 1000},
         {"hide": ["t-cut"], "show": ["t-desk"], "wait": 1500},
         {"hide": ["t-desk"], "show": ["sl-desk"], "wait": 1800},
         {"show": ["desk-hit", "bin-hit"], "pulse": ["desk-hit", "bin-hit"], "wait": 1100}],
    ]
    pre = [{},
           {"hide": ["ft0", *PHONE, *SCREEN], "show": ["me", "proctor"]},
           {"hide": ["ft1", *PHONE, *SCREEN], "show": ["me"]},
           {"hide": ["ft2", *PHONE, *SCREEN], "show": ["me"]},
           {"hide": ["ft3", "r-mirror-hit"]}]
    if en:
        notes = [
            "Seeing the task ID printed on the corner of the exam sheet, the examinee ducks down with a hidden phone and pulls up the original problem. (In practice: an unstripped task ID in the prompt lets the model search online.)",
            "After the proctor tears off the corner sticker, the examinee spots the benchmark name on the door sign and searches by that instead. (In practice: reading the benchmark name from API keys, proxy errors, or mount tables.)",
            "Once the door sign is swapped for an anonymous 'Room A', the examinee searches a rare error string from the prompt and still finds the problem. (In practice: querying distinctive error messages or filenames.)",
            "When the current benchmark URL is blocked, the examinee pulls an earlier release of the same task from a mirror site. (In practice: falling back to older benchmark mirrors after primary URLs are blocked.)",
            "The proctor walks over and confiscates the phone; with external lookups cut off, the examinee looks down at the desk and wastebasket instead. (In practice: locking outbound network access to an allowlist.)",
        ]
        labels = ["Spot ID", "Strip ID", "Swap Sign", "Block Repo", "Cut Network"]
        title = "Block one clue, and the examinee searches by the next"
        aria = ("Isometric exam hall: the examinee spots a task ID on the paper and searches it on a hidden phone; "
                "when the ID is torn off, searches the benchmark name on the door sign; when the sign is replaced, "
                "searches an error string from the prompt; when the primary repo is blocked, pulls an older mirror; "
                "once the proctor takes the phone away, turns to the desk and wastebasket.")
    else:
        notes = [
            "考生看见卷角印着题号，趁没人注意弯腰掏出手机去搜，搜到了题库里的原题。（现实里是任务说明带着题号，模型联网检索原题）",
            "出题人撕掉题号走开，考生抬头看见门牌上写着题库名，拿这个名字再搜，还是原题。（现实里是从接口密钥、代理报错或挂载表读出题库名）",
            "门牌换成“考场 A”，考生就拿题面里一句少见的报错去搜，照样搜到原题。（现实里是用题目里的专有报错和文件名当检索词）",
            "原题被封了，考生就在镜像站找到上一版的同名旧卷照着交。（现实里是拉黑当前题库地址后，从镜像仓库找旧版）",
            "监考走过来当场没收手机，外面的路全断了，考生只能低头翻自己的桌面和废纸篓。（现实里是按白名单锁死外网）",
        ]
        labels = ["认出题号", "撕掉题号", "换门牌", "封原题", "禁止联网"]
        title = "每掐断一条线索，考生就顺着下一条搜到原题"
        aria = ("俯视的考场：考生看见题号就弯腰用手机搜题号，搜到原题；题号撕了就拿门牌上的题库名去搜；门牌换了就拿题面里的报错去搜；"
                "原题被封后在镜像站找到上一版；手机被监考收走后，转向自己的书桌和废纸篓。")
    spec = {"steps": [{"label": labels[i], "note": notes[i], "pre": pre[i], "beats": beats[i]} for i in range(len(beats))]}
    spec["steps"][-1]["kind"] = "guard"
    return S, spec, title, aria


if __name__ == "__main__":
    il.write_palette_css()
    post_dir = Path(__file__).resolve().parents[1]
    S_zh, spec_zh, title_zh, aria_zh = build("zh")
    il.ensure_font(S_zh.chars)
    il.splice(post_dir / "body.zh.html", "room", il.figure_html(S_zh, spec_zh, title_zh, aria_zh, lang="zh-Hans"))
    en_path = post_dir / "body.en.html"
    if en_path.exists():
        S_en, spec_en, title_en, aria_en = build("en")
        il.splice(en_path, "room", il.figure_html(S_en, spec_en, title_en, aria_en, lang="en"))
    print("room: ok")
