"""Generate the synthetic football-data.co.uk fixture (no football-data data: the site's
terms allow private use only, so nothing is copied).

Written by hand in the CSV layout of football-data.co.uk (column names from its
notes.txt). Teams, referees, dates, scores, statistics and odds are all invented
(fictional clubs), so no real match is reproduced:

- "Premier League 2017/18" (``mmz4281/1718/E0.csv``): 3 fictional matches with results,
  match statistics and odds (Bet365 and Pinnacle 1X2 incl. closing, market average
  over/under 2.5, Betbrain Asian handicap). One team name has an apostrophe
  ("Nott'm Rovers").
- "1. Bundesliga 1993/94" (``mmz4281/9394/D1.csv``): results only, two-digit years and a
  latin-1 encoded team name ("Südstadt"), like the oldest files.

Run: python tests/fixtures/footballdata/make_fixture.py
"""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).parent

E0_HEADER = (
    "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HTHG,HTAG,HTR,Referee,"
    "HS,AS,HST,AST,HF,AF,HC,AC,HY,AY,HR,AR,"
    "B365H,B365D,B365A,PSH,PSD,PSA,PSCH,PSCD,PSCA,"
    "Avg>2.5,Avg<2.5,BbAHh,BbMxAHH,BbMxAHA"
)
E0_ROWS = [
    "E0,05/08/2017,17:30,Northbridge,Eastmoor,3,2,H,1,1,D,A Referee,"
    "21,8,9,4,7,13,8,3,1,2,0,0,"
    "1.61,4.10,5.90,1.64,4.05,6.20,1.58,4.25,6.80,"
    "1.45,2.80,-1.25,2.01,1.93",
    "E0,06/08/2017,15:00,Nott'm Rovers,Westvale,1,1,D,0,1,A,B Referee,"
    "12,12,3,5,11,9,6,6,3,2,0,1,"
    "2.40,3.30,3.05,2.45,3.35,3.10,,,,"
    "2.00,1.85,0.00,1.97,1.96",
    "E0,07/08/2017,16:00,Southfield,Kingsport,0,1,A,0,0,D,C Referee,"
    "7,16,2,5,10,12,2,7,2,1,1,0,"
    "5.20,3.80,1.70,5.40,3.85,1.73,5.90,4.00,1.66,"
    "1.80,2.05,0.75,2.03,1.90",
]

D1_HEADER = "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR"
D1_ROWS = [
    "D1,07/08/93,Nordhafen,Bergtal,2,0,H",
    "D1,08/08/93,Südstadt,Waldheim,1,1,D",
]

# The single file of an "extra" league (new/{CODE}.csv): every season, Season column,
# short column names, Pinnacle (P*) and closing average (AvgC*) prices.
NEW_HEADER = "Country,League,Season,Date,Time,Home,Away,HG,AG,Res,PH,PD,PA,AvgCH,AvgCD,AvgCA"
NEW_ROWS = [
    "Testland,Test League,2012/2013,04/08/2012,20:00,Alpha,Beta,1,0,H,2.00,3.10,4.00,,,",
    "Testland,Test League,2024,10/02/2024,20:00,Beta,Alpha,2,2,D,,,,2.40,3.00,3.10",
]


def main() -> None:
    e0 = HERE / "mmz4281" / "1718" / "E0.csv"
    e0.parent.mkdir(parents=True, exist_ok=True)
    e0.write_text("\n".join([E0_HEADER, *E0_ROWS]) + "\n", encoding="utf-8")
    d1 = HERE / "mmz4281" / "9394" / "D1.csv"
    d1.parent.mkdir(parents=True, exist_ok=True)
    # Trailing commas, as in some real files; latin-1 like the oldest seasons.
    d1.write_bytes(
        ("\n".join([D1_HEADER + ",,", *(r + ",," for r in D1_ROWS)]) + "\n").encode("latin-1")
    )
    new = HERE / "new" / "TST.csv"
    new.parent.mkdir(parents=True, exist_ok=True)
    new.write_text("\n".join([NEW_HEADER, *NEW_ROWS]) + "\n", encoding="utf-8")
    print("wrote", e0, d1, new)


if __name__ == "__main__":
    main()
