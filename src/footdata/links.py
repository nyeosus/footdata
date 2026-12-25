"""Link matches, teams and players across sources.

Every footdata id is namespaced by its source (``statsbomb:3857277``, ``fifa:wc2022-m12``),
so frames from two providers don't join by themselves. This module pairs them:

- :func:`link_matches`: from the two match lists only (cheap). Teams are linked first,
  then a match pairs with the one on the same date (within a day: time zones) between
  the same two teams, home and away in either order (``swapped``: neutral venues).
- :func:`link_teams`: the team links behind it. Names that clearly agree (accents
  folded, ``links.yaml`` aliases, ``Man City`` ~ ``Manchester City``) seed the links;
  the fixture list then teaches the rest: an unlinked team that plays a linked team on
  the same day must be that team's opponent in the other source.
- :func:`link_players`: per linked match, line-ups join on team and shirt number where
  both sources print one, else on names within the team; then one link per player for
  the season (the pairing seen most often; disagreements in ``attrs["conflicts"]``).

Manual corrections live in ``links.yaml`` (shipped) and in your own file
(:func:`set_links_file` or ``FOOTDATA_LINKS``), which wins.
"""

from __future__ import annotations

import os
import sys
import warnings
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import pandas as pd
import yaml

from footdata import schema
from footdata.catalog import load_catalog
from footdata.errors import FootdataError, NotAvailableError
from footdata.ids import slug

DATE_TOLERANCE = pd.Timedelta(days=1)
TEAM_NAME_SEED = 0.85  # a name score this high (and mutual best) links two teams outright
PLAYER_NAME_MIN = 0.5  # below this, two players are left unlinked
# Words that tell clubs apart nowhere: "FC Barcelona" ~ "Barcelona", "1. FC Köln" ~ "FC Koln".
_CLUB_WORDS = frozenset(
    [
        "fc",
        "cf",
        "ac",
        "sc",
        "afc",
        "ud",
        "rc",
        "cd",
        "sd",
        "sv",
        "vfl",
        "vfb",
        "tsg",
        "fsv",
        "bv",
        "ssv",
        "sk",
        "fk",
        "club",
        "calcio",
        "de",
        "la",
        "1",
        "04",
        "05",
        "07",
        "09",
        "1846",
        "1848",
        "1860",
        "1899",
        "1900",
        "1904",
        "1909",
    ]
)

_user_links: Path | None = None


def set_links_file(path: str | os.PathLike[str] | None) -> None:
    """Use your own overrides file on top of the shipped ``links.yaml`` (``None`` resets).

    Same format as the shipped file; where both say something about the same name or
    id, yours wins. The ``FOOTDATA_LINKS`` environment variable does the same.
    """
    global _user_links
    _user_links = Path(path) if path is not None else None


# --------------------------------------------------------------------------- overrides


@dataclass
class Overrides:
    aliases: dict[str, str] = field(default_factory=dict)  # slug -> canonical slug
    force: dict[str, str] = field(default_factory=dict)  # id -> id (both directions)
    forbid: set[frozenset[str]] = field(default_factory=set)

    def key(self, name: str) -> str:
        s = slug(name)
        return self.aliases.get(s, s)


def _read(path: Path | None, text: str | None = None) -> dict[str, Any]:
    raw = yaml.safe_load(text if text is not None else path.read_text())  # type: ignore[union-attr]
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise FootdataError(f"links file {path}: expected a mapping at the top level")
    return raw


def load_overrides() -> Overrides:
    """The shipped ``links.yaml``, then the user's file (which wins)."""
    files = [_read(None, resources.files("footdata").joinpath("links.yaml").read_text("utf-8"))]
    user = _user_links or (
        Path(os.environ["FOOTDATA_LINKS"]) if os.environ.get("FOOTDATA_LINKS") else None
    )
    if user is not None:
        if not user.is_file():
            raise FootdataError(f"links file not found: {user}")
        files.append(_read(user))
    out = Overrides()
    for raw in files:
        for canonical, names in (raw.get("teams") or {}).items():
            canon = slug(str(canonical))
            for n in [canonical, *(names or [])]:
                out.aliases[slug(str(n))] = canon
        for section in ("matches", "players"):
            for item in raw.get(section) or []:
                a, b = str(item["a"]), str(item["b"])
                pair = frozenset((a, b))
                if item.get("forbid"):
                    out.forbid.add(pair)
                    for x, y in ((a, b), (b, a)):
                        if out.force.get(x) == y:
                            del out.force[x]
                else:
                    out.forbid.discard(pair)
                    for x in (a, b):  # a later (user) link replaces an earlier one
                        old = out.force.pop(x, None)
                        if old is not None:
                            out.force.pop(old, None)
                    out.force[a], out.force[b] = b, a
    return out


# --------------------------------------------------------------------------- names


def _tokens(name: str, ignore: frozenset[str] = frozenset()) -> list[str]:
    return [t for t in slug(name).split("-") if t and t not in ignore]


def _token_sim(x: str, y: str) -> float:
    if x == y:
        return 1.0
    short, long_ = sorted((x, y), key=len)
    if len(short) == 1:  # an initial: "L." ~ "Lionel"
        return 0.7 if long_.startswith(short) else 0.0
    if len(short) >= 3 and long_.startswith(short):  # "Ath" ~ "Athletic", "Man" ~ "Manchester"
        return 0.9
    r = SequenceMatcher(None, x, y).ratio()  # "Waad" ~ "Waed", "Munchen" ~ "Munich"
    return r if r >= 0.75 else 0.0


def name_score(x: str, y: str, ignore: frozenset[str] = frozenset()) -> float:
    """0-1 similarity of two names, order-free and accent-blind.

    Every token of the shorter name looks for its best partner in the longer one, where
    adjacent tokens may be joined ("ALSHEEB" ~ "Al Sheeb"). Initials count 0.7, a prefix
    of three letters or more 0.9, a close spelling its difflib ratio. Tokens of the longer
    name that nothing matched lower the score, so a one-word name doesn't match every
    name containing it ("Athletic" vs "Ath Madrid": 0.72; "Man City" vs "Manchester
    City": 0.95; "Lionel Messi" vs "Lionel Andrés Messi Cuccittini": 0.8).
    """
    tx, ty = _tokens(x, ignore) or _tokens(x), _tokens(y, ignore) or _tokens(y)
    if not tx or not ty:
        return 0.0
    return (
        max(_directed(tx, ty), _directed(ty, tx))
        if len(tx) == len(ty)
        else (_directed(tx, ty) if len(tx) < len(ty) else _directed(ty, tx))
    )


def _directed(short: list[str], long_: list[str]) -> float:
    pieces = [(u, {k}) for k, u in enumerate(long_)] + [
        (long_[k] + long_[k + 1], {k, k + 1}) for k in range(len(long_) - 1)
    ]
    covered: set[int] = set()
    total = 0.0
    for t in short:
        # ties go to a piece not yet used ("Murillo Murillo" covers both)
        sim, used = max(
            ((_token_sim(t, u), ks) for u, ks in pieces),
            key=lambda p: (p[0], not (p[1] & covered)),
        )
        total += sim
        if sim > 0:
            covered |= used
    # the shorter name written in more pieces: "Al Rawi" against "ALRAWI"
    for k in range(len(short) - 1):
        joined = short[k] + short[k + 1]
        for j, u in enumerate(long_):
            if _token_sim(joined, u) == 1.0:
                covered.add(j)
    base = total / len(short)
    return base * (0.6 + 0.4 * len(covered) / len(long_))


def team_name_score(x: str, y: str) -> float:
    return name_score(x, y, _CLUB_WORDS)


# --------------------------------------------------------------------------- matches + teams


@dataclass
class _Side:
    source: str
    matches: pd.DataFrame  # fd.matches() frame
    names: dict[str, str]  # team id -> name

    @classmethod
    def load(cls, source: str, competition: str, season: str | int) -> _Side:
        from footdata import matches

        m = matches(source, competition, season).copy()
        for side in ("home", "away"):
            ids = m[f"{side}_team_id"]
            m[f"{side}_tid"] = ids.where(ids.notna(), "name:" + m[f"{side}_team"]).astype(str)
        names: dict[str, str] = {}
        for side in ("home", "away"):
            names.update(zip(m[f"{side}_tid"], m[f"{side}_team"].astype(str), strict=True))
        return cls(source, m.reset_index(drop=True), names)


def _team_links(a: _Side, b: _Side, ov: Overrides) -> dict[str, tuple[str, str]]:
    """team id in ``a`` -> (team id in ``b``, method)."""
    links: dict[str, tuple[str, str]] = {}
    taken: set[str] = set()

    def add(ta: str, tb: str, method: str) -> None:
        links[ta] = (tb, method)
        taken.add(tb)

    # 1. forced links, then identical keys (after aliases)
    for ta in a.names:
        tb = ov.force.get(ta)
        if tb in b.names and tb not in taken:
            add(ta, tb, "override")
    keys_b = defaultdict(list)
    for tb, name in b.names.items():
        keys_b[ov.key(name)].append(tb)
    for ta, name in a.names.items():
        if ta in links:
            continue
        k = ov.key(name)
        cands = [t for t in keys_b.get(k, []) if t not in taken]
        if len(cands) == 1 and not _forbidden(ov, ta, cands[0]):
            method = "exact" if slug(name) == slug(b.names[cands[0]]) else "alias"
            add(ta, cands[0], method)

    # 2. names that clearly agree, mutual best
    def seed_names() -> None:
        free_a = [t for t in a.names if t not in links]
        free_b = [t for t in b.names if t not in taken]
        if not free_a or not free_b:
            return
        score = {(x, y): team_name_score(a.names[x], b.names[y]) for x in free_a for y in free_b}
        best_a = {x: max(free_b, key=lambda y: score[x, y]) for x in free_a}
        best_b = {y: max(free_a, key=lambda x: score[x, y]) for y in free_b}
        for x, y in best_a.items():
            if (
                best_b[y] == x
                and score[x, y] >= TEAM_NAME_SEED
                and y not in taken
                and not _forbidden(ov, x, y)
            ):
                # a runner-up as good, on either side, means the name doesn't decide it
                rival = max(
                    [score[x, z] for z in free_b if z != y]
                    + [score[z, y] for z in free_a if z != x],
                    default=0.0,
                )
                if rival < score[x, y] - 0.05:
                    add(x, y, "name")

    seed_names()

    # 3. learn the rest from the fixtures
    da = a.matches[a.matches["date"].notna()]
    db = b.matches[b.matches["date"].notna()]
    by_team_b: dict[str, list[tuple[pd.Timestamp, str]]] = defaultdict(list)
    for d, h, w in zip(db["date"], db["home_tid"], db["away_tid"], strict=True):
        by_team_b[h].append((d, w))
        by_team_b[w].append((d, h))
    played_a = Counter(list(da["home_tid"]) + list(da["away_tid"]))
    relaxed = False  # after stalling: one vote is enough if nothing contradicts it
    while True:
        votes: dict[str, Counter[str]] = defaultdict(Counter)
        for d, h, w in zip(da["date"], da["home_tid"], da["away_tid"], strict=True):
            for known, other in ((h, w), (w, h)):
                if known not in links or other in links:
                    continue
                opp = [o for dd, o in by_team_b[links[known][0]] if abs(dd - d) <= DATE_TOLERANCE]
                if len(opp) == 1 and opp[0] not in taken:
                    votes[other][opp[0]] += 1
        new = 0
        claims: dict[str, list[str]] = defaultdict(list)  # b team -> a teams voting for it
        top_for_b: dict[str, tuple[int, str]] = {}
        for ta, c in votes.items():
            for tb in c:
                claims[tb].append(ta)
            tb, n = c.most_common(1)[0]
            if top_for_b.get(tb, (0, ""))[0] < n:
                top_for_b[tb] = (n, ta)
        for ta, c in votes.items():
            tb, n = c.most_common(1)[0]
            need = 1 if relaxed else min(2, played_a[ta])
            unanimous = len(c) == 1 and claims[tb] == [ta]
            if (
                n >= need
                and n >= 0.8 * sum(c.values())
                and (unanimous or not relaxed)
                and top_for_b[tb][1] == ta
                and tb not in taken
                and not _forbidden(ov, ta, tb)
            ):
                add(ta, tb, "learned")
                new += 1
        if new:
            relaxed = False
            continue
        before = len(links)
        seed_names()  # fewer candidates left: a name may now be unambiguous
        if len(links) > before:
            continue
        if relaxed:
            break
        relaxed = True
    # 4. one team left on each side, both playing: they are each other
    free_a = [t for t in a.names if t not in links]
    free_b = [t for t in b.names if t not in taken]
    if len(free_a) == 1 and len(free_b) == 1 and not _forbidden(ov, free_a[0], free_b[0]):
        add(free_a[0], free_b[0], "learned")
    return links


def _forbidden(ov: Overrides, x: str, y: str) -> bool:
    return frozenset((x, y)) in ov.forbid


def _pair_matches(
    a: _Side, b: _Side, teams: dict[str, tuple[str, str]], ov: Overrides
) -> pd.DataFrame:
    ma, mb = a.matches, b.matches
    rows: list[dict[str, Any]] = []
    used_a: set[int] = set()
    used_b: set[int] = set()
    index_b = {mid: i for i, mid in enumerate(mb["match_id"])}

    def take(i: int, j: int, method: str) -> None:
        ra, rb = ma.iloc[i], mb.iloc[j]
        home_b = teams.get(ra["home_tid"], ("", ""))[0]
        rows.append(
            {
                "match_id_a": ra["match_id"],
                "match_id_b": rb["match_id"],
                "date_a": ra["date"],
                "date_b": rb["date"],
                "home_a": ra["home_team"],
                "away_a": ra["away_team"],
                "home_b": rb["home_team"],
                "away_b": rb["away_team"],
                "swapped": bool(home_b and home_b == rb["away_tid"]),
                "method": method,
            }
        )
        used_a.add(i)
        used_b.add(j)

    for i, mid in enumerate(ma["match_id"]):
        j = index_b.get(ov.force.get(mid, ""))
        if j is not None and j not in used_b:
            take(i, j, "override")

    pair_b: dict[frozenset[str], list[int]] = defaultdict(list)
    for j, (h, w) in enumerate(zip(mb["home_tid"], mb["away_tid"], strict=True)):
        pair_b[frozenset((h, w))].append(j)

    def candidates(i: int) -> list[int]:
        h, w = ma.at[i, "home_tid"], ma.at[i, "away_tid"]
        if h not in teams or w not in teams:
            return []
        key = frozenset((teams[h][0], teams[w][0]))
        mid = ma.at[i, "match_id"]
        return [
            j
            for j in pair_b.get(key, [])
            if j not in used_b and not _forbidden(ov, mid, mb.at[j, "match_id"])
        ]

    # dated pairs: nearest date within the tolerance, closest first
    options = []
    for i in range(len(ma)):
        if i in used_a or pd.isna(ma.at[i, "date"]):
            continue
        for j in candidates(i):
            if pd.notna(mb.at[j, "date"]):
                gap = abs(mb.at[j, "date"] - ma.at[i, "date"])
                if gap <= DATE_TOLERANCE:
                    options.append((gap, i, j))
    for _, i, j in sorted(options, key=lambda o: (o[0], o[1], o[2])):
        if i not in used_a and j not in used_b:
            take(i, j, "date")
    # undated (either side): the same two teams, if only one such match is left
    for i in range(len(ma)):
        if i in used_a:
            continue
        cands = [j for j in candidates(i) if pd.isna(ma.at[i, "date"]) or pd.isna(mb.at[j, "date"])]
        if len(cands) == 1 and len(candidates(i)) == 1:
            take(i, cands[0], "teams")
    return pd.DataFrame(rows, columns=list(schema.MATCH_LINK_COLUMNS))


def _check_scores(pairs: pd.DataFrame, a: _Side, b: _Side) -> list[str]:
    sa = a.matches.set_index("match_id")[["home_score", "away_score"]]
    sb = b.matches.set_index("match_id")[["home_score", "away_score"]]
    bad = []
    for ma, mb, swapped in zip(
        pairs["match_id_a"], pairs["match_id_b"], pairs["swapped"], strict=True
    ):
        x, y = sa.loc[ma], sb.loc[mb]
        if x.isna().any() or y.isna().any():
            continue
        other = (
            (y["away_score"], y["home_score"]) if swapped else (y["home_score"], y["away_score"])
        )
        if (x["home_score"], x["away_score"]) != other:
            bad.append(f"{ma} ~ {mb}")
    return bad


def _label(
    df: pd.DataFrame, kind: str, a: str, b: str, competition: str, season: str
) -> pd.DataFrame:
    df = schema.conform(df, kind)
    schema.validate(df, kind)
    cat = load_catalog()
    df.attrs.update(
        {
            "sources": (a, b),
            "licence": {s: cat.source(s).licence for s in (a, b)},
            "schema_version": schema.SCHEMA_VERSION,
            "competition": competition,
            "season": season,
            "kind": kind,
        }
    )
    return df


def _link(
    a: str, b: str, competition: str, season: str | int
) -> tuple[_Side, _Side, dict[str, tuple[str, str]], pd.DataFrame, Overrides]:
    if a == b:
        raise FootdataError("link two different sources (a == b)")
    ov = load_overrides()
    sa, sb = _Side.load(a, competition, season), _Side.load(b, competition, season)
    teams = _team_links(sa, sb, ov)
    pairs = _pair_matches(sa, sb, teams, ov)
    return sa, sb, teams, pairs, ov


def link_matches(a: str, b: str, competition: str, season: str | int) -> pd.DataFrame:
    """Pair source ``a``'s matches with source ``b``'s for one competition-season.

    One row per linked match: ``match_id_a, match_id_b, date_a, date_b, home_a, away_a,
    home_b, away_b, swapped, method`` (``date``: same teams within a day; ``teams``: one
    side has no date, the two teams met once; ``override``: from a links file).
    ``swapped`` means the sources list home and away the other way round. Matches left
    unlinked are in ``attrs["unlinked_a"]`` / ``attrs["unlinked_b"]`` (with a warning when
    both sources cover the same matches); linked pairs whose scores differ in
    ``attrs["score_mismatch"]``.
    """
    sa, sb, _, pairs, _ = _link(a, b, competition, season)
    entry = load_catalog().resolve(a, competition, season)
    out = _label(pairs, "match_links", a, b, entry.competition, entry.season)
    un_a = sorted(set(sa.matches["match_id"]) - set(pairs["match_id_a"]))
    un_b = sorted(set(sb.matches["match_id"]) - set(pairs["match_id_b"]))
    mismatch = _check_scores(pairs, sa, sb)
    out.attrs.update({"unlinked_a": un_a, "unlinked_b": un_b, "score_mismatch": mismatch})
    if un_a and un_b:
        warnings.warn(
            f"{a}~{b}: {len(un_a)} of {len(sa.matches)} {a} matches and {len(un_b)} of "
            f"{len(sb.matches)} {b} matches unlinked (attrs['unlinked_a'/'unlinked_b']): "
            f"{un_a[:3]} ~ {un_b[:3]}",
            stacklevel=2,
        )
    if mismatch:
        warnings.warn(
            f"{a}~{b}: scores differ in {len(mismatch)} linked matches: {mismatch[:3]}",
            stacklevel=2,
        )
    return out


def link_teams(a: str, b: str, competition: str, season: str | int) -> pd.DataFrame:
    """Pair source ``a``'s teams with source ``b``'s: ``team_id_a, team_id_b, name_a,
    name_b, matches, method``.

    ``method``: ``exact`` (same name, accents folded), ``alias`` (links file), ``name``
    (names clearly agree), ``learned`` (from the fixture list), ``override``. ``matches``
    counts the linked matches the two teams appear in together.
    """
    sa, sb, teams, pairs, _ = _link(a, b, competition, season)
    entry = load_catalog().resolve(a, competition, season)
    count: Counter[tuple[str, str]] = Counter()
    ids_a = sa.matches.set_index("match_id")[["home_tid", "away_tid"]]
    for mid in pairs["match_id_a"]:
        for t in ids_a.loc[mid]:
            if t in teams:
                count[t, teams[t][0]] += 1
    rows = [
        {
            "team_id_a": ta,
            "team_id_b": tb,
            "name_a": sa.names[ta],
            "name_b": sb.names[tb],
            "matches": count[ta, tb],
            "method": method,
        }
        for ta, (tb, method) in sorted(teams.items(), key=lambda kv: sa.names[kv[0]])
    ]
    df = pd.DataFrame(rows, columns=list(schema.TEAM_LINK_COLUMNS))
    for col in ("team_id_a", "team_id_b"):
        dup = df[col][df[col].duplicated()]
        if len(dup):
            raise FootdataError(f"{a}~{b}: {col} linked twice: {sorted(set(dup))}")
    out = _label(df, "team_links", a, b, entry.competition, entry.season)
    out.attrs["unlinked_a"] = sorted(sa.names[t] for t in set(sa.names) - set(teams))
    out.attrs["unlinked_b"] = sorted(
        sb.names[t] for t in set(sb.names) - {tb for tb, _ in teams.values()}
    )
    return out


# --------------------------------------------------------------------------- players


def _squads(
    source: str, competition: str, season: str | int, ids: list[str], progress: bool
) -> pd.DataFrame:
    """Matchday squads: line-ups, or the players in a source's shots (Understat)."""
    from footdata import load

    try:
        lu = load(source, competition, season, kind="lineups", match_ids=ids, progress=progress)
        return lu[["match_id", "team_id", "team_name", "player_id", "player_name", "jersey_no"]]
    except NotAvailableError:
        pass
    try:
        sh = load(source, competition, season, kind="shots", match_ids=ids, progress=progress)
    except NotAvailableError:
        raise NotAvailableError(
            f"{source} has neither line-ups nor shots: no players to link"
        ) from None
    out = sh[["match_id", "team_id", "team_name", "player_id", "player_name"]].dropna(
        subset=["player_id"]
    )
    out = out.drop_duplicates(["match_id", "player_id"]).assign(jersey_no=pd.NA)
    return out.astype({"jersey_no": "Int64"})


def _pair_squad(pa: pd.DataFrame, pb: pd.DataFrame) -> list[tuple[int, int, str]]:
    """Row positions in ``pa``/``pb`` (one team, one match) that are the same player."""
    out: list[tuple[int, int, str]] = []
    free_a, free_b = set(range(len(pa))), set(range(len(pb)))
    ja, jb = pa["jersey_no"].tolist(), pb["jersey_no"].tolist()
    if pa["jersey_no"].notna().any() and pb["jersey_no"].notna().any():
        ca = Counter(x for x in ja if pd.notna(x))
        cb = Counter(x for x in jb if pd.notna(x))
        where_b = {x: k for k, x in enumerate(jb) if pd.notna(x) and cb[x] == 1}
        for i, x in enumerate(ja):
            if pd.notna(x) and ca[x] == 1 and x in where_b:
                out.append((i, where_b[x], "shirt"))
                free_a.discard(i)
                free_b.discard(where_b[x])
    na, nb = pa["player_name"].tolist(), pb["player_name"].tolist()
    scored = sorted(
        (
            (name_score(str(na[i]), str(nb[j])), i, j)
            for i in free_a
            for j in free_b
            if pd.notna(na[i]) and pd.notna(nb[j])
        ),
        reverse=True,
    )
    for s, i, j in scored:
        if s < PLAYER_NAME_MIN:
            break
        if i in free_a and j in free_b:
            out.append((i, j, "name"))
            free_a.discard(i)
            free_b.discard(j)
    # same-size squads with one player left on each side: the same player spelt apart
    # ("Hyeon-Woo Jo" / "Hyun-Woo Cho"); the season roll-up checks it repeats
    if len(pa) == len(pb) and len(free_a) == 1 and len(free_b) == 1:
        out.append((free_a.pop(), free_b.pop(), "last"))
    return out


def link_players(
    a: str,
    b: str,
    competition: str,
    season: str | int,
    match_ids: Iterable[str] | Literal["all"] | None = None,
    progress: bool = True,
) -> pd.DataFrame:
    """Pair source ``a``'s players with source ``b``'s, from the line-ups of linked matches.

    ``match_ids`` (from either source) picks the matches; ``"all"`` uses every linked
    match and must be asked for, as it loads two line-ups per match. Within a match,
    players join on team and shirt number where both sources print one (``shirt``), else
    on names within the team (``name``). One row per player of ``a``: ``player_id_a,
    player_id_b, name_a, name_b, team_id_a, team_id_b, matches`` (matches where this
    pairing was seen), ``agree`` (its share of the matches the player was paired in) and
    ``method``. Players paired differently in some matches, or two players of ``a``
    claiming the same player of ``b``, are listed in ``attrs["conflicts"]``.
    """
    sa, sb, teams, pairs, ov = _link(a, b, competition, season)
    entry = load_catalog().resolve(a, competition, season)
    if match_ids is None:
        raise FootdataError(
            f"{a}~{b} {entry.competition} {entry.season}: {len(pairs)} linked matches. "
            "Pass match_ids=[...] (ids of either source) or match_ids='all' "
            f"(loads {2 * len(pairs)} line-ups)."
        )
    if not (isinstance(match_ids, str) and match_ids == "all"):
        wanted = {str(m) for m in ([match_ids] if isinstance(match_ids, str) else match_ids)}
        pairs = pairs[pairs["match_id_a"].isin(wanted) | pairs["match_id_b"].isin(wanted)]
        missing = wanted - set(pairs["match_id_a"]) - set(pairs["match_id_b"])
        if missing:
            raise FootdataError(f"{a}~{b}: not linked matches: {sorted(missing)[:5]}")
    if progress:
        print(f"{a}~{b}: line-ups of {len(pairs)} linked matches", file=sys.stderr)
    ids_a, ids_b = pairs["match_id_a"].tolist(), pairs["match_id_b"].tolist()
    qa = _squads(a, competition, season, ids_a, progress) if ids_a else None
    qb = _squads(b, competition, season, ids_b, progress) if ids_b else None
    team_b = {ta: tb for ta, (tb, _) in teams.items()}

    rows = []
    if qa is not None and qb is not None:
        ga, gb = dict(tuple(qa.groupby("match_id"))), dict(tuple(qb.groupby("match_id")))
        for ma, mb in zip(ids_a, ids_b, strict=True):
            xa, xb = ga.get(ma), gb.get(mb)
            if xa is None or xb is None:
                continue
            for ta, da in xa.groupby("team_id"):
                db = xb[xb["team_id"] == team_b.get(str(ta))]
                if db.empty:
                    continue
                da, db = da.reset_index(drop=True), db.reset_index(drop=True)
                for i, j, method in _pair_squad(da, db):
                    rows.append(
                        {
                            "player_id_a": da.at[i, "player_id"],
                            "player_id_b": db.at[j, "player_id"],
                            "name_a": da.at[i, "player_name"],
                            "name_b": db.at[j, "player_name"],
                            "team_id_a": str(ta),
                            "team_id_b": team_b[str(ta)],
                            "method": method,
                        }
                    )
    per_match = pd.DataFrame(
        rows,
        columns=[
            "player_id_a",
            "player_id_b",
            "name_a",
            "name_b",
            "team_id_a",
            "team_id_b",
            "method",
        ],
    )
    out, conflicts = _season_players(per_match, ov)
    df = _label(out, "player_links", a, b, entry.competition, entry.season)
    df.attrs["conflicts"] = conflicts
    df.attrs["matches_linked"] = len(pairs)
    df.attrs["pairings"] = len(per_match)  # player-match pairs before the season roll-up
    return df


def _season_players(per_match: pd.DataFrame, ov: Overrides) -> tuple[pd.DataFrame, pd.DataFrame]:
    cols = list(schema.PLAYER_LINK_COLUMNS)
    if per_match.empty:
        return pd.DataFrame(columns=cols), pd.DataFrame(columns=cols)
    g = per_match.groupby(["player_id_a", "player_id_b"], sort=False)
    counts = g.size().rename("matches").reset_index()
    first = g.first().reset_index()
    method = g["method"].agg(lambda s: s.mode().iloc[0]).rename("method").reset_index()
    pairs = counts.merge(first.drop(columns="method"), on=["player_id_a", "player_id_b"]).merge(
        method, on=["player_id_a", "player_id_b"]
    )
    total = per_match.groupby("player_id_a").size()
    pairs["agree"] = pairs["matches"] / pairs["player_id_a"].map(total)
    pairs = pairs.sort_values(["matches", "agree"], ascending=False, kind="stable")
    best = pairs.drop_duplicates("player_id_a")
    # one-to-one: a player of b keeps the player of a seen with it most often
    keep = best.drop_duplicates("player_id_b")
    conflicts = pairs[pairs["agree"] < 1].copy()
    conflicts = pd.concat([conflicts, best[~best.index.isin(keep.index)]]).drop_duplicates()
    keep = keep.copy()
    for pid_a in list(keep["player_id_a"]):
        forced = ov.force.get(pid_a)
        if forced is not None:
            keep.loc[keep["player_id_a"] == pid_a, ["player_id_b", "method"]] = [forced, "override"]
    keep = keep[
        [
            not _forbidden(ov, x, y)
            for x, y in zip(keep["player_id_a"], keep["player_id_b"], strict=True)
        ]
    ]
    keep = keep.sort_values(["team_id_a", "name_a"], kind="stable")
    return keep[cols].reset_index(drop=True), conflicts[cols].reset_index(drop=True)
