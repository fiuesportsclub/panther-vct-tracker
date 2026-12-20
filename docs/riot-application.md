# Riot production key application: Club scrims

This is everything needed to apply for a Riot **production key** for the Club scrims page (`site/scrims.html`). Until Riot approves it, the page runs on made-up sample data.

## What Riot requires

These rules come from Riot's developer docs and policy pages, checked December 20, 2026:

- **VALORANT has no personal keys.** Only production keys are offered, and personal-key applications for VALORANT are rejected.
- **Every VALORANT app must use Riot Sign On (RSO).** Players opt in on Riot's own login page, and RSO is only available with a production key.
- **The app must be public.** Riot does not approve apps that are "designed for personal use only." That is why anyone can sign in to see their own matches, and the club stats are one feature on top of that.
- **No scouting.** Riot does not allow showing an opponent's stats before a match. The page never names or lists players from the other team.
- **You need a working website.** A GitHub repo or source code is not enough. Before approval you can show placeholder data, screenshots or a video. The site must link to its Terms of Service and Privacy Policy.
- **You must prove you own the domain.** Riot gives you a text string to upload to your site. There is no other way to verify.
- **Review usually takes about a week**, and can take up to three weeks.

Sources: [VALORANT docs](https://developer.riotgames.com/docs/valorant), [VALORANT API policy](https://support-developer.riotgames.com/hc/en-us/articles/22698769097107-VALORANT), [Production key applications](https://support-developer.riotgames.com/hc/en-us/articles/22801383038867-Production-Key-Applications), [FAQs](https://developer.riotgames.com/docs/faqs).

## What Riot's match data gives us

From the VAL-MATCH-V1 match schema, the fields we would use are:

| Stat | Field |
|---|---|
| Custom game or not | `matchInfo.provisioningFlowId`, `matchInfo.customGameName`, `matchInfo.queueId` |
| Agent comps | `players[].characterId`, `players[].teamId` |
| Round wins and how each round ended | `roundResults[].winningTeam`, `roundResults[].roundResultCode`, `roundResults[].winningTeamRole` |
| Buy types | `roundResults[].playerStats[].economy.loadoutValue`, summed for each team |
| Ult usage in each round | `roundResults[].playerStats[].ability.ultimateEffects` |
| Ults in each match | `players[].stats.abilityCasts.ultimateCasts` |

Unlike GRID Open Access, this data is stored for every finished match, so buy types and ults don't need live polling.

Riot's docs don't say whether custom games show up in every member's match list. We'll confirm that with the key once it's approved.

## Answers for the application form

**Product name:** Panther Esports Stats

**Product URL:** the address of the site once your domain is set up (see step 2 below)

**Game:** VALORANT

**Product description** (paste as is):

> Panther Esports Stats is a free, non-commercial website run by Panther Esports, the student esports club at Florida International University (FIU). Any VALORANT player can sign in with Riot Sign On to see their own recent matches. When club members sign in, the custom games they play together as a team (scrims) are combined into team practice stats: our agent comps by map, round win rate by buy type (from team loadout value), pistol rounds, how rounds were won or lost, and how often each of our agents used their ultimate and the round win rate when they did. These stats help our team review practice and plan what to work on.
>
> Players are only included after they opt in through RSO. We show a player's personal match list only to that player. For anyone who has not signed in, including everyone on the other team in a scrim, we keep only team totals that can't identify anyone (for example, the other team's total loadout value in a round). We never store or show their names or account IDs. There is no scouting: the site never shows an opponent's stats. Members can stop sharing and have their data deleted from the site at any time. There are no ads, no payments and no betting use.

**APIs used:** RSO (OAuth sign-in), ACCOUNT-V1 `/riot/account/v1/accounts/me`, VAL-MATCH-V1 matchlist by PUUID and match by ID.

**User flow** (paste as is, and add the screenshots from step 3):

> 1. A player opens the Club scrims page and presses Sign in with Riot.
> 2. They log in on Riot's page and agree to share their data.
> 3. Our backend reads their match list and match details.
> 4. They see their own recent matches. If they are a club member, custom games where at least three signed-in members were on the same team are added to the team's scrim stats.
> 5. They can press "Stop sharing and delete my data" at any time.

**Monetization:** None. The site is free, with no ads and no paid features.

**Expected users:** about 30 to 60 club members at first. Usage is light: match history is refreshed after scrims, not polled constantly.

## What gets built after approval

GitHub Pages only serves static files, but RSO needs a server to keep the client secret and swap login codes for tokens. After approval, the plan is:

1. A small serverless backend on a free tier (for example Cloudflare Workers with its database) handles RSO sign-in, opt-out and deletion, and fetches match data after scrims.
2. The backend writes the same aggregated data the sample uses. The Scrims page switches from sample to real data, and the preview banner goes away.
3. The production key and RSO client secret are stored as secrets in the backend's settings, never in the repo or in chat.

## Domain verification

Riot checks a file named `riot.txt` at the **root** of your site, for example `https://example.com/riot.txt` ([how to verify](https://developer.riotgames.com/how-to-verify-site.html)). The file holds a text string that Riot gives you after you apply.

This repo's site is served at `https://fiuesportsclub.github.io/panther-vct-tracker/`, so a file in `site/` ends up under `/panther-vct-tracker/` and not at the root. There are two ways to fix that:

- **Free:** create a public repo named exactly `fiuesportsclub.github.io` and put `riot.txt` in it. GitHub serves that repo at the root, `https://fiuesportsclub.github.io/riot.txt`. Riot's page doesn't say whether it accepts github.io addresses, so this might be refused.
- **About $10–15 a year:** buy a domain and point this repo's Pages site at it (*Settings → Pages → Custom domain*). The site is then at the domain's root, so `riot.txt` can go in `site/`. Riot is sure to accept this.

After Riot verifies the site, its guide says to take the file down.
