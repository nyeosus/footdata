# Phase 2: tracking data and event alignment

**Questions.** Can footdata load full-match tracking with bounded memory and serve
windows quickly? And when events are attached to tracking frames, does the ball
actually sit where each event says it was?

**Data.** IDSSE (DFL/Sportec, CC BY 4.0), Bundesliga 2022/23, 1. FC Köln 1–2 FC Bayern
München (`idsse:J03WMX`, 27 May 2023): 146k frames at 25 fps, 1,789 events.
Reproduce with `uv run pytest -m network tests/test_alignment_idsse.py`.

Run on 2026-11-18 with kloppy 3.19.1, footdata schema v4.

## Loading

| step | result |
|---|---|
| download (tracking XML) | 399 MB, once; resumable |
| first `fd.load(kind="tracking")` | 3–6 min, peak ~2.4 GB RAM (2.2–2.4 GB measured) (kloppy parse ~1–2 min + kloppy coordinate transform ~1 min; footdata's own row building ~6 s) |
| normalised cache | 15 MB Parquet per match (one file per period) |
| later 30 s window (`period=2, start_s=2500, end_s=2530`) | 17,273 rows in **0.06 s**, read from Parquet only |

kloppy holds the whole match in memory while parsing, so "lazy" means: parse once,
write Parquet in 10k-frame row groups, then filter windows with row-group statistics.
For PFF, footdata additionally splits the `.jsonl.bz2` by period before kloppy sees it
(tested to give output identical to a whole-file parse).

## Alignment: events are logged late

The 1,005 passes and shots with a location were matched to tracking. For each one, the
check measures the ball's distance from the event location at the matched frame. As an
**independent check** it also measures the passer's or shooter's distance from the ball
at that frame, a quantity the refinement never optimises.

| method | event→ball median | p75 | p90 | ≤ 3 m | passer→ball median | ≤ 3 m |
|---|---:|---:|---:|---:|---:|---:|
| time only (`fd.align`) | 6.85 m | 14.3 | 21.7 | 26 % | 5.72 m | 35 % |
| best constant offset per period (−0.84 s / −0.36 s) | 4.3–4.8 m | | | 34 % | | |
| **`refine="ball"`** (−4…+1 s window) | **1.15 m** | 2.1 | 3.5 | **87 %** | **0.97 m** | **89 %** |

**Explanation.** IDSSE event times are logged by hand, a *variable* 0–2 s after the
ball is played. For example, the first pass after kick-off was played at about 1.2 s
but is logged at 2.83 s; at the logged time the passer is still where the event says,
but the ball is already 30 m downfield. The best per-event shift has a median of
−0.76 s and an interquartile range of −1.88…−0.13 s. A constant offset can't fix a
variable lag, which is why it only gets to 34 %.

`refine="ball"` snaps each event to the frame within −4…+1 s of its logged time where
the ball is nearest the event location. The window was chosen with the independent
check:

| window | passer→ball ≤ 3 m | snapped to window edge |
|---|---:|---:|
| −1.5…+0.5 s | 75 % | 33 % |
| −2.5…+0.5 s | 85 % | 20 % |
| −3.5…+0.5 s | 88 % | 13 % |
| **−4.0…+1.0 s** | **89 %** | **7 %** |

Shots align best (median 0.53 m, 21 shots). The remaining tail (p90 3.5 m) hasn't
been broken down yet. Use `ball_dist_m` to find and filter poorly matched events.

## Bugs found by this work

- **Events at exactly 0 s lost their timestamp** (all sources, since phase 1).
  `if event.timestamp` treated `timedelta(0)` as missing, so kick-offs and StatsBomb
  Starting XI events had `timestamp_s = NaN`. Fixed in schema v4. The kick-off pass now
  aligns with the ball 0.25 m from the centre spot.
- **Truncated downloads were cached as complete.** A server closing the connection
  early looks like end-of-file. Downloads now check `Content-Length`, resume with HTTP
  Range, and retry.
- **IDSSE events without an acting team** (in Fortuna Düsseldorf v Nürnberg, J03WPY: 208 duels,
  60 deletions, 20 ball-outs, 4 referee balls) crashed kloppy's orientation transform. They are now
  kept: oriented by the team in possession, or by the home team if there is none.

## Takeaways for users

- Use `fd.align(events, tracking, refine="ball")` for anything that looks at positions
  *at* an event (pressure on the passer, freeze-frame-style snapshots). Time-only
  alignment puts the ball about 7 m off.
- `frame_shift_s` and `ball_dist_m` say how far each event moved and how well it fits.
  Filter on `ball_dist_m` (e.g. < 3 m) when precision matters.
- Cross-provider alignment (StatsBomb events with PFF tracking) first estimates a
  clock offset per period (`offset_s="auto"`). The same per-event refinement then
  applies on top.
