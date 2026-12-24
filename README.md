# Panther Esports Stats

A non-commercial stats tool for **Panther Esports**, the student esports club at Florida International University (FIU). It turns official VALORANT Champions Tour (VCT) match data into scouting and study material for club players.

**Data source:** GRID Open Access (Central Data API and Series State API)
**Form:** a static web dashboard on GitHub Pages, rebuilt about once an hour by GitHub Actions

## What it tracks

The site currently shows only round win rate by ult. Agent comps and buy rounds are still collected and are in `site/data.json`, but their tables are off the page for now (removed in PR 10).

### Agent comps by map
Every five-agent comp played in VCT series, by map, with pick rate, map win rate, round win rate, and round win rate on attack and on defense. You can filter by region, event, patch and map. Past series can be backfilled.

### Buy rounds and win rates
Each round is classified by the team's total loadout value, then win rates are computed for every matchup (for example, eco vs. full buy) by map and by team.

| Buy type | Team loadout value (credits) |
|---|---|
| Eco | 0 – 4,999 |
| Semi-eco | 5,000 – 9,999 |
| Semi-buy | 10,000 – 19,999 |
| Full buy | 20,000+ |

The loadout used is the highest team value seen while all ten players were still alive. Pistol rounds (1 and 13) are left out. The thresholds are in `tracker/analyze.py` (`BUY_TYPES`).

### Ultimate usage
For every agent: the round win rate when a team uses that ult, with mirrors (both teams use the same agent's ult) included, left out and on their own, plus how often the team that ulted first wins a mirror. Also: how many ults, whether the ult came while the team was ahead, even or behind on players, the team's buy that round, and the round clock. If the other team may also have used the same ult but it can't be placed for sure, the round counts in the total but not as with or without a mirror.

## Team scrims page

`site/scrims.html` is a second page for team scrims (custom games). Any team can use it, and Panther Esports is the first. It will use Riot's official VALORANT API with Riot Sign On, so players opt in themselves. Until Riot approves a production key, it shows made-up sample data. The application answers, the domain verification steps and the plan for after approval are in [docs/riot-application.md](docs/riot-application.md). The Terms of Service and Privacy Policy that Riot requires are `site/terms.html` and `site/privacy.html`.

## What GRID Open Access does and doesn't give us

Open Access includes the **Central Data** and **Series State** APIs only. The Series Events API (the event-by-event feed) and the File Download API are not included. Limits are 6 Series State requests per minute for each series, 180 per minute overall, and 20 Central Data requests per minute. Live data is delayed 5 minutes.

| Stat | Available? | How |
|---|---|---|
| Agent comps, maps, round results, sides | Yes, including past series | final series state |
| Buy types | **Live only** | Money and loadout value exist only on the current-map snapshot, not per round, so the tracker polls live series about every 10 seconds and records each round's loadout. Past matches can't be backfilled. |
| Ult usage | **Live only, inferred** | There are no ult-cast events. A player's `ultimatePoints` dropping by 4 or more between polls counts as an ult. The game's own changes don't: it sets everyone to zero at half-time and to 3 short of full before each overtime round. Timing is to within about 10 seconds. Player advantage and clock come from the first poll after the ult, if it was still the same round. If a round ends and the next starts between two polls, the ult goes to the previous round when the new one is certainly still in its buy phase (nobody can ult then). Otherwise it is counted but left out of round win rates. |

The field list was checked against a public copy of GRID's Series State schema. Confirm it against the live API with your key (see "Test with the sandbox feed").

### Maps that are left out
In a small number of maps GRID's own record is wrong: rounds are missing, rounds replayed after a rollback are still there, or the same map is listed twice. A finished map only counts if its record fits the rules of the game: a possible final score, the winner ahead, one stored result for every point of the score, and sides that swap once, after round 12. The site shows how many maps pass, and `counts.maps_left_out` in `site/data.json` how many don't. The checks are in `tracker/analyze.py` (`_complete` and `_left_out_maps`).

## Setup

1. **API key:** in the repo, go to *Settings → Secrets and variables → Actions* and add a secret named `GRID_API_KEY`. Never commit the key or paste it anywhere public.
2. **Pages:** under *Settings → Pages*, set *Source* to **GitHub Actions**.
3. **Optional backup:** add a secret `DB_BACKUP_PASSPHRASE` (any long random string). The database lives in the Actions cache, which is cleared after 7 days without use. With the passphrase set, the workflow also saves an encrypted copy once a day and keeps the newest three (up to 90 days). Live-captured economy and ult data can't be fetched again, so this is worth setting.
4. **Backfill:** under *Actions → Update tracker → Run workflow*, enter a start date such as `2026-01-01`. Agent comps and round results for past series are stored. Buy types and ults start building up from the next live match.

Without `GRID_API_KEY`, the workflow publishes a preview built from made-up sample data, with a banner saying so.

GitHub pauses scheduled workflows in public repos after 60 days with no activity. The workflow commits a snapshot of the site's aggregated stats to `backup/stats.json` once a month, which should prevent that. If it ever happens, re-enable the workflow from the Actions tab.

### How full live matches are caught
GitHub starts scheduled runs only about once an hour, so `.github/workflows/update.yml` doesn't rely on one starting at the right moment:

- **Waiting:** if a series is scheduled in the next 3 hours, the run stays and checks every 30 seconds whether it has started.
- **Watching:** each live series is polled every 10 seconds, evenly spaced to fit GRID's limit. The site is republished every hour meanwhile.
- **Handoff:** GitHub stops any job after 6 hours. From 4.5 hours on, the run ends at the first moment no map is being played, or after about 5.5 hours at the latest. If a series is still live or due, it starts the next run, which is watching again about a minute later. Ult points and the last round are stored, so an ult during the gap is still noticed, though it may not be placeable in one round. A buy phase that falls entirely inside the gap is missed.
- **Stopping:** with nothing live or due, a run ends within a minute or so and starts nothing. Series scheduled more than 12 hours ago are ignored, so a series GRID never closes can't keep it going.

To test the handoff, use *Actions → Update tracker → Run workflow* and tick `test_handoff`.

## Run it locally

Requires Python 3.10 or newer, with no other dependencies.

```sh
export GRID_API_KEY=...            # your key, in your own shell only
python -m tracker collect --since 2026-01-01
python -m tracker live             # polls until no VCT series is live
python -m tracker analyze          # writes site/data.json
python -m http.server -d site 8000 # open http://localhost:8000
```

To preview the dashboard without a key, run `python -m tracker sample`, which uses made-up data.

### Test with the sandbox feed
GRID's 24/7 sandbox loop feed plays a series on repeat. Copy its series id from the Open Access portal, then run:

```sh
python -m tracker --db data/sandbox.db live --minutes 20 --series <sandbox-series-id>
python -m tracker --db data/sandbox.db analyze
```

You can also start it from *Actions → Update tracker → Run workflow* with the `sandbox_series` input. Note that this run writes to the main database.

### Tests
```sh
python -m unittest discover -s tests -t .
```

## How it works

1. **Collect** (`tracker/collect.py`): lists Valorant series from Central Data and stores maps, comps and rounds for each finished series.
2. **Live** (`tracker/live.py`): waits for scheduled series, then polls each live one within the per-series limit, recording round economy and ult usage.
3. **Store** (`tracker/db.py`): saves everything to SQLite.
4. **Analyze** (`tracker/analyze.py`): writes aggregated rows only to `site/data.json`.
5. **Share** (`site/`): a static dashboard that filters and sums those rows in the browser.

## Audience and data use

- Built for members and competitive rosters of Panther Esports at FIU, for learning, scouting practice and club content.
- **Non-commercial:** no paid features, ads or resale of data.
- **No betting:** no odds, wagering or gambling use of any kind.
- Raw data is not redistributed. The database stays in the private Actions cache, and the site shows only aggregated stats.
- Follows the GRID Open Access terms and Riot Games' policies for community projects, with attribution to GRID and Riot.

## Roadmap

- **Phase 1:** API access, ingestion and schema (done, pending live verification)
- **Phase 2:** Agent comp and buy-round analysis across all maps (built)
- **Phase 3:** Ult usage tracking and the club dashboard (built, fills in as live matches are captured)
- **Phase 4:** Open-source tooling for other collegiate clubs

---

VALORANT and VCT are trademarks of Riot Games. Data provided through GRID Open Access. This project is not affiliated with or endorsed by Riot Games or GRID.
