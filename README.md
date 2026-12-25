# footdata

One consistent interface to free football (soccer) data sources. Switch provider by
changing a single argument; the columns, dtypes and coordinates stay the same.

Built on [kloppy](https://kloppy.pysport.org) for parsing.
- **Events:** StatsBomb open data, the Wyscout public dataset, Impect open data, IDSSE.
- **Tracking:** IDSSE (DFL/Sportec), Metrica sample data, PFF FC World Cup 2022 (from your
  own download).
- **Stats & results:** football-data.co.uk (results, team stats, odds), Understat (shots
  with xG, team xG; optional extra), openfootball (fixtures and results, CC0: World Cups
  since 1930 and about 30 leagues, among them the Botola, MLS and the Champions League).
- **Match reports:** FIFA's post-match summary reports for all 64 World Cup 2022 matches,
  read from the PDFs (line breaks, phases of play, physical data, passing networks, ...;
  optional extra).

## Install

```bash
# local development (Python 3.11+)
uv venv --python 3.12 && uv pip install -e ".[dev]"
# or: python -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

In Google Colab:

```python
%pip install -q "git+https://github.com/nyeosus/footdata.git"
```

Understat needs the optional extra (it installs [soccerdata](https://github.com/probberechts/soccerdata),
which brings selenium and a TLS client that downloads a native library on first use):
`pip install "footdata[scrapers] @ git+https://github.com/nyeosus/footdata.git"`.
FIFA's reports need the extra `pdf` ([pypdfium2](https://github.com/pypdfium2-team/pypdfium2),
PDFium's Python binding): `pip install "footdata[pdf] @ git+https://github.com/nyeosus/footdata.git"`.

## Colab notebook

[`notebooks/colab_quickstart.ipynb`](notebooks/colab_quickstart.ipynb) walks through the
API, runs the same analysis on three event sources, looks at Morocco's 2018 and 2022
World Cups (results, xG, a shot map, 360 freeze frames and GIFs), and animates Musiala's
title-winning goal from IDSSE tracking with every player numbered. In Colab: *File →
Upload notebook*, then run all.

## Quick start

```python
import footdata as fd

fd.available()  # every source / competition / season
m = fd.matches("statsbomb", "World Cup", "2018")  # match list only, no event data

ev = fd.load("statsbomb", "World Cup", "2018", match_ids=m.match_id[:3])
ev = fd.load("wyscout", "World Cup", "2018", match_ids="all")  # same columns

shots = ev[ev.event_type == "SHOT"].groupby(["match_id", "team_name"], observed=True).size()
print(ev.attrs["licence"])
```

- `match_ids` is required. Pass ids from `fd.matches()` (`"statsbomb:7525"` or `7525`),
  or `"all"` for the whole competition-season (shows progress).
- Competition and season names accept aliases: `"La Liga"`, `"laliga"` and `"Spain"` work,
  and so do `"2015/16"`, `"2015/2016"` and `"15/16"`. Tournaments use the year: `"2018"`.
- Read the `coverage` column of `fd.available()` before treating results as
  league-wide. For example, StatsBomb La Liga is complete only for 2015/16; other seasons
  are mostly Barça matches.

## What each match gives you

| kind | how | one row per | sources |
|---|---|---|---|
| matches | `fd.matches(source, competition, season)` | match: date, teams, **team ids, score, shootout** | all |
| events | `fd.load(..., kind="events")` | on-ball event | StatsBomb, Wyscout, Impect, IDSSE, Metrica (game 3) |
| freeze_frames | `fd.load(..., kind="freeze_frames")` | player visible at an event (360) | StatsBomb seasons with 360 |
| lineups | `fd.load(..., kind="lineups")` | matchday-squad player | StatsBomb, Wyscout, Impect, IDSSE, PFF, FIFA |
| tracking | `fd.load(..., kind="tracking", period=, start_s=, end_s=)` | player/ball per frame | IDSSE, Metrica, PFF |
| shots | `fd.load(..., kind="shots")` | shot: minute, outcome, x/y, **xg**, body part, situation | every event source (derived from events), Understat, FIFA |
| team_stats | `fd.load(..., kind="team_stats")` | team per match: goals, shots, corners, cards, xG, PPDA | football-data, Understat, FIFA |
| team_metrics | `fd.load(..., kind="team_metrics")` | printed team figure (section, metric, split) | FIFA |
| player_metrics | `fd.load(..., kind="player_metrics")` | printed player figure (section, metric, split) | FIFA |
| odds | `fd.load(..., kind="odds")` | bookmaker × market × selection | football-data |

```python
m = fd.matches("statsbomb", "World Cup", "2018")
lu = fd.load("statsbomb", "World Cup", "2018", kind="lineups", match_ids=m.match_id[:1])
ev = fd.load("statsbomb", "World Cup", "2018", match_ids=m.match_id[:1])
ev = ev.merge(lu[["player_id", "jersey_no", "position_group"]], on="player_id", how="left")
home_goals = m.set_index("match_id").loc[ev.match_id.iloc[0], "home_score"]
```

- **Matches:** `home_team_id` / `away_team_id` join to `events.team_id`. `home_score` /
  `away_score` are the result after extra time, excluding any shootout; `home_penalties` /
  `away_penalties` are the shootout. Not every source records them:
  - StatsBomb has scores but no shootout. To count a shootout, use goals in `period == 5`
    events.
  - Wyscout has both.
  - IDSSE scores come from its match information.
  - Impect, PFF and Metrica have no scores (`<NA>`).
- **Lineups:** columns `team_id, team_name, side, player_id, player_name, jersey_no,
  is_starter, position` (the provider's label) and `position_group` (GK / DEF / MID / FWD).
  `player_id` joins to events (and to tracking for PFF and IDSSE).
  - Wyscout has no shirt numbers or match positions, so `position` is the player's
    general role.
  - Metrica has no lineups.
  - Minutes played aren't included yet.

## Stats & results

```python
fd.available("football-data")  # 12 leagues, 1993/94 to the current season
m = fd.matches("football-data", "Premier League", "2017/18")
ts = fd.load("football-data", "Premier League", "2017/18", kind="team_stats", match_ids="all")
odds = fd.load("football-data", "Premier League", "2017/18", kind="odds", match_ids=m.match_id[:10])

sb = fd.matches("statsbomb", "La Liga", "2015/16")
sh = fd.load("statsbomb", "La Liga", "2015/16", kind="shots", match_ids=sb.match_id[:5])
us = fd.matches("understat", "La Liga", "2015/16")  # needs footdata[scrapers]
sh = fd.load(
    "understat", "La Liga", "2015/16", kind="shots", match_ids=us.match_id[:5]
)  # same columns

wc = fd.matches("openfootball", "World Cup", "1930")  # results back to 1930 (match lists only)
```

- **shots** (`match_id, shot_id, source, period, minute, timestamp_s, team_id, team_name,
  player_id, player_name, outcome, x, y, xg, body_part, situation, extra`): every source
  with events offers them. `xg` comes from StatsBomb, IDSSE (DFL's model) and Understat;
  Wyscout and Impect have none (`<NA>`). Understat records minutes only, so its `period`
  and `timestamp_s` are `<NA>`. `situation` is `open_play`, `corner` (incl. play after a
  corner), `set_piece`, `free_kick` (direct) or `penalty`.
- **team_stats**: one row per team per match; a statistic the source lacks is `<NA>`.
  football-data's early seasons have results only; statistics and bookmakers vary by
  season.
- **odds**: long format (`bookmaker, market, selection, line, odds, is_closing`);
  `market` is `1x2`, `over_under` (line 2.5) or `asian_handicap` (line = home handicap).
- Seasons still being played are refreshed from the source at most every 12 hours. A file
  downloaded before its season ended is fetched once more afterwards; then it is kept.
  `match_ids="all"` leaves out fixtures not played yet.
- football-data and openfootball have no ids: footdata builds them from division, date and
  team names (`footballdata:E0-20170811-arsenal-leicester`). Matching ids across sources
  is phase 5.

## FIFA post-match reports (World Cup 2022)

```python
m = fd.matches("fifa", "World Cup", "2022")  # 64 matches: fifa:wc2022-m01 ... m64
mar = m[(m.home_team == "Morocco") | (m.away_team == "Morocco")].match_id
tm = fd.load("fifa", "World Cup", "2022", kind="team_metrics", match_ids=mar)
pm = fd.load("fifa", "World Cup", "2022", kind="player_metrics", match_ids=mar)
pm[(pm.section == "Physical Data") & (pm.metric == "Top Speed")]
```

- One PDF per match (~5 MB), downloaded once and read with pypdfium2 (about 0.2 s each).
  The parser checks each table's printed header and raises a `SchemaError` naming the
  page if a layout differs; the cover's match number and score must equal the catalogue.
- **team_metrics / player_metrics** (long format): `section` and `metric` are FIFA's
  headings, `split` a breakdown (zone, phase, receiver, "On Target"...), `value` the
  number (`54%` → 54 with `unit` `pct`), `raw` the cell as printed and `page` where to
  find it. Sections: key statistics, phases of play, defensive pressure, line breaks,
  passing networks (`metric` "Passes To", `split` the receiver), crosses, offering to
  receive, defensive actions, in/out of possession, physical data, line-ups.
  Pages that only draw charts are skipped.
- **shots** are FIFA's attempts at goal: minute (straight through extra time, so `period`
  is `<NA>`), player, outcome, body part and delivery; no location or xG. FIFA's own
  outcome string is kept in `extra`.
- **team_stats**: goals, shots, shots on target; the rest of the key statistics go in
  `extra`. **lineups**: squads from the "Teams" page.
- Ids: `fifa:wc2022-m51` (FIFA match number), `fifa:MAR`, `fifa:MAR-19` (team code +
  shirt; the reports print no player ids). `fd.link_players("statsbomb", "fifa", ...)`
  joins StatsBomb on team + `jersey_no`.

## Linking sources

Ids are namespaced by source, so two providers' frames don't join by themselves. The
linker pairs them from the data footdata already has:

```python
ml = fd.link_matches("statsbomb", "fifa", "World Cup", "2022")  # match_id_a ~ match_id_b
tl = fd.link_teams("footballdata", "wyscout", "Premier League", "2017/18")
pl = fd.link_players("statsbomb", "wyscout", "World Cup", "2018", match_ids="all")

# Morocco's PFF games without typing PFF ids
sb = fd.matches("statsbomb", "World Cup", "2022")
mar = sb[(sb.home_team == "Morocco") | (sb.away_team == "Morocco")].match_id
pff_ids = fd.link_matches("statsbomb", "pff", "World Cup", "2022").set_index("match_id_a")
pff_ids = pff_ids.loc[pff_ids.index.intersection(mar), "match_id_b"]
```

- **Matches** come from the two match lists only (cheap): same two teams, dates within a
  day (time zones), home and away in either order (`swapped`: neutral venues). Scores are
  compared where both sources have them; unlinked matches are in `attrs["unlinked_a"]` /
  `attrs["unlinked_b"]` with a warning.
- **Teams**: names that clearly agree (accents folded, aliases, `Man City` ~ `Manchester
  City`) link first; the fixture list teaches the rest (`Ath Madrid` plays Barcelona on
  the day StatsBomb's `Atlético Madrid` does). `method` says which rule linked each row.
- **Players** need line-ups, so like `fd.load` they take `match_ids` (or `"all"`): shirt
  numbers within the linked team where both sources print them, else names (accents and
  spelling variants tolerated), then one link per player for the season with `agree`
  (share of matches that agree) and `attrs["conflicts"]`.
- Corrections go in your own YAML file (`fd.set_links_file(path)` or `FOOTDATA_LINKS`),
  which wins over the shipped `links.yaml`:

  ```yaml
  teams: {south-korea: [korea-republic]}                  # aliases (slugged names)
  matches: [{a: "pff:10512", b: "statsbomb:3869486"}]     # force a link
  players: [{a: "fifa:QAT-1", b: "statsbomb:1234", forbid: true}]  # block one
  ```

See `docs/phase5-links.md` for the rules and the checks on real data.

## Canonical events schema

| column | dtype | notes |
|---|---|---|
| `match_id`, `event_id`, `team_id`, `player_id` | string | namespaced by source: `"statsbomb:7525"` |
| `source` | category | |
| `period` | Int64 | 1, 2 (3, 4 extra time; 5 shootout) |
| `timestamp_s` | float64 | seconds since the **start of the period** |
| `team_name`, `player_name` | string | |
| `event_type` | category | kloppy generic types: `PASS`, `SHOT`, `CARRY`, `DUEL`, ... |
| `outcome` | category | kloppy results, lower-case: `complete`, `incomplete`, `goal`, `saved`, `blocked`, `off_target`, `post`, `won`, `lost`, ... |
| `x`, `y`, `end_x`, `end_y` | float64 | metres on a 105 x 68 pitch, origin bottom-left, every team attacking left to right |
| `extra` | string | the provider's raw event as JSON (expand with `fd.expand_extra`) |

Every frame carries `df.attrs["source"]`, `["licence"]`, `["attribution"]` and
`["schema_version"]`. StatsBomb seasons with 360 data also offer
`kind="freeze_frames"`; other kinds raise `fd.NotAvailableError`.

**Known limitations**
- Metre coordinates are approximate for providers whose native grid isn't to scale
  (StatsBomb 120 x 80, Wyscout 0–100 %). Don't over-read distances.
- Impect: shot end points are projected far beyond the goal, so `end_x`/`end_y` are
  empty for Impect shots (the raw value is in `extra`). Impect shots have no `blocked`
  outcome.
- About 2% of raw StatsBomb 360 frames are mirrored relative to their event (mostly duels,
  fouls won, receipts, dribbles). footdata detects them by the actor's position and rotates
  them back, so every freeze frame matches its event's orientation.
- StatsBomb 360 is one snapshot per event of the players in camera view, anonymous; it is
  not continuous tracking.
- StatsBomb "Own Goal Against" events come through as `SHOT` with outcome `own_goal`
  (kloppy's mapping). Exclude them when counting attempts.
- Providers define a "shot" differently. On the same World Cup 2018 matches, StatsBomb
  logs about 8.5 % more shots than Wyscout (all extra off-target/blocked), while goals
  and on-target shots agree. See [docs/phase1-crosscheck.md](docs/phase1-crosscheck.md).

## Provider fields: `fd.expand_extra`

`extra` keeps each provider's raw event as JSON. `fd.expand_extra` turns chosen fields
into columns: dotted paths become `x_` + path, e.g. `x_shot_statsbomb_xg`. Missing keys
give `<NA>`, and the input frame isn't modified.

```python
import matplotlib.pyplot as plt  # not a footdata dependency (preinstalled in Colab)

ev = fd.load("statsbomb", "World Cup", "2022", match_ids=["statsbomb:3869685"])
shots = fd.expand_extra(ev[ev.event_type == "SHOT"], fields=["shot.statsbomb_xg"])
shots = shots.dropna(subset=["x_shot_statsbomb_xg"])  # own goals have no xG
plt.scatter(shots.x, shots.y, c=shots.x_shot_statsbomb_xg, cmap="Blues", s=60)
plt.colorbar(label="StatsBomb xG")
plt.xlim(52.5, 105)
plt.ylim(0, 68)
```

Without `fields`, everything is expanded (`pd.json_normalize`). Events that kloppy adds
itself (e.g. a BALL_OUT after an off-target shot) don't repeat their parent's raw event;
their `extra` is `{"derived_from_event_id": ...}`. That way, sums such as total xG never
count a shot twice.

## Tracking data

```python
tr = fd.load(
    "idsse",
    "Bundesliga",
    "2022/23",
    kind="tracking",
    match_ids=["idsse:J03WMX"],
    period=2,
    start_s=2570,
    end_s=2600,
    every=2,
)
ev = fd.load("idsse", "Bundesliga", "2022/23", match_ids=["idsse:J03WMX"])
ev = fd.align(ev, tr, refine="ball")  # adds frame, frame_shift_s, ball_dist_m
snap = fd.frame_at(tr, ev.dropna(subset=["frame"]).iloc[0])  # positions at that event
bayern = fd.to_team_direction(tr, tr.attrs["teams"]["idsse:J03WMX"]["away"]["id"])
```

- **Long format:** one row per player (and the ball) per frame. Columns: `match_id, source,
  period, frame, timestamp_s, entity (ball/player), team_id, player_id, player_name,
  jersey_no, x, y, z (ball height), ball_state (alive/dead), ball_owning_team_id`.
- **Orientation:** the home team attacks left to right in *every* period, so a match
  animates without flipping at half-time. `fd.to_team_direction` turns it for one team.
- **Lazy loading:** the first load of a match parses it once (3–6 minutes, ~2.4 GB RAM),
  and the normalised match is ~15 MB of Parquet. After that, any window loads in well
  under a second. Several matches at once need a window (`period` / `start_s` / `end_s`).
- **Alignment:** event times are logged by hand, a variable 0–2 s late. `refine="ball"`
  snaps each event to the frame where the ball is nearest the event location. On a full
  IDSSE match the median ball-to-event distance drops from 6.9 m to 1.2 m. See
  [docs/phase2-tracking.md](docs/phase2-tracking.md). Different providers (e.g. StatsBomb
  events with PFF tracking) also need `offset_s="auto"`, which estimates the clock offset.
- **PFF FC** needs a free sign-up
  ([request it here](https://www.gradientsports.com/blog/pff-fc-release-2022-world-cup-data)),
  so footdata never downloads it. Point it at your copy with
  `fd.set_local_path("pff", folder)` or `FOOTDATA_PFF_PATH`.
  - Some matches ship without a `Metadata/{id}.json` (e.g. Morocco v Portugal). footdata
    rebuilds it from the same match's event file, plus the frame rate measured from
    tracking. It writes this to its cache, labelled as derived; the result is identical
    to the real metadata wherever both exist.
  - Some matches ship without a `Rosters/{id}.json` (e.g. Morocco v Croatia), so their
    players can't be named. footdata rebuilds the roster from the event file: every
    player who was on the pitch, with shirt number, team, starter flag and name. Unused
    substitutes are left out; they never appear in tracking either. On the 17 games
    with both files, ids, shirt numbers, teams and starters match the real roster;
    names differ only in accents. Older event files have no positions, so `position` is
    empty for those games.
  - Older event versions in dated subfolders are ignored in favour of the current file.
  - The ball position is missing when the broadcast loses it (about 46% of frames, but
    only about 6% while the ball is in play). The ball can also fly up to ~13 m behind a
    goal line.
- **Limitations:** kloppy drops PFF's per-player visibility flag, so off-camera
  (estimated) positions aren't marked. Metrica games 1–2 have no events (CSV events,
  which kloppy can't parse). Metrica players are anonymised.

## Cache

Raw downloads and normalised Parquet are cached in `~/.cache/footdata`. Change the
location with `FOOTDATA_CACHE` or `fd.set_cache_dir(path)`. In Colab, point it at Drive:
`fd.set_cache_dir("/content/drive/MyDrive/footdata")`.

Already have a clone of a provider's repo? Use it instead of downloading:

```python
fd.set_local_path("statsbomb", "~/code/open-data")  # folder that contains data/
```

## Data licences — please respect them

| source | licence | attribution |
|---|---|---|
| StatsBomb open data | non-commercial user agreement | credit Hudl StatsBomb + logo |
| Wyscout public dataset | CC BY 4.0 | cite Pappalardo et al. (2019), *Sci Data* 6, 236 |
| Impect open data | IMPECT Terms of Use: research only, non-commercial, no redistribution | credit IMPECT |
| IDSSE (DFL/Sportec) | CC BY 4.0 | cite Bassek et al. (2025), *Sci Data* 12, 195 |
| Metrica sample data | none stated (all rights reserved): personal use only | credit Metrica Sports |
| PFF FC World Cup 2022 | terms accepted at sign-up (to be recorded) | credit PFF FC / Gradient Sports |
| football-data.co.uk | site terms: private individuals only; no commercial or automated AI-training products | credit football-data.co.uk |
| Understat | site terms, no open licence: personal, non-commercial use | credit understat.com |
| openfootball | CC0 (public domain) | none required (credit appreciated) |
| FIFA post-match reports | FIFA Training Centre terms: private, non-commercial use only; no redistribution | credit FIFA |

The code is MIT-licensed ([LICENSE](LICENSE)); the data is not. footdata downloads
each provider's data from the provider and never redistributes it. The test fixtures are
synthetic for StatsBomb, Impect, Metrica, PFF, football-data, Understat and FIFA (their terms
don't allow redistribution), short CC BY 4.0 excerpts for Wyscout and IDSSE and a CC0
excerpt for openfootball: see
[tests/fixtures/ATTRIBUTION.md](tests/fixtures/ATTRIBUTION.md).

## Development

```bash
uv run pytest              # offline, uses tests/fixtures/
uv run pytest -m network   # also runs tests that download real data (~1 GB, minutes)
uv run ruff check . && uv run ruff format --check . && uv run mypy
```
