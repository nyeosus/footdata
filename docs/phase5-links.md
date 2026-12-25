# Phase 5: linking matches, teams and players across sources

Every footdata id carries its source (`statsbomb:3857277`, `fifa:wc2022-m12`, `pff:3820`),
so two providers' frames don't join by themselves. Before phase 5 the joins were done
by hand: name maps in each example script, copies of a `pair()` helper, PFF ids typed
into the Morocco notebooks. `footdata.links` replaces them with three functions and one
overrides file:

```python
fd.link_matches(a, b, competition, season)  # from match lists only
fd.link_teams(a, b, competition, season)
fd.link_players(a, b, competition, season, match_ids="all")  # reads line-ups
fd.set_links_file("my_links.yaml")  # or FOOTDATA_LINKS
```

Only the standard library is used for names (`ids.slug`, token rules, `difflib`). No
new dependency.

## Rules

### Teams
Teams are linked before matches, in this order. `method` records the rule.

1. **override / exact / alias**: a forced pair from a links file; else the same key,
   where the key is `ids.slug(name)` (accents folded, lower case) mapped through the
   `teams:` aliases.
2. **name**: `team_name_score ≥ 0.85`. The pair must be each other's best match, and no
   rival may come within 0.05 on either side. The score ignores club words (`fc`, `cf`,
   `ud`, `vfl`, `1899`...). It matches each token of the shorter name to a piece of the
   longer one, joined tokens included:
   - an equal token counts 1;
   - an initial counts 0.7;
   - a prefix of 3 or more letters counts 0.9 (`Man` ~ `Manchester`);
   - otherwise the `difflib` ratio counts, if it is at least 0.75.

   The result is scaled by how much of the longer name is covered. Without that scaling
   `Ath Madrid` would have seeded to `Athletic Club` at 0.9.
3. **learned**: an unlinked team that plays an already-linked team on the same date
   (±1 day) must be that team's opponent in the other source. A link needs at least
   min(2, matches played) votes and an 80 % share. When nothing more can be learned, a
   single unanimous vote is accepted.
4. If exactly one team is left on each side, those two are linked.

The links must be one-to-one. A forbidden pair is never made.

### Matches
1. A forced pair from a links file (**override**).
2. **date**: the same two linked teams, home and away in either order, dates within a
   day, nearest date first. Kick-off time zones differ between sources. `swapped`
   marks home and away reversed, which happens at neutral venues.
3. **teams**: where a side has no date, the team pair alone, if it is unique.

Scores are compared wherever both sources have them (including extra time; shootouts
separately). Mismatches go in `attrs["score_mismatch"]` with a warning. Matches left
unlinked go in `attrs["unlinked_a"]` / `attrs["unlinked_b"]`, and there is a warning
when both sides have some.

### Players
For each linked match, both squads are read: from `kind="lineups"`, or for Understat
from its shots. Inside each linked team, players are paired in three steps:

1. **shirt**: the same `jersey_no`, where it is unique on both sides.
2. **name**: greedy, best `name_score` first, kept if the score is at least 0.5.
3. **last**: one player left in each of two squads of the same size. Example:
   Hyeon-Woo Jo (StatsBomb) and Hyun-Woo Cho (Wyscout).

The season roll-up gives each `player_id_a` the `player_id_b` it was paired with most
often:
- `matches` is the number of matches where that pair was seen;
- `agree` is that count's share of the player's linked matches;
- pairings that disagree are listed in `attrs["conflicts"]`;
- `attrs["pairings"]` is the number of player-match pairs.

### Overrides
`src/footdata/links.yaml` ships with the package. Your own file has the same format and
wins where the two disagree:

```yaml
teams: {south-korea: [korea-republic, korea-rep]}        # canonical -> other spellings
matches: [{a: "pff:10512", b: "statsbomb:3869486"}]      # force (either order)
players: [{a: "fifa:QAT-1", b: "statsbomb:1234", forbid: true}]   # block
```

The shipped aliases are the names that don't look alike:
- `iran` ~ `ir-iran`, `south-korea` ~ `korea-republic`, `united-states` ~ `usa`;
- `manchester-city` ~ `man-city`, `manchester-united` ~ `man-united`,
  `wolverhampton-wanderers` ~ `wolves`;
- `rc-deportivo-la-coruna` ~ `deportivo-la-coruna`, `levante-ud` ~ `levante`.

Every other team link below came from names or fixtures, and **no match or player
override was needed**.

## Results (real data, 2026-12-25)

### Matches
Every pair below links every match. None are swapped and no scores differ.

| competition-season | pair | matches linked | team methods |
|---|---|---|---|
| World Cup 2018 | statsbomb ~ wyscout | 64 / 64 | 31 exact, 1 alias |
| World Cup 2018 | statsbomb ~ openfootball | 64 / 64 | 32 exact |
| World Cup 2018 | wyscout ~ openfootball | 64 / 64 | 31 exact, 1 alias |
| World Cup 2022 | statsbomb ~ fifa | 64 / 64 | 29 exact, 3 alias |
| World Cup 2022 | statsbomb ~ openfootball | 64 / 64 | 31 exact, 1 alias |
| World Cup 2022 | fifa ~ openfootball | 64 / 64 | 30 exact, 2 alias |
| World Cup 2022 | statsbomb ~ pff | 30 / 30 listed PFF games (19 by date, 11 by teams: no date) | 28 exact |
| Premier League 2017/18 | wyscout ~ footballdata | 380 / 380 | 8 exact, 8 learned, 2 alias, 2 name |
| Premier League 2017/18 | wyscout ~ openfootball | 380 / 380 | 13 exact, 7 name |
| Premier League 2017/18 | footballdata ~ openfootball | 380 / 380 | 9 name, 8 learned, 2 alias, 1 exact |
| La Liga 2015/16 | statsbomb ~ footballdata | 380 / 380 | 10 exact, 8 learned, 1 alias, 1 name |
| La Liga 2015/16 | statsbomb ~ openfootball | 380 / 380 | 9 name, 8 exact, 2 learned, 1 alias |
| La Liga 2015/16 | footballdata ~ openfootball | 380 / 380 | 10 name, 8 learned, 1 exact, 1 alias |
| Bundesliga 2023/24 | impect ~ footballdata | 306 / 306 | 13 name, 5 learned |
| Bundesliga 2023/24 | impect ~ openfootball | 306 / 306 | 16 exact, 1 name, 1 learned |
| Bundesliga 2023/24 | footballdata ~ openfootball | 306 / 306 | 13 name, 4 learned, 1 exact |
| Bundesliga 2023/24 | statsbomb (Leverkusen) ~ impect | 34 / 34 | 13 name, 4 exact, 1 learned |
| Bundesliga 2022/23 | idsse ~ footballdata / openfootball | 2 / 2 | |
| 2. Bundesliga 2022/23 | idsse ~ footballdata / openfootball | 5 / 5 | |

Every `name` and `learned` team link was checked by eye and all are correct. Examples:
`Ath Madrid` ~ `Atlético Madrid`, `Ath Bilbao` ~ `Athletic Club`, `Sp Gijon` ~
`Sporting Gijón`, `M'gladbach` ~ `Borussia Mönchengladbach`, `RB Leipzig` ~
`RasenBallsport Leipzig` (all learned from fixtures), `Bayern Munich` ~ `FC Bayern
München`, `West Brom` ~ `West Bromwich Albion` (learned) and `FC Koln` ~ `1. FC Köln`
(name).

The PFF row covers the 30 games `fd.matches("pff", ...)` lists. Games with neither
metadata nor event data are skipped there with a warning. Morocco's 7 games are all
among them:

```python
sb = fd.matches("statsbomb", "World Cup", "2022")
mar = sb[(sb.home_team == "Morocco") | (sb.away_team == "Morocco")].match_id
pff = fd.link_matches("statsbomb", "pff", "World Cup", "2022").set_index("match_id_a")
pff.loc[pff.index.intersection(mar), "match_id_b"]  # pff:3820 ... pff:10516
```

The Morocco notebooks can use this in place of the PFF ids typed into cell 2. That
change is to be made on Drive, the notebooks' master copy.

### Players

| pair | matches | players linked | how |
|---|---|---|---|
| statsbomb ~ fifa, WC 2022 | 64 | 829 | 3,244 player-match pairs, all by shirt. This is the same join as phase 4. |
| statsbomb ~ pff, Morocco's 7 | 7 | 169 | shirt |
| statsbomb ~ impect, Leverkusen 2023/24 | 34 | 460 | 1,353 pairs, shirt |
| statsbomb ~ wyscout, WC 2018 | 64 | 736 / 736 | Wyscout has no shirt numbers: 735 by name, 1 by `last` |

- **StatsBomb ~ Wyscout is the hard case: names only.** The 736 cover every player in
  both squads. Precision was checked two ways:
  - goals per linked player are equal for 735 of 735 (110 scorers);
  - the 30 lowest-scoring pairs were checked by hand and all are correct.

  There were no conflicts.
- **StatsBomb ~ FIFA**: 19 shirt pairs score low on names. All of them are real
  nicknames, such as `KOKE` ~ `Jorge Resurrección Merodio` and `PEPE` ~ `Kléper Laveran
  Lima Ferreira`. That is why the shirt number wins over the name when both are there.

### Examples
Four scripts no longer use their name maps:
- `crosscheck_results.py`, `crosscheck_wc2018.py` and `crosscheck_fifa_wc2022.py` now
  use the linker and print exactly what they printed before (diffed).
- `crosscheck_laliga1516.py` is also converted but not run yet: understat.com still
  shows its maintenance page (2026-12-25).

## Limits
- **Nicknames versus full names.** Where shirt numbers are missing, a full legal name
  against a short one can fall below the 0.5 threshold. For example, StatsBomb's full
  names against Understat's short ones. Such players stay unlinked rather than being
  guessed wrongly; add them under `players:` in your links file.
- Links are computed every time and never cached. They read only match lists and
  line-ups, which are cached already.
- `SCHEMA_VERSION` stays at 7. The link frames have fixed columns and dtypes in
  `schema.py` (`MATCH_LINK_COLUMNS`, `TEAM_LINK_COLUMNS`, `PLAYER_LINK_COLUMNS`), but
  nothing cached changed. A bump would only have thrown away every normalised cache,
  including the PFF tracking that takes minutes per match to re-parse.

## Checks
- Offline (`tests/test_links.py`) uses hand-built leagues. It covers:
  - names that differ, a match a day off, swapped sides and a match without a date;
  - teams learned from fixtures;
  - forced and forbidden pairs and aliases, with your own file winning;
  - shirt-then-name squads (including a duplicate shirt) and the last player left;
  - the season roll-up.
- Network (`tests/test_links_network.py`, `-m network`) covers:
  - 12 of the match pairs above, with unique links and equal scores;
  - StatsBomb ~ FIFA pairs = 3,244, all by shirt;
  - StatsBomb ~ Wyscout ≥ 730 players with no conflicts;
  - StatsBomb ~ PFF with `-m pff` and `FOOTDATA_PFF_PATH`.
