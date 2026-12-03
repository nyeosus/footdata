# Phase 1 cross-check: StatsBomb vs Wyscout, World Cup 2018

**Question.** Does the same analysis, run unchanged on two providers, give consistent
answers for the same matches? Where it doesn't, can every difference be explained?

**Setup.** `examples/shots_per_team.py::shots_per_team()` (shots, shots on target,
goals per team per match) on all 64 matches of the 2018 World Cup from both sources,
loaded with `fd.load(..., match_ids="all")`. Matches are paired by date + the two team
names. The only name that differs is Wyscout "Korea Republic" = StatsBomb "South Korea".
Reproduce with `uv run python examples/crosscheck_wc2018.py` or `uv run pytest -m network`.

Run on 2026-11-18 with kloppy 3.19.1, footdata schema v1.

## Results

| | StatsBomb | Wyscout | difference |
|---|---:|---:|---:|
| matches paired | 64 | 64 | — |
| goals | 183 | 183 | **0** (no match differs) |
| penalties (incl. shootouts) | 68 | 68 | 0 |
| shootout shots (period 5) | 39 | 39 | 0 |
| free-kick shots | 82 | 86 | −4 |
| open-play shots | 1556 | 1419 | +137 |
| **all shots** | **1706** | **1573** | **+133 (+8.5 %)** |

Per team-match (128 rows), shots differ by −1 to +5 (mean +1.0). Shots on target
(`goal`, `saved`, `post`) differ by at most ±1 in every row: 101 identical, 27 off by
one.

By outcome (open play, all matches):

| outcome | StatsBomb | Wyscout | diff |
|---|---:|---:|---:|
| off_target | 673 | 579 | +94 |
| blocked | 429 | 383 | +46 |
| saved | 307 | 310 | −3 |
| goal | 129 | 128 | +1 |
| post | 18 | 19 | −1 |

## Explanation of the differences

1. **Off-target and blocked attempts (the whole gap).** The providers agree on
   goals, saves and posts. StatsBomb logs more speculative attempts that miss or are
   blocked: +94 off target, +46 blocked. About half of the extra shots are headers (310
   StatsBomb headed shots vs 240 Wyscout head/body shots). Most extras are inside the box
   (+111 inside, +34 outside). Example, Tunisia v Belgium (largest gap, +5): both sources
   have the same 12 attempts, and StatsBomb adds 5 off-target/blocked ones (29', 42',
   49', 61', 65') that Wyscout doesn't record. This is a **definitional** difference in
   what counts as a shot, not a parsing error. Every team-match with a gap above ±1 has
   on-target counts within ±1, so the rest of its gap is off-target/blocked.

2. **Own goals (fixed in the analysis).** kloppy maps StatsBomb's "Own Goal Against"
   events to `SHOT` with outcome `own_goal`, credited to the conceding team; 12 such
   events in this tournament. Wyscout has no equivalent event. They are not attempts, so
   `shots_per_team()` excludes `outcome == "own_goal"`. Without that, StatsBomb shows
   1718 shots and 12 extra team-match differences.

3. **Free kicks (−4).** Wyscout tags 4 more direct free-kick shots. Small enough to
   be classification (when a free kick counts as direct, or a shot after a short free
   kick being labelled open play by StatsBomb); not investigated further.

4. **Penalties and shootouts agree exactly** (68 and 39). Shootout shots are in
   `period == 5` in both sources; filter them out for open-play analysis.

## Takeaways for users

- Goals, on-target shots and penalties are comparable across these two providers.
- **Total shot counts are not:** expect StatsBomb to be about 8–9 % higher, almost all
  in off-target/blocked attempts. Don't mix providers in one shot-volume comparison.
- Exclude `outcome == "own_goal"` when counting attempts from StatsBomb.
