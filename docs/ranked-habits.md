# Ranked habits

`site/habits.html` finds patterns that cost a player rounds in their ranked matches. Until Riot approves the app and Riot Sign On is available, it runs on made-up matches. No page links to it yet.

## Files

| File | What it does |
|---|---|
| `site/habits/engine.js` | The analysis. Takes Riot `MatchDto` objects (VAL-MATCH-V1) and one player's PUUID |
| `site/habits/sample.js` | Simulates made-up matches in the same shape |
| `site/habits/content.js` | Map names and agent roles |
| `site/habits/page.js` | The page |
| `tests/habits/engine.test.js` | `node --test tests/habits/engine.test.js` |

## Habits

Dying first, dying untraded (5 seconds), giving the first kill back (10 seconds), dying while two or more players up, quiet attack and defense rounds (no kill, assist, survival or trade), buying out of step with the team, losing after the first kill, losing after planting, playing on after two straight losses, and losing on one map.

## How a habit is judged

- **Comparison:** players in the same role in the same matches, so rank is already matched. Team habits compare with the opposing teams. Map and after-losses habits compare with the player's own other matches.
- **Uncertainty:** worked out from match to match, because rounds in one match are not independent.
- **Many habits at once:** Benjamini-Hochberg keeps the expected share of false habits among "clear" ones at 10%.
- **Too little data:** at least 8 matches (5 for a map or after losses) and 20 chances, or the page says so.
- **Rounds lost:** for personal habits, extra occurrences times how much less often teams won rounds where it happened. It is an association, not proof of cause.

In 600 simulated players with no planted habit, 9% were wrongly shown a "clear" one. This says the statistics work on simulated matches. It does not show that the match reading is right on real ones.

## Riot's rules (checked December 24, 2026)

- Showing a player their own match history and stats after Riot Sign On is an approved use. Feedback after a game is allowed; live instructions during one are not.
- No skill rating or rank estimate, which Riot prohibits. The page has none.
- No other player is named or listed. They count only toward pooled averages.
- Tips are options, not one correct answer, because products may not remove decisions from the player.

Sources: [VALORANT docs](https://developer.riotgames.com/docs/valorant), [VALORANT API policy](https://support-developer.riotgames.com/hc/en-us/articles/22698769097107-VALORANT).

## Before it goes live

1. Update the app's description in Riot's developer portal: the pending application covers scrim stats and a personal match list, not habit analysis. Update the privacy page to say other players' rounds feed pooled averages.
2. Check these against real matches: whether `economy.remaining` is the money left after buying, whether round times start when the buy phase ends, and the result codes for time-outs and surrenders.
3. Revives are not recorded as events. A round where someone dies twice is left out of the habits that need a count of living players, but a revived player who survives still counts as dead.
4. Replace the sample ids in `content` with VAL-CONTENT-V1, and add new agents to `ROLES`.
