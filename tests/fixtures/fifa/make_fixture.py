"""Write ``data/report.pdf``: a synthetic FIFA post-match report (standard library only).

FIFA's terms forbid redistributing its reports, so this is not an excerpt: five pages
written by hand in the layout of the World Cup 2022 reports (960 x 540 pt, positions
as measured there), with invented teams, players and numbers:

1. cover: Northland 2-1 Southland, Group Z - Match 7
2. Match Summary - Teams (line-ups; one name wrapped onto two lines, a minute in two pieces)
3. Match Summary Key Statistics (comparison page, possession bar)
4. Attempts at Goal for Northland (5 attempts)
5. Physical Data for Northland (3 players)

Run ``python tests/fixtures/fifa/make_fixture.py`` to regenerate.
"""

from __future__ import annotations

from pathlib import Path

W, H = 960, 540
HOME, AWAY = "Northland", "Southland"
DATE_LINE = [
    (388, "1 December 2022"),
    (470, "-"),
    (480, "Test Stadium"),
    (545, "-"),
    (556, "18:00"),
]

Text = tuple[float, float, str, float]  # x, top, text, size


def header(title: str, team: str | None = None) -> list[Text]:
    out: list[Text] = [(x, 12, t, 8) for x, t in DATE_LINE]
    out.append((13, 33, title, 20))
    if team:
        out.append((790, 36, team, 16))
    return out


def cover() -> list[Text]:
    return [
        (54, 225, f"{HOME} 2 - 1 {AWAY}", 48),
        (55, 318, "Group Z - Match 7", 30),
        (54, 346, "1 December 2022", 30),
        (54, 372, "18:00 Kick Off", 30),
        (55, 400, "Test Stadium", 30),
        (392, 490, "POST MATCH SUMMARY REPORT", 48),
    ]


HOME_XI = [
    (1, "GK", "KEEPER Kim", None),
    (4, "DF", "STONE Sam", None),
    (9, "FW", "NORTH/Ann", "12' 67' 70 '"),  # name wrapped by a long row of minutes
    (10, "MF", "McLEAN Lou", None),
]
HOME_SUBS = [(12, "GK", "SPARE Sid", None), (19, "FW", "LATE Lee", "70'")]
AWAY_XI = [
    (1, "GK", "WALL Wes", None),
    (5, "DF", "ROCK Ray", "60'"),
    (7, "MF", "SOUTH Sue", None),
    (11, "FW", "DE LA CRUZ Juan", None),
]
AWAY_SUBS = [(14, "MF", "BENCH Bo", "60'")]


def teams() -> list[Text]:
    out = header("Match Summary - Teams")
    out += [(80, 70, HOME, 16), (786, 70, AWAY, 16), (409, 66, "2", 30), (530, 66, "1", 30)]
    top = 120.0
    out += [(33, top, "STARTING", 8), (879, top, "STARTING", 8)]
    for block, home, away in (
        ("STARTING", HOME_XI, AWAY_XI),
        ("SUBSTITUTES", HOME_SUBS, AWAY_SUBS),
    ):
        if block == "SUBSTITUTES":
            top += 14
            out += [(33, top, "SUBSTITUTES", 8), (862, top, "SUBSTITUTES", 8)]
        for i in range(max(len(home), len(away))):
            top += 14
            if i < len(home):
                n, pos, name, minute = home[i]
                out += [(58, top, str(n), 8), (79, top, pos, 8)]
                if "/" in name:  # surname above the row, given name below
                    surname, given = name.split("/")
                    out += [(103, top - 6, surname, 8), (103, top + 6, given, 8)]
                else:
                    out.append((103, top, name, 8))
                for k, m in enumerate((minute or "").split()):
                    x = 180 + 24 * k - (19 if m == "'" else 0)  # "70 '": two pieces
                    out.append((x, top, m, 8))
            if i < len(away):
                n, pos, name, minute = away[i]
                out += [(790, top, name, 8), (871, top, pos, 8), (898, top, str(n), 8)]
                if minute:
                    out.append((755, top, minute, 8))
    return out


KEY_STATS = [  # label, home cells, away cells
    ("Goals", ["2"], ["1"]),
    ("Attempts at Goal (On Target)", ["5", "(3)"], ["4", "(2)"]),
    ("Total Passes (Complete)", ["410", "(350)"], ["390", "(320)"]),
    ("Pass Completion %", ["85%"], ["82%"]),
    ("Total Distance Covered", ["110.5", "km"], ["108.2", "km"]),
]


def key_stats() -> list[Text]:
    out = header("Match Summary Key Statistics")
    top = 100.0
    for label, left, right in KEY_STATS:
        x = 85.0
        for cell in left:
            out.append((x, top, cell, 12))
            x += 26 if cell[0].isdigit() and len(cell) > 2 else 20
        out.append((480 - 3 * len(label), top, label, 12))
        x = 833.0
        for cell in right:
            out.append((x, top, cell, 12))
            x += 26 if cell[0].isdigit() and len(cell) > 2 else 20
        top += 22
    out += [
        (60, top + 10, "Total", 12),
        (200, top + 10, "40.0%", 12),
        (460, top + 10, "10.0%", 12),
        (700, top + 10, "50.0%", 12),
        (880, top + 10, "Total", 12),
    ]
    return out


ATTEMPTS = [  # minute, shirt, name, outcome, body part, delivery
    ("12", "9", "NORTH Ann", "On Target Goal", "Right Foot", "Pass"),
    ("30", "10", "McLEAN Lou", "Off Target", "Left Foot", "Loose Ball"),
    ("44", "4", "STONE Sam", "Incomplete Blocked", "Head", "Corner"),
    ("67", "9", "NORTH Ann", "On Target Goal", "Right Foot", "Penalty"),
    ("90", "19", "LATE Lee", "On Target Saved", "Left Foot", "Cross"),
]


def attempts() -> list[Text]:
    out = header("Attempts at Goal", HOME)
    out += [
        (56, 88, "Time", 12),
        (127, 88, "Player", 12),
        (439, 88, "Outcome", 12),
        (667, 88, "Body Part", 12),
        (811, 88, "Delivery Type", 12),
    ]
    for i, (minute, shirt, name, outcome, body, delivery) in enumerate(ATTEMPTS):
        top = 110 + 25 * i
        out += [
            (62, top, minute, 12),
            (126, top, shirt, 12),
            (141, top, name, 12),
            (438, top, outcome, 12),
            (667, top, body, 12),
            (811, top, delivery, 12),
        ]
    return out


PHYSICAL_COLUMNS = [  # x, header lines
    (190, ["Total", "Distance (m)"]),
    (265, ["Zone 1:", "0-7 km/h"]),
    (340, ["Zone 2:", "7-15 km/h"]),
    (415, ["Zone 3:", "15-20 km/h"]),
    (490, ["Zone 4:", "20-25 km/h"]),
    (565, ["Zone 5:", "25+ km/h"]),
    (640, ["High Speed", "Runs"]),
    (715, ["Sprints"]),
    (790, ["Top Speed", "(km/h)"]),
]


def _cells(row: str) -> list[str]:
    return row.split()


PHYSICAL = [  # total, zones 1-5 (m), high-speed runs, sprints, top speed
    (1, "KEEPER Kim", _cells("5012.3 3500.1 1400.2 100.0 12.0 0.0 3 0 22.1")),
    (4, "STONE Sam", _cells("10450.7 4000.0 4800.5 1000.2 450.0 200.0 80 25 31.4")),
    (9, "NORTH Ann", _cells("9307.8 3300.0 4200.3 1100.5 457.0 250.0 95 30 33.9")),
]


def physical() -> list[Text]:
    out = header("Physical Data", HOME)
    out += [(23, 98, "#", 9), (43, 98, "Player", 9)]
    for x, lines in PHYSICAL_COLUMNS:
        for i, line in enumerate(lines):
            out.append((x - 5, 90 + 9 * i, line, 7))
    for i, (shirt, name, values) in enumerate(PHYSICAL):
        top = 125 + 23 * i
        out += [(24, top, str(shirt), 10), (42, top, name, 10)]
        out += [(x, top, v, 10) for (x, _), v in zip(PHYSICAL_COLUMNS, values, strict=True)]
    return out


def _escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def content(texts: list[Text]) -> bytes:
    ops = []
    for x, top, s, size in texts:
        baseline = H - top - size * 0.8  # top of the cap height -> PDF baseline
        ops.append(f"BT /F1 {size:g} Tf 1 0 0 1 {x:g} {baseline:.2f} Tm ({_escape(s)}) Tj ET")
    return "\n".join(ops).encode("latin-1")


def write(path: Path) -> None:
    pages = [cover(), teams(), key_stats(), attempts(), physical()]
    objs: list[bytes] = []
    n_pages = len(pages)
    page_ids = [3 + 2 * i for i in range(n_pages)]
    font_id = 3 + 2 * n_pages
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{p} 0 R" for p in page_ids)
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode())
    for i, texts in enumerate(pages):
        stream = content(texts)
        resources = f"/Resources << /Font << /F1 {font_id} 0 R >> >>"
        page = f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W} {H}] {resources} "
        objs.append(f"{page}/Contents {page_ids[i] + 1} 0 R >>".encode())
        objs.append(f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream")
    objs.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))


if __name__ == "__main__":
    target = Path(__file__).parent / "data" / "report.pdf"
    write(target)
    print(f"wrote {target} ({target.stat().st_size} bytes)")
