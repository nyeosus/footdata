# Phase 3 cross-checks

Script: `examples/crosscheck_results.py` (run 2026-12-23). Matches are paired on date (±1 day)
and team names, using a small name map in the script; phase 5 will generalise that.

## openfootball vs StatsBomb: World Cups 2018 and 2022

| | paired | scores equal (incl. extra time) | shootouts equal |
|---|---|---|---|
| WC 2018 | 64 / 64 | 64 | 4 / 4 |
| WC 2022 | 64 / 64 | 64 | 5 / 5 |

- openfootball's `score.et` is cumulative, so `home_score` = `et` if present, else `ft`. That
  matches StatsBomb's match scores, which include extra time and exclude the shootout.
- StatsBomb's match list has no shootout score. The script counts goals scored in period 5 of its
  events, and they equal openfootball's `score.p` in every shootout.
- The only name difference is "USA" (openfootball) vs "United States" (StatsBomb).

## football-data.co.uk vs Wyscout: Premier League 2017/18

**Scores:** 380 / 380 matches paired, and all 380 final scores are equal.

**Shots** (football-data `HS`/`AS` vs Wyscout `kind="shots"`, per team per match, 760 team-matches):

| | football-data | Wyscout |
|---|---|---|
| shots per team-match | 12.22 | 11.67 |
| season total | 9,290 | 8,871 |
| on target per team-match | 4.20 | 4.16 (goal + saved) |
| goals | 1,018 | 988 shots with outcome `goal` |

- Equal in 41 % of team-matches; within ±2 in 95 %; the correlation is 0.98.
- The difference (football-data − Wyscout) has median 0, mean +0.55, and ranges from −3 to +5.

Why football-data has about 5 % more shots:
- **Own goals:** 30 goals (1,018 − 988). Wyscout does not log own goals as shots. football-data's
  goal count is the final score, which includes them.
- **Off-target and blocked attempts:** shots on target almost agree (3,190 vs 3,164), so the rest of
  the gap is off-target and blocked attempts. Providers draw the line between a shot and a
  cross or clearance differently. football-data's counts come from press statistics (Opta-style),
  which also count blocked attempts. Wyscout tags 2,388 blocked shots and 3,159 off target.
- **Team-level differences** of ±1–3 are spread evenly and are not tied to particular teams. The
  correlation of 0.98 shows the two sources measure the same thing.

Implementation note: Wyscout's event team names carry suffixes ("Manchester City FC", "AFC
Bournemouth"), while its match list uses the short names. The script therefore joins on the
`team_id`s from `fd.matches`, not on names.

## Understat vs StatsBomb: La Liga 2015/16 — pending

Blocked: on 2026-12-23 understat.com showed a maintenance page ("We will come back soon"). The
script is ready: `uv run python examples/crosscheck_laliga1516.py` (`-n 10` for a quick look;
needs `footdata[scrapers]`). Still to do once the site is back:
- shots per team per match, StatsBomb vs Understat, with the same analysis code;
- xG per team-season, comparing the two xG models;
- Understat's X/Y orientation: the adapter currently maps `X*105, Y*68`. The check is that penalties
  land near (94.5, 34) and that shot locations agree with StatsBomb's for the same shots (the
  script prints the correlation of mean shot y per team-match: clearly negative means flip `y`);
- own goals: the script counts matches whose score can't be rebuilt from shots;
- situations: StatsBomb shots after a throw-in are labelled `set_piece`; Understat's own labels
  will show whether `open_play` compares better.
- team names: the script's Understat→StatsBomb map is unverified and lists any unpaired team.
