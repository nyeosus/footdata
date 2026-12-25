# Phase 5: linking matches, teams and players across sources

## Context
Every footdata id carries its source (`statsbomb:3857277`, `fifa:wc2022-m12`, `pff:3820`), so nothing joins across sources without hand work. So far that hand work has been repeated in many places:
- name maps in the examples: `OPENFOOTBALL_TO_STATSBOMB`, `FOOTBALLDATA_TO_WYSCOUT`, `TEAM_ALIASES`, `SB_NAMES`/`OF_NAMES`;
- copies of a `pair()` that matches on date ± 1 day and team names;
- PFF ids typed by hand in the Morocco notebooks;
- the FIFA–StatsBomb line-up join on side and shirt number in `examples/crosscheck_fifa_wc2022.py`.

Phase 5 turns this into one tested API with an overrides file. Your choices:
- link **matches, teams and players**;
- overrides in a **shipped `links.yaml` plus an optional file of your own**, where yours wins;
- **standard library only** for name matching (`ids.slug`, token rules, `difflib`), so no new dependency.

## API (`src/footdata/links.py`, re-exported in `__init__`)
- **`fd.link_matches(a, b, competition, season)`**
  - Built from `fd.matches()` only, so it is cheap and downloads nothing extra.
  - Columns: `match_id_a, match_id_b, date_a, date_b, home_a, away_a, home_b, away_b, swapped, method`, where `method` is `auto`, `alias`, `learned` or `override`.
  - Unlinked matches are listed in `df.attrs["unlinked_a"]` and `df.attrs["unlinked_b"]`, with one warning that names them.
- **`fd.link_teams(a, b, competition, season)`**
  - Teams are paired through the linked matches: same side, or the opposite side when `swapped`.
  - Columns: `team_id_a, team_id_b, name_a, name_b, matches, method`.
  - The link must be one-to-one; if not, it raises an error naming the clash.
- **`fd.link_players(a, b, competition, season, match_ids=None)`**
  - It needs line-ups, so it follows the `load` rule: `match_ids` or an explicit `"all"`, with progress shown and the number of matches stated.
  - **Per match:** line-ups are joined on team link + `jersey_no` where both sources have shirt numbers (`method="shirt"`). Wyscout has none, so it uses names within the team (`method="name"`). For Understat, players come from its shots: names within the team.
  - **Rolled up to the season:** each `player_id_a` takes the `player_id_b` it pairs with most often. Columns: `player_id_a, player_id_b, name_a, name_b, team_id_a, team_id_b, matches, agree` (share of shared matches that agree) and `method`. Disagreements are listed in `attrs["conflicts"]`.
- **`fd.set_links_file(path)`** (or the env var `FOOTDATA_LINKS`) loads your own overrides, which take priority over the shipped `links.yaml`.

## Matching rules
- **Team key:** `ids.slug(name)`, then team aliases from `links.yaml`. Shipped aliases:
  - `ir-iran` = `iran`;
  - `korea-republic` = `south-korea`;
  - `usa` = `united-states`;
  - the 12 football-data Premier League names and the 2 La Liga ones already in the examples.
- **Match pairing**, in order:
  1. **Auto:** unordered pair of team keys plus a date within ±1 day. Time zones differ; also, FIFA and StatsBomb disagree on home and away at neutral venues, which sets `swapped`.
  2. **Learned:** for a match still unpaired, a unique match on the same date that shares one team. The other team's name is learned as an alias and applied everywhere, so a league needs one learned alias per team at most.
  3. **Override:** forced or forbidden pairs from `links.yaml`.
- **Sanity checks:**
  - a link has to be one-to-one;
  - where both sources give scores, they must agree, or a warning lists the matches (a shootout counts separately);
  - sources without dates (PFF game 10512, IDSSE fixtures) are paired on teams plus `catalog.yaml` dates, or else on teams alone when the pair is unique in that competition-season.
- **Player names** (pure Python in `links.py`):
  - fold accents with `ids.slug`;
  - split into tokens, also joining adjacent tokens so that "alsheeb" matches "al sheeb";
  - score = token overlap (surname weighted), with `difflib.SequenceMatcher` for close spellings ("Waad" / "Waed");
  - assign greedily, best score first, with a threshold; unmatched players stay unlinked.
- **Overrides** (`links.yaml`):
  ```yaml
  teams:   {south-korea: [korea-republic, korea-rep], iran: [ir-iran]}
  matches: [{a: "pff:10512", b: "statsbomb:3869486"}]          # force; `forbid: true` to block
  players: [{a: "fifa:QAT-1", b: "statsbomb:XXXX"}]
  ```

## Schema
`schema.py` gains `MATCH_LINK_COLUMNS`, `TEAM_LINK_COLUMNS` and `PLAYER_LINK_COLUMNS`, with fixed dtypes. `method` is a category and the ids are strings. Frames carry `attrs["sources"]`, `attrs["licence"]` (both sources) and `attrs["schema_version"]`. `SCHEMA_VERSION` 7 → 8, because these are new canonical frames.

## Reuse and clean-up
- Reuse:
  - `ids.slug` and `ids.split_id`;
  - `fd.matches` and `fd.load(kind="lineups")`;
  - the `match_ids="all"` progress pattern in `__init__._load_one`;
  - `catalog` competition and season aliases.
- Replace the hand-written maps and `pair()` copies with `link_matches` / `link_teams` / `link_players`. The scripts must print the same numbers as before:
  - `examples/crosscheck_results.py`;
  - `examples/crosscheck_wc2018.py`;
  - `examples/crosscheck_laliga1516.py`;
  - `examples/crosscheck_fifa_wc2022.py`.
- `ids.py` docstring: mapping now lives in `links.py`.
- Notebooks are not touched: Drive is the master. The doc will show how notebook cell 2 can use `fd.link_matches("statsbomb", "pff", ...)` in place of the typed-in PFF ids.

## Done-criteria
1. **Matches, linked automatically** with only the shipped aliases, and scores equal wherever both have them:

   | competition-season | sources | matches |
   |---|---|---|
   | WC 2018 | statsbomb, wyscout, openfootball | 64/64 |
   | WC 2022 | statsbomb, fifa, openfootball | 64/64 |
   | WC 2022 | statsbomb, pff | every listed PFF game |
   | Premier League 2017/18 | wyscout, footballdata, openfootball | 380/380 |
   | La Liga 2015/16 | statsbomb, footballdata, openfootball | 380/380 |
   | Bundesliga 2023/24 | impect, footballdata, openfootball | 306/306 |
   | Bundesliga 2023/24 | statsbomb (Leverkusen), impect | 34/34 |
   | 2022/23 | idsse, footballdata, openfootball | 7/7 |
2. **Teams** are one-to-one for every pair above.
3. **Players:**
   - WC 2022 statsbomb ↔ fifa: by shirt, ≥ the 3,244 of phase 4, with starters agreeing.
   - WC 2022 statsbomb ↔ pff: every player in Morocco's 7 matches.
   - Bundesliga 2023/24 statsbomb ↔ impect: by shirt, Leverkusen's 34 matches.
   - WC 2018 statsbomb ↔ wyscout: by name, at least 95 % of players with an event in both sources linked. Precision is checked by equal goal counts per linked player and a manual sample of 30.
   - Agreement and conflicts are reported.
4. **Overrides:** the shipped file and your own file load, and yours wins. A forced pair, a forbidden pair and a team alias are each tested offline.
5. **Examples** run on links instead of name maps and print the same numbers as before.
6. **Docs:** `docs/phase5-links.md` covers the rules, the results table and the cases that needed an alias or override. README gets a "Linking sources" section and CLAUDE.md is updated.
7. **Checks:** pytest, ruff and mypy pass.
   - Offline tests use hand-built frames: a renamed team, swapped home/away, a date one day off, a team learned from a single shared match, a duplicate shirt, accented names, an unlinkable player.
   - Network tests are marked.

## Files
- New:
  - `src/footdata/links.py`, `src/footdata/links.yaml`;
  - `tests/test_links.py`, `tests/test_links_network.py`;
  - `docs/phase5-links.md`.
- Modified:
  - `src/footdata/__init__.py` (re-exports) and `src/footdata/schema.py`;
  - `src/footdata/ids.py` (docstring);
  - the four example scripts;
  - `README.md` and `CLAUDE.md` (architecture, phase 5).
- Branch `phase-5-links` off `main`; small commits; version 0.7.0 at merge; publish to the public repo afterwards.

## Verification and run times
- `uv run pytest`, `uv run ruff check . && uv run ruff format --check .`, `uv run mypy`.
- `uv run pytest -m network tests/test_links_network.py`. Match links are cheap: match lists only, mostly cached. Player links use cached line-ups: WC 2018/2022 and Leverkusen are cached; Wyscout per-match player files are fetched once. ETA under 10 min.
- Re-run the four example scripts and compare their output with the phase 1–4 write-ups.
