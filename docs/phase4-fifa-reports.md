# Phase 4: FIFA post-match summary reports, World Cup 2022

Script: `examples/crosscheck_fifa_wc2022.py` (run 2026-12-24; `--pff` adds the tracking
comparison, needs `FOOTDATA_PFF_PATH`). Needs the optional extra `footdata[pdf]` (pypdfium2).

## Source

- FIFA Training Centre's post-match summaries hub lists all 64 matches, one PDF each
  (~5 MB, ~290 MB in all). The file names are irregular (`report_133003.pdf`, suffixes `b`/`v2`,
  `M01 QAT v ECU post-match report 1.1.pdf`, two files under `media/native/test/`), so
  `catalog.yaml` stores each match's exact path.
- Licence (Training Centre terms of service): a limited, revocable, non-exclusive licence to use
  the content privately for non-commercial purposes; no reproduction or distribution without
  FIFA's written consent. So: personal analysis only, the test fixture is a synthetic PDF
  (`tests/fixtures/fifa/make_fixture.py`), and the public repo ships code only.
- Ids: `fifa:wc2022-m51` (FIFA match number, read from the cover), `fifa:MAR` (team code),
  `fifa:MAR-19` (team code + shirt; the reports print no player ids).

## What a report holds

A report has 52–53 landscape pages (960 × 540 pt) with real text (Chromium/Skia, ToUnicode maps).
Charts are images and are skipped. Pages are recognised by their **title**, not their number:
the final has an extra Attempts page.

| page type | sections | becomes |
|---|---|---|
| cover | match number, teams, score, shootout | checked against the catalogue |
| Match Summary – Teams | line-ups (shirt, name, position, minutes) | `lineups` |
| comparison (label in the middle, home value left, away right) | Key Statistics, Phases of Play, Defensive Pressure | `team_metrics`; key stats also `team_stats` |
| grids (one row per player) | Line Breaks, Crosses (open play), Offering to Receive, Defensive Actions, In Possession Distributions, In Possession Offers & Receptions, Out of Possession, Physical Data | `player_metrics` (team totals → `team_metrics`) |
| matrix | passing network ("Passes To", `split` = receiver) | `player_metrics` |
| attempts list | minute, player, outcome, body part, delivery | `shots` |

Every match gives 90 team-metric rows per team. All 64 matches: 5,760 team-metric rows,
180,633 player-metric rows, 1,435 attempts, 3,314 line-up rows. Parsing all 64 takes about
13 s (0.2 s a report); the download took ~20 min, mostly because the Mac slept during it.

## Parsing rules (learnt from the 64 PDFs)

- **Words from glyphs** (`pdf.py`): lines are grouped by baseline. Glyphs join into a word only
  if they are consecutive in the content stream and the gap between their advance boxes lies
  between −0.25 and 0.1 × font size (0.2 × for digit–digit: narrow-set numbers reach 0.12).
  Measured: letters −0.06…0.07, word gaps ≥ 0.11.
- PDFium inserts generated spaces and line breaks between letter-spaced glyphs. These are ignored
  when the two glyphs touch. Glyphs drawn apart in the content stream never join, even when they
  touch: otherwise shirt numbers glue onto names ("20MAC").
- PDFium's U+0002 is a hyphen at a line break (ATTIAT-ALLAH).
- **Grids**: each section's columns (`GRIDS`) are checked against the printed header. A changed
  layout raises `SchemaError` naming the page. Columns can be optional: the final has no "Forced
  Turnovers". Rows are grouped by single linkage on the text top (3 pt), and headers are assigned
  to columns by interval distance.
- **Attempt outcomes**: all 28 outcome strings in the 64 reports are mapped to
  `schema.SHOT_OUTCOMES` (`fifa_report.SHOT_OUTCOMES`). Seven ("Incomplete", "… Goal
  Disallowed", …) map to `<NA>`. An unknown string raises an error. `situation` is set only for
  penalty, free kick and corner deliveries; everything else is `<NA>` (FIFA's delivery is in
  `extra`).
- **Line-ups**: the minutes printed next to a name mark goals, cards and substitutions alike.
  The icons that tell them apart are images, so the minutes are kept as text in the
  parser's rows (`fifa_report.Report`) and are not interpreted. The `lineups` kind has no column
  for them.

## Cross-checks

### Covers and goals
- 64/64 covers have the catalogue's match number and score. The adapter refuses a report whose
  cover disagrees.
- Goals per match equal StatsBomb's in 64/64 matches and openfootball's in 64/64 (incl. extra
  time). The 5 shootouts match.

### Attempts vs StatsBomb shots (128 team-matches)
- FIFA's attempts list adds up to its own key statistic "Attempts at Goal" in 128/128.
- FIFA 1,435 vs StatsBomb 1,453 shots, with StatsBomb's 3 own goals removed: 11.21 vs 11.35 per
  team-match, r = 0.984.
  - Per team-match: equal in 66; within ±1 in 112; within ±2 in 127.
  - FIFA has more in 24 and fewer in 38. The largest gap is Brazil v Switzerland (m31): 9 vs 13.
- On target: FIFA 509 vs StatsBomb goals + saved 510.
- Outcomes, FIFA / StatsBomb:

  | outcome | FIFA | StatsBomb |
  |---|---|---|
  | goal | 170 | 169 |
  | saved | 324 | 341 |
  | blocked | 367 | 379 |
  | off_target | 509 | 531 |
  | post | 0 | 33 |
  | `<NA>` | 65 | 0 |

  FIFA has no woodwork outcome in 2022. Its 65 `<NA>` are "Incomplete …" attempts (the shot
  never happened cleanly) and the two disallowed goals (Estupiñán m19, En-Nesyri m42).
- **Own goals**: StatsBomb has 3. Two are absent from FIFA's attempts list: Aguerd
  (Canada v Morocco, m42) and Enzo Fernández (Argentina v Australia, m50). The third is Costa
  Rica's 70' goal v Germany (m44). StatsBomb records it as an own goal by Neuer; FIFA credits
  it to Juan Pablo Vargas as "On Target Goal" at 69'. That is the one goal of difference in the
  table above.
- FIFA's goal-coded attempts equal the cover's goals minus own goals in all 128 team-matches.

### Line-ups vs StatsBomb
- 3,244 of 3,314 FIFA squad players join StatsBomb's lineups on match + side + shirt.
- The other 70 are unused squad members that StatsBomb doesn't list (e.g. Benzema, m5). None of
  them is a starter.
- Starters agree 3,244/3,244.
- Position group agrees for 1,621 of the 1,995 players for whom StatsBomb gives one. The
  providers label wing-backs and wide midfielders differently.
- FIFA's surname is found in StatsBomb's name (accents folded) for 3,031/3,244. The misses
  are mostly Arabic transliterations: SAAD ALSHEEB vs Saad Abdullah Al Sheeb. Join on shirt,
  not name.

### Internal sums
- Possession: home + away + in contest = 99.9–100.1 % in every match.
- Phases of play: the shares per team and block add up to 73–131 %, as printed. They are not a
  partition, so they can be described but not used as a check.
- Players' total distance vs the team's "Total Distance Covered": median difference 0.02 km,
  max 0.05 km (128 team-matches).
- Speed zones 1–5 vs each player's total distance: max difference 2.7 m (1,998 players).

### Physical data vs PFF tracking
Distance per player from PFF FC broadcast tracking (30 fps, the owner's local copy), joined on
team + shirt:

| match | players joined | PFF / FIFA, median (IQR) | r |
|---|---|---|---|
| Morocco v Croatia, m12 (PFF 3820) | 30/30 | 0.854 (0.840–0.880) | 0.992 |
| Morocco v Portugal, m60 (PFF 10512) | 32/32 | 0.823 (0.781–0.866) | 0.989 |

- Down-sampling PFF to 5 Hz or 1 Hz barely changes the ratio (0.853 / 0.849 for m12). The gap is
  not jitter that FIFA's tracking removes and PFF's adds.
- PFF has every player in every frame for the whole match, so off-camera players' positions must
  be estimated. Hypothesis (not verified): those estimates are smoothed, so PFF underestimates
  distance by ~15–18 %. The ranking of players is almost the same (r ≈ 0.99), so use FIFA for
  absolute distances and either for comparisons.

### Morocco's 7 matches in one call
```python
import footdata as fd

ids = [
    m
    for m in fd.matches("fifa", "World Cup", "2022")
    .query("home_team == 'Morocco' or away_team == 'Morocco'")
    .match_id
]
tm = fd.load(
    source="fifa", competition="World Cup", season="2022", kind="team_metrics", match_ids=ids
)
```

| match | completed line breaks (MAR / opp) | defensive line breaks | forced turnovers | possession % | distance km |
|---|---|---|---|---|---|
| m12 Morocco v Croatia 0-0 | 67 / 95 | 4 / 9 | 87 / 58 | 32.1 / 57.7 | 108.0 / 106.1 |
| m26 Belgium v Morocco 0-2 | 76 / 93 | 8 / 3 | 78 / 38 | 33.0 / 57.0 | 110.5 / 106.2 |
| m42 Canada v Morocco 1-2 | 74 / 86 | 7 / 8 | 72 / 66 | 36.8 / 52.2 | 110.9 / 109.8 |
| m55 Morocco v Spain 0-0 (pens 3-0) | 75 / 134 | 9 / 25 | 100 / 66 | 22.1 / 68.4 | 147.8 / 142.6 |
| m60 Morocco v Portugal 1-0 | 58 / 92 | 3 / 18 | 88 / 44 | 22.9 / 66.0 | 111.9 / 114.8 |
| m62 France v Morocco 2-0 | 82 / 74 | 11 / 8 | 47 / 72 | 55.5 / 34.1 | 112.5 / 106.9 |
| m63 Croatia v Morocco 2-1 | 85 / 89 | 8 / 12 | 72 / 75 | 45.1 / 45.2 | 111.5 / 109.6 |

The remaining possession share is "in contest". The Spain match went to extra time, hence the
distances.

## Limits
- No event locations, no xG, and minutes only (straight through extra time), so `period` is
  `<NA>` for `shots`.
- Chart-only pages are skipped: line heights, goalkeeping, corners, diagrams.
- WC 2026's 104 reports can use the same parser if the layout holds. The header checks will
  say which page differs.
