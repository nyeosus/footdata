"""Parse FIFA's post-match summary reports (World Cup 2022 layout) from positioned words.

Pure Python on top of :class:`footdata.pdf.Word`, so it is tested without a PDF engine.
A report is a deck of 52-53 landscape pages (960 x 540 pt). Three kinds of page hold
tables:

- **comparison pages** (Key Statistics, Phases of Play, Defensive Pressure): a label in
  the middle, the home team's value to its left and the away team's to its right;
- **grids** (line breaks, distributions, physical data, ...): one row per player, starting
  with the shirt number and ``SURNAME Given``; the columns of each section are listed in
  ``GRIDS`` and checked against the printed header, so a changed layout fails loudly;
- **Match Summary - Teams**: the line-ups (the minutes printed next to names mark goals,
  cards and substitutions with image icons, so they are kept as text, not interpreted).

The attempts list ("Attempts at Goal": minute, player, outcome, body part, delivery) is a
grid too; it becomes ``shots``. Pages that only draw charts (line heights, diagrams,
goalkeeping, corners) are skipped and reported in ``Report.skipped``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from footdata.errors import SchemaError
from footdata.pdf import Word

PAGE_WIDTH = 960.0
TITLE_BAND = (28.0, 58.0)  # page titles and the team a page is about
CENTRE = (380.0, 580.0)  # comparison labels
CELL_GAP = 9.0  # words closer than this form one cell
NAME_GAP = 10.0
ROW_TOL = 3.0

_JERSEY = re.compile(r"\d{1,2}")
_SURNAME = re.compile(r"(?:Mc)?[A-ZÀ-ÖØ-ÞŠŽČĆĐŁŐŰ][A-ZÀ-ÖØ-ÞŠŽČĆĐŁŐŰ'’\-\.]+")  # McKENNIE
# also letter-spaced fragments ("D", "E")
_CAPS = re.compile(r"Mc|(?:Mc)?[A-ZÀ-ÖØ-ÞŠŽČĆĐŁŐŰ'’\-\.]+")
_NUMBER = re.compile(r"[-+]?\d[\d,]*(\.\d+)?")
_NUMERIC_TOKEN = re.compile(r"\(?[-+]?[\d.,/%:]+[a-z/]*\)?")
# "MBAPPEKylian": the PDF lacks the space between surname and given name
_STUCK = re.compile(r"^([A-ZÀ-ÖØ-Þ'’\-]{2,})([A-ZÀ-ÖØ-Þ][a-zà-ÿ].*)$")


# -- result ------------------------------------------------------------------------------
@dataclass
class Cover:
    home: str
    away: str
    home_score: int
    away_score: int
    stage: str
    match_no: int
    date: str  # as printed, e.g. "23 November 2022"
    kick_off: str
    stadium: str


@dataclass
class Report:
    cover: Cover
    team_rows: list[dict[str, object]] = field(default_factory=list)
    player_rows: list[dict[str, object]] = field(default_factory=list)
    lineups: list[dict[str, object]] = field(default_factory=list)
    shots: list[dict[str, object]] = field(default_factory=list)
    skipped: list[tuple[int, str]] = field(default_factory=list)  # (page, title)


# -- grid sections -----------------------------------------------------------------------
@dataclass(frozen=True)
class Col:
    metric: str
    split: str | None = None
    unit: str = "count"
    words: str = ""  # header words that must appear (checked as a bag over the table)
    optional: bool = False  # missing from some reports (e.g. the final's Out of Possession)


def _cols(metric: str, splits: Sequence[str], unit: str = "count", group: str = "") -> list[Col]:
    return [Col(metric, f"{group}{s}" if group else s, unit, s) for s in splits]


_LINES = ("Attacking Line", "Midfield Line", "Defensive Line")

GRIDS: dict[str, list[Col]] = {
    "line breaks": [
        Col("Line Breaks Attempted", words="Line Breaks Attempted"),
        Col("Line Breaks Completed", words="Line Breaks Completed"),
        Col("Line Break Completion", unit="pct", words="Line Break Completion %"),
        *_cols(
            "Line Breaks",
            ("Attacking Line", "Attacking Midfield Line", "Midfield Line", "Defensive Line"),
            group="4 Units: ",
        ),
        *_cols("Line Breaks", _LINES, group="3 Units: "),
        *_cols("Line Breaks", _LINES[1:], group="2 Units: "),
        *_cols("Line Breaks", ("Through", "Around", "Over"), group="Direction: "),
        *_cols("Line Breaks", ("Pass", "Cross", "Ball Progression"), group="Distribution Type: "),
    ],
    "crosses (open play)": [
        *_cols(
            "Crosses Attempted (Open Play)",
            ("Inswing", "Outswing", "Driven", "Lofted", "Cutback", "Push Cross"),
        ),
        # some reports clip the last header word at the page edge: "Attempt"
        Col("Crosses Attempted (Open Play)", "Total", words="Total Cross Attempt"),
    ],
    "offering to receive": [
        Col("Offers Made", words="Offers Made"),
        Col("Offers Received", words="Offers Received"),
        Col("Offers Made Received", unit="pct", words="% Made & Received"),
    ],
    "defensive actions": [Col("Possession Regains", words="Total Possession Regains")],
    "in possession distributions": [
        Col("Passes Attempted", words="Passes Attempted"),
        Col("Passes Completed", words="Passes Completed"),
        Col("Pass Completion", unit="pct", words="Pass Completion %"),
        Col("Switches of Play", words="Switches of Play"),
        Col("Crosses Attempted", words="Crosses Attempted"),
        Col("Crosses Completed", words="Crosses Completed"),
        Col("Line Breaks Attempted", words="Line Breaks Attempted"),
        Col("Line Breaks Completed", words="Line Breaks Completed"),
        Col("Line Break Completion", unit="pct", words="Line Break Completion %"),
        Col("Ball Progressions", words="Ball Progressions"),
        Col("Take Ons", words="Take Ons"),
        Col("Step Ins", words="Step Ins"),
        Col("Attempts at Goal", words="Attempts at Goal"),
        Col("Goals", words="Goals"),
    ],
    "in possession offers & receptions": [
        Col("Offers Made", words="Total Offers"),
        *_cols(
            "Offers Made",
            ("In Front", "In Between", "Out to In", "In to Out", "In Behind", "No Movement"),
        ),
        Col("Offers Received", words="Offers Received"),
    ],
    "out of possession": [
        Col("Tackles Made / Won", words="Tackles Made / Won"),  # "5 / 1": split in two
        Col("Blocks", words="Blocks"),
        Col("Interceptions", words="Interceptions"),
        *_cols("Pressing", ("Direct", "Indirect")),
        Col("Forced Turnovers", words="Forced Turnovers", optional=True),
        *_cols("Duels Won", ("Aerial", "Physical")),
        Col("Possession Contests Won", words="Possession Contests won"),
        Col("Clearances", words="Clearances"),
        Col("Loose Ball Receptions", words="Loose Ball Receptions"),
        Col("Pushing On", words="Pushing On"),
        Col("Pushing On into Pressing", words="Pushing On into Pressing"),
        Col("Possession Regains", words="Possession Regains"),
        Col("Possession Interrupted", words="Possession Interrupted"),
    ],
    "physical data": [
        Col("Total Distance", unit="m", words="Total Distance (m)"),
        Col("Distance", "Zone 1: 0-7 km/h", "m", "Zone 1: 0-7 km/h"),
        Col("Distance", "Zone 2: 7-15 km/h", "m", "Zone 2: 7-15 km/h"),
        Col("Distance", "Zone 3: 15-20 km/h", "m", "Zone 3: 15-20 km/h"),
        Col("Distance", "Zone 4: 20-25 km/h", "m", "Zone 4: 20-25 km/h"),
        Col("Distance", "Zone 5: 25+ km/h", "m", "Zone 5: 25+ km/h"),
        Col("High Speed Runs", words="High Speed Runs"),
        Col("Sprints", words="Sprints"),
        Col("Top Speed", unit="km/h", words="Top Speed (km/h)"),
    ],
}
# Group headings (and the dash) printed once above several columns
_GROUP_WORDS = {
    "line breaks": "4 Units 3 Units 2 Units Direction Distribution Type",
    "in possession offers & receptions": "Offer movement types",
    "out of possession": "Duels Won",
    "physical data": "",
}
ATTEMPTS = "attempts at goal"
MATRIX = "passing networks"
COMPARISONS = ("match summary key statistics", "phases of play", "defensive pressure")
TEAMS = "match summary teams"

# Every attempt outcome printed in the 64 WC 2022 reports (FIFA's string stays in
# ``extra``). "Defensive Event" / "Goal Prevented": a defender stopped it (blocked);
# "Incomplete" without a defender (on-ball error, referee, foul...) and disallowed goals
# have no canonical outcome.
SHOT_OUTCOMES: dict[str, str | None] = {
    "on target goal": "goal",
    "deflected on target goal": "goal",
    "on target saved": "saved",
    "on target": "saved",
    "deflected on target saved": "saved",
    "on target blocked": "blocked",
    "on target goal prevented": "blocked",
    "deflected on target goal prevented": "blocked",
    "deflected on target defensive event": "blocked",
    "deflected off target defensive event": "blocked",
    "deflected off target blocked": "blocked",
    "off target defensive event": "blocked",
    "on target defensive event": "blocked",
    "incomplete blocked": "blocked",
    "incomplete defensive event": "blocked",
    "off target": "off_target",
    "off target saved": "off_target",
    "deflected off target saved": "off_target",
    "off target player on ball error": "off_target",
    "off target referee event": "off_target",
    "off target assist": "off_target",
    "off target woodwork": "post",
    "on target woodwork": "post",
    "woodwork": "post",
    "incomplete": None,
    "incomplete player on ball error": None,
    "incomplete referee event": None,
    "incomplete assist": None,
    "incomplete foul for": None,
    "on target goal disallowed": None,
    "incomplete goal disallowed": None,
}
BODY_PARTS = {"right foot": "right_foot", "left foot": "left_foot", "head": "head"}
DELIVERY_SITUATIONS = {"penalty": "penalty", "freekick": "free_kick", "corner": "corner"}


def _vocab(text: str | None) -> str:
    """Letters only: "Player On-Ball Error", "Player OnBall Error" -> "playeronballerror"."""
    return re.sub(r"[^a-z]", "", (text or "").lower())


_OUTCOME_BY_KEY = {_vocab(k): v for k, v in SHOT_OUTCOMES.items()}
_BODY_BY_KEY = {_vocab(k): v for k, v in BODY_PARTS.items()}
_SITUATION_BY_KEY = {_vocab(k): v for k, v in DELIVERY_SITUATIONS.items()}
POSITION_GROUPS = {"GK": "GK", "DF": "DEF", "MF": "MID", "FW": "FWD"}


# -- entry point -------------------------------------------------------------------------
def parse(words: Iterable[Word]) -> Report:
    """Every table of one report. ``words`` from :func:`footdata.pdf.words`."""
    by_page: dict[int, list[Word]] = {}
    for w in words:
        by_page.setdefault(w.page, []).append(w)
    if 1 not in by_page:
        raise SchemaError("FIFA report: no cover page")
    report = Report(cover=parse_cover(by_page[1]))
    sides = {report.cover.home: "home", report.cover.away: "away"}
    for number in sorted(by_page):
        if number == 1:
            continue
        ws = by_page[number]
        title, team = page_title(ws, sides)
        key = _key(title)
        if key == TEAMS:
            report.lineups.extend(_lineups(ws, number, report.cover))
        elif key in COMPARISONS:
            report.team_rows.extend(_comparison(ws, number, title, report.cover))
        elif team and key in GRIDS and _anchor_rows(_lines(ws)):
            report.player_rows.extend(_grid(ws, number, title, key, team, sides[team]))
        elif team and key == ATTEMPTS and _anchor_rows(_lines(ws)):
            report.shots.extend(_attempts(ws, number, team, sides[team]))
        elif team and key == MATRIX and _anchor_rows(_lines(ws)):
            report.player_rows.extend(_matrix(ws, number, title, team, sides[team]))
        else:
            report.skipped.append((number, title or "(section divider)"))
    return report


# -- layout helpers ----------------------------------------------------------------------
def _lines(ws: Iterable[Word]) -> list[list[Word]]:
    rows: list[list[Word]] = []
    last = 0.0
    for w in sorted(ws, key=lambda w: (w.top, w.x0)):  # single linkage on the top edge
        if rows and w.top - last <= ROW_TOL:
            rows[-1].append(w)
        else:
            rows.append([w])
        last = w.top
    return [sorted(r, key=lambda w: w.x0) for r in rows]


def _join(ws: Iterable[Word]) -> str:
    return " ".join(w.text for w in sorted(ws, key=lambda w: w.x0))


def _key(title: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9&()% ]", " ", title.lower())).strip()


def page_title(ws: Sequence[Word], sides: dict[str, str]) -> tuple[str, str | None]:
    """(section title, team the page is about or None) from the band under the date line."""
    band = [w for w in ws if TITLE_BAND[0] < w.top < TITLE_BAND[1] and w.text != "-"]
    right = _join(w for w in band if w.x0 > 600)
    left = _join(w for w in band if w.x0 <= 600)
    named = [n for n in sides if right == n or right.startswith(n + " ")]
    both = all(f" {n} " in f" {left} {right} " for n in sides)
    title = left
    for name in sides:  # e.g. "Morocco  Phases of Play  Croatia"
        title = re.sub(rf"(^|\s){re.escape(name)}(\s|$)", " ", title).strip()
    return title, None if both or not named else named[0]


def parse_cover(ws: Sequence[Word]) -> Cover:
    ls = [[w for w in line if w.text != "-"] for line in _lines(ws)]
    ls = [line for line in ls if line]  # the dash between the scores may sit on its own line
    try:
        first = ls[0]
        digits = [i for i, w in enumerate(first) if w.text.isdigit()]
        home = _join(first[: digits[0]])
        away = _join(first[digits[-1] + 1 :])
        stage_line = _join(w for w in ls[1] if w.text != "-")
        m = re.fullmatch(r"(.+?) Match (\d+)", stage_line)
        if m is None:
            raise ValueError(stage_line)
        return Cover(
            home=home,
            away=away,
            home_score=int(first[digits[0]].text),
            away_score=int(first[digits[-1]].text),
            stage=m.group(1),
            match_no=int(m.group(2)),
            date=_join(ls[2]),
            kick_off=_join(ls[3]).replace(" Kick Off", ""),
            stadium=_join(ls[4]),
        )
    except (IndexError, ValueError) as exc:
        raise SchemaError(f"FIFA report: cannot read the cover page ({exc})") from exc


# -- values --------------------------------------------------------------------------------
def number(text: str) -> float | None:
    """``"54%"`` -> 54.0, ``"1,234"`` -> 1234.0, ``"1.41s"`` -> 1.41; ``None`` if no number."""
    m = _NUMBER.search(text.replace("−", "-"))
    return float(m.group(0).replace(",", "")) if m else None


def unit_of(text: str, default: str = "count") -> str:
    t = text.strip().lower()
    if t.endswith("%"):
        return "pct"
    for suffix, unit in (("km/h", "km/h"), ("km", "km"), ("m", "m"), ("s", "s")):
        if re.search(rf"\d\s*{re.escape(suffix)}$", t):
            return unit
    return default


def split_name(tokens: Sequence[str]) -> str:
    """``["MBAPPEKylian"]`` -> ``"MBAPPE Kylian"``; other names as printed."""
    out: list[str] = []
    for t in tokens:
        m = _STUCK.match(t)
        out.extend([m.group(1), m.group(2)] if m else [t])
    return " ".join(out)


# -- comparison pages ----------------------------------------------------------------------
def _comparison(ws: Sequence[Word], page: int, title: str, cover: Cover) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    heading: str | None = None
    for line in _lines(w for w in ws if w.top > 60):
        in_centre = [CENTRE[0] <= w.xc <= CENTRE[1] for w in line]
        is_value = [  # values sit at the sides (centre: the In Contest share); "(Zone 4)" is label
            (
                (
                    _NUMERIC_TOKEN.fullmatch(w.text) is not None
                    and any(ch.isdigit() for ch in w.text)
                )
                and (not c or w.text.endswith("%"))
            )
            or (w.text in ("%", "km") and not c)
            for w, c in zip(line, in_centre, strict=True)
        ]
        label_ws = [w for w, c, v in zip(line, in_centre, is_value, strict=True) if c and not v]
        values = [w for w, v in zip(line, is_value, strict=True) if v]
        if not label_ws:
            continue
        label = _join(label_ws)
        if not values:
            if label.isupper():  # e.g. "IN POSSESSION": a block of phases
                heading = label.title()
            continue
        left = [w for w in values if w.x1 <= label_ws[0].x0]
        right = [w for w in values if w.x0 >= label_ws[-1].x1]
        if title.lower().startswith("match summary") and label == "Total" or not (left and right):
            continue
        metric, bracket = _bracket(label)
        for side, team, cells in (("home", cover.home, left), ("away", cover.away, right)):
            texts = _cells(cells)
            plain = [t for t in texts if not t.startswith("(")]
            inner = [t.strip("()") for t in texts if t.startswith("(")]
            if len(plain) != 1 or len(inner) > 1:
                raise SchemaError(f"FIFA report page {page} ({title}): {label!r} reads {texts}")
            rows.append(_team_row(team, side, title, metric, heading, plain[0], page))
            if bracket and inner:
                rows.append(_team_row(team, side, title, metric, bracket, inner[0], page))
    rows.extend(_possession(ws, page, title, cover))
    return rows


def _bracket(label: str) -> tuple[str, str | None]:
    """``"Attempts at Goal (On Target)"`` -> ``("Attempts at Goal", "On Target")``."""
    m = re.fullmatch(r"(.+?)\s*\((.+)\)", label)
    return (m.group(1), m.group(2)) if m else (label, None)


def _possession(ws: Sequence[Word], page: int, title: str, cover: Cover) -> list[dict[str, object]]:
    """Key Statistics: the possession bar "Total  32.1%  10.3%  57.7%  Total"."""
    if not title.lower().startswith("match summary"):
        return []
    for line in _lines(ws):
        texts = [w.text for w in line]
        pcts = [w for w in line if w.text.endswith("%")]
        if texts[:1] == ["Total"] and len(pcts) == 3:
            home, contest, away = (w.text for w in pcts)
            return [
                _team_row(cover.home, "home", title, "Possession", None, home, page),
                _team_row(cover.home, "home", title, "Possession", "In Contest", contest, page),
                _team_row(cover.away, "away", title, "Possession", None, away, page),
                _team_row(cover.away, "away", title, "Possession", "In Contest", contest, page),
            ]
    return []


def _team_row(
    team: str, side: str, section: str, metric: str, split: str | None, raw: str, page: int
) -> dict[str, object]:
    return {
        "team_name": team,
        "side": side,
        "section": section,
        "metric": metric,
        "split": split,
        "value": number(raw),
        "unit": unit_of(raw),
        "raw": raw,
        "page": page,
    }


def _cells(ws: Sequence[Word]) -> list[str]:
    """Adjacent words as cells: ``["8", "(2)"]`` stay apart, ``["81", "%"]`` join."""
    out: list[list[Word]] = []
    for w in sorted(ws, key=lambda w: w.x0):
        if (
            out
            and (w.text in ("%", "km") or out[-1][-1].text.endswith("/"))
            and (w.x0 - out[-1][-1].x1 < CELL_GAP)
        ):
            out[-1].append(w)
        else:
            out.append([w])
    return [" ".join(x.text for x in c).replace(" %", "%") for c in out]


# -- grids ---------------------------------------------------------------------------------
@dataclass
class _Row:
    top: float
    jersey: int
    name: str
    rest: list[Word]


def _anchor_rows(lines: Sequence[Sequence[Word]]) -> list[_Row]:
    """Lines starting with ``<shirt> SURNAME Given``."""
    rows = []
    for line in lines:
        for i, (a, b) in enumerate(zip(line, line[1:], strict=False)):
            if not (
                _JERSEY.fullmatch(a.text)
                and (_SURNAME.fullmatch(b.text) or _STUCK.match(b.text))
                and b.x0 - a.x1 < 20
            ):
                continue
            j, last = i + 2, b
            while (
                j < len(line)
                and line[j].x0 - last.x1 < NAME_GAP
                and not _NUMERIC_TOKEN.fullmatch(line[j].text)
                and line[j].text != "/"
            ):
                last = line[j]
                j += 1
            name = split_name([w.text for w in line[i + 1 : j]])
            rest = [w for k, w in enumerate(line) if k < i or k >= j]
            rows.append(_Row(a.top, int(a.text), name, [w for w in rest if w.x0 > a.x0 - 120]))
            break
    return rows


@dataclass
class _Span:
    x0: float
    x1: float
    n: int = 1


def _word_cells(ws: Sequence[Word]) -> list[tuple[float, float, str]]:
    out: list[list[Word]] = []
    for w in sorted(ws, key=lambda w: w.x0):
        if out and w.x0 - out[-1][-1].x1 < CELL_GAP:
            out[-1].append(w)
        else:
            out.append([w])
    return [(c[0].x0, c[-1].x1, " ".join(w.text for w in c)) for c in out]


def _columns(rows: Sequence[_Row]) -> list[_Span]:
    spans: list[_Span] = []
    for row in rows:
        for x0, x1, _ in _word_cells(row.rest):
            for s in spans:
                if x0 <= s.x1 and x1 >= s.x0:
                    s.x0, s.x1, s.n = min(s.x0, x0), max(s.x1, x1), s.n + 1
                    break
            else:
                spans.append(_Span(x0, x1))
    return sorted((s for s in spans if s.n >= 0.3 * len(rows)), key=lambda s: s.x0)


def _table(ws: Sequence[Word]) -> tuple[list[_Row], list[_Span], list[Word]]:
    lines = _lines(ws)
    rows = _anchor_rows(lines)
    spans = _columns(rows)
    left = min(s.x0 for s in spans) if spans else 0.0
    header = [
        w
        for line in lines
        for w in line
        if TITLE_BAND[1] < w.top < rows[0].top - 2 and w.x0 >= left - 30
    ]
    return rows, spans, header


def _assign(row: _Row, spans: Sequence[_Span]) -> list[str | None]:
    out: list[str | None] = [None] * len(spans)
    for x0, x1, text in _word_cells(row.rest):
        for i, s in enumerate(spans):
            if x0 <= s.x1 and x1 >= s.x0:
                out[i] = text if out[i] is None else f"{out[i]} {text}"
                break
    return out


def _printed(header: Sequence[Word]) -> str:
    # Squashed text, because some reports letter-space their headers ("Pa s se s").
    return _squash("".join(w.text for w in sorted(header, key=_reading))).lower()


def _present(spec: Sequence[Col], header: Sequence[Word]) -> list[Col]:
    """The spec without the optional columns whose header is not printed."""
    printed = _printed(header)
    return [
        c
        for c in spec
        if not c.optional or all(_squash(t.lower()) in printed for t in c.words.split())
    ]


def _check_header(
    key: str, page: int, spec: Sequence[Col], spans: Sequence[_Span], header: Sequence[Word]
) -> None:
    if len(spans) != len(spec):
        raise SchemaError(
            f"FIFA report page {page} ({key}): {len(spans)} columns, expected {len(spec)}"
        )
    printed = _printed(header)
    wanted = {t.lower().strip(":") for c in spec for t in (c.words or c.metric).split()} | {
        t.lower().strip(":") for t in _GROUP_WORDS.get(key, "").split()
    }
    wanted.discard("-")
    missing = sorted(t for t in wanted if _squash(t) not in printed)
    if missing:
        raise SchemaError(
            f"FIFA report page {page} ({key}): header lacks {missing}; the layout has changed"
        )


def _grid(
    ws: Sequence[Word], page: int, title: str, key: str, team: str, side: str
) -> list[dict[str, object]]:
    rows, spans, header = _table(ws)
    spec = _present(GRIDS[key], header)
    _check_header(key, page, spec, spans, header)
    out: list[dict[str, object]] = []
    for row in rows:
        for col, raw in zip(spec, _assign(row, spans), strict=True):
            if col.metric == "Tackles Made / Won":
                made, _, won = (raw or "").partition("/")
                out.append(
                    _player_row(
                        row,
                        team,
                        side,
                        title,
                        "Tackles Made",
                        None,
                        made.strip() or None,
                        "count",
                        page,
                    )
                )
                out.append(
                    _player_row(
                        row,
                        team,
                        side,
                        title,
                        "Tackles Won",
                        None,
                        won.strip() or None,
                        "count",
                        page,
                    )
                )
                continue
            out.append(
                _player_row(row, team, side, title, col.metric, col.split, raw, col.unit, page)
            )
    return out


def _player_row(
    row: _Row,
    team: str,
    side: str,
    section: str,
    metric: str,
    split: str | None,
    raw: str | None,
    unit: str,
    page: int,
) -> dict[str, object]:
    return {
        "team_name": team,
        "side": side,
        "jersey_no": row.jersey,
        "player_name": row.name,
        "section": section,
        "metric": metric,
        "split": split,
        "value": None if raw is None else number(raw),
        "unit": unit,
        "raw": raw,
        "page": page,
    }


def _reading(w: Word) -> tuple[int, float]:
    """Reading order: line (tops within a few points), then x."""
    return round(w.top / (2 * ROW_TOL)), w.x0


def _squash(text: str) -> str:
    return re.sub(r"[\s\-'’.]", "", text)


def _stack(header: Sequence[Word], spans: Sequence[_Span], max_dist: float) -> list[list[Word]]:
    """Header words per column (nearest column, then nearest centre), top to bottom."""

    def dist(s: _Span, w: Word) -> tuple[float, float]:
        return max(0.0, s.x0 - w.x1, w.x0 - s.x1), abs((s.x0 + s.x1) / 2 - w.xc)

    out: list[list[Word]] = [[] for _ in spans]
    for w in header:
        if not spans:
            break
        i = min(range(len(spans)), key=lambda i: dist(spans[i], w))
        if dist(spans[i], w)[0] <= max_dist:
            out[i].append(w)
    return [sorted(ws, key=_reading) for ws in out]


def _matrix(
    ws: Sequence[Word], page: int, title: str, team: str, side: str
) -> list[dict[str, object]]:
    """Passing network: passes from each row player (passer) to each column player."""
    rows, spans, header = _table(ws)
    surnames = {
        f"{r.jersey} {r.name}": _squash("".join(t for t in r.name.split() if _SURNAME.fullmatch(t)))
        for r in rows
    }
    # Columns headed by a surname; the "Top 5 Player to Player" panel on the right is not one.
    stacks = _stack(header, spans, 20)
    keep = [i for i, st in enumerate(stacks) if any(_CAPS.fullmatch(w.text) for w in st)]
    spans, stacks = [spans[i] for i in keep], [stacks[i] for i in keep]
    receivers: list[str] = []
    for stacked in stacks:
        printed = _squash("".join(w.text for w in stacked if _CAPS.fullmatch(w.text)))
        hits = [
            k
            for k, sur in surnames.items()
            if printed and (sur.startswith(printed) or printed.startswith(sur))
        ]
        if len(hits) > 1:  # two MARTINEZ: the given name printed underneath decides
            full = _squash("".join(w.text for w in stacked)).lower()
            hits = [k for k in hits if _squash(k.split(" ", 1)[1]).lower() == full]
        if len(hits) != 1:
            found = hits or "no player"
            where = f"FIFA report page {page} ({title})"
            raise SchemaError(f"{where}: column {printed!r} matches {found}")
        receivers.append(hits[0])
    if len(set(receivers)) != len(receivers):
        raise SchemaError(f"FIFA report page {page} ({title}): a player heads two columns")
    out: list[dict[str, object]] = []
    for row in rows:
        for receiver, raw in zip(receivers, _assign(row, spans), strict=True):
            if raw is not None:
                out.append(
                    _player_row(row, team, side, title, "Passes To", receiver, raw, "count", page)
                )
    return out


# -- attempts and line-ups -------------------------------------------------------------------
def _attempts(ws: Sequence[Word], page: int, team: str, side: str) -> list[dict[str, object]]:
    rows, spans, header = _table(ws)
    names = [_join(ws).lower() for ws in _stack(header, spans, 45)]
    if len(spans) != 4 or not (
        "time" in names[0]
        and "outcome" in names[1]
        and "body" in names[2]
        and "delivery" in names[3]
    ):
        raise SchemaError(f"FIFA report page {page} (attempts at goal): columns {names}")
    out = []
    for row in rows:
        minute, outcome, body, delivery = _assign(row, spans)
        key = _vocab(outcome)
        if key not in _OUTCOME_BY_KEY:
            raise SchemaError(f"FIFA report page {page}: unknown attempt outcome {outcome!r}")
        out.append(
            {
                "team_name": team,
                "side": side,
                "jersey_no": row.jersey,
                "player_name": row.name,
                "minute": None if minute is None else int(number(minute) or 0),
                "outcome": _OUTCOME_BY_KEY[key],
                "body_part": _BODY_BY_KEY.get(_vocab(body), "other" if body else None),
                "situation": _SITUATION_BY_KEY.get(_vocab(delivery)),
                "fifa_outcome": outcome,
                "fifa_body_part": body,
                "fifa_delivery": delivery,
                "page": page,
            }
        )
    return out


def _lineups(ws: Sequence[Word], page: int, cover: Cover) -> list[dict[str, object]]:
    """Both squads from "Match Summary - Teams" (home on the left, away mirrored right).

    Each player is anchored on the shirt number at the page edge and the position next to
    it. A long row of minutes can wrap the name onto two lines a few points above and
    below the anchor ("WEGHORST" / "Wout"), so name words go to the nearest anchor.
    The minutes mark goals, cards and substitutions alike; the icons that tell them
    apart are images, so they are kept as printed and not interpreted.
    """
    lines = _lines(ws)
    marks = {_join(w for w in line if w.x0 < 300): line[0].top for line in lines if line[0].x0 < 60}
    start = next((t for k, t in marks.items() if k == "STARTING"), None)
    subs = next((t for k, t in marks.items() if k == "SUBSTITUTES"), None)
    if start is None or subs is None:
        raise SchemaError(f"FIFA report page {page}: no STARTING / SUBSTITUTES blocks")
    out: list[dict[str, object]] = []
    for side, team in (("home", cover.home), ("away", cover.away)):
        region = [
            w for w in ws if w.top > start + 2 and (w.x1 < 280 if side == "home" else w.x0 > 700)
        ]
        edge = [w for w in region if (w.x0 < 70 if side == "home" else w.x0 > 885)]
        anchors = []
        for shirt in edge:
            beside = [
                w for w in region if w.text in POSITION_GROUPS and abs(w.top - shirt.top) <= ROW_TOL
            ]
            if _JERSEY.fullmatch(shirt.text) and beside:
                anchors.append((shirt, beside[0]))
        if not anchors:
            continue
        taken = {id(w) for pair in anchors for w in pair}
        names: list[list[Word]] = [[] for _ in anchors]
        minutes: list[list[Word]] = [[] for _ in anchors]
        for w in region:
            if id(w) in taken or w.text in ("(C)", "C"):
                continue
            i = min(range(len(anchors)), key=lambda i: abs(anchors[i][0].top - w.top))
            if abs(anchors[i][0].top - w.top) > 9:
                continue
            # names have no digits: "64" + "'" is a minute printed in two pieces
            (minutes if re.fullmatch(r"[\d+]*['’]?", w.text) else names)[i].append(w)
        for (shirt, pos), name_ws, minute_ws in zip(anchors, names, minutes, strict=True):
            if not name_ws:
                raise SchemaError(f"FIFA report page {page}: no name next to shirt {shirt.text}")
            name = " ".join(_join(line) for line in _lines(name_ws))
            out.append(
                {
                    "team_name": team,
                    "side": side,
                    "jersey_no": int(shirt.text),
                    "player_name": split_name(name.split()),
                    "is_starter": shirt.top < subs,
                    "position": pos.text,
                    "position_group": POSITION_GROUPS[pos.text],
                    "minutes": _minutes(minute_ws),
                    "page": page,
                }
            )
    return out


def _minutes(ws: Sequence[Word]) -> list[str]:
    """``["64", "'", "90'"]`` (a minute split in two) -> ``["64'", "90'"]``."""
    out: list[str] = []
    for w in sorted(ws, key=lambda w: w.x0):
        if w.text in ("'", "’") and out:
            out[-1] += w.text
        else:
            out.append(w.text)
    return out
