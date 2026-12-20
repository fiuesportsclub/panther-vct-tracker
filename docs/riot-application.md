# Riot production key application: Team scrims

This is everything needed to apply for a Riot **production key** for the Team scrims page (`site/scrims.html`). Until Riot approves it, the page runs on made-up sample data.

## What Riot requires

These rules come from Riot's developer docs and policy pages, checked December 20, 2026:

- **VALORANT has no personal keys.** Only production keys are offered, and personal-key applications for VALORANT are rejected.
- **Every VALORANT app must use Riot Sign On (RSO).** Players opt in on Riot's own login page, and RSO is only available with a production key.
- **The app must be public and not exclusive.** Riot does not approve apps that are "designed for personal use only." That is why any player can sign in to see their own matches, and any team can use the scrim stats. Panther Esports is the first team, not the only one.
- **No scouting.** Riot does not allow showing an opponent's stats before a match. The page never names or lists players from the other team.
- **You need a working website.** A GitHub repo or source code is not enough. Before approval you can show placeholder data, screenshots or a video. The site must link to its Terms of Service and Privacy Policy.
- **You must prove you own the domain.** Riot gives you a text string to upload to your site. There is no other way to verify.
- **Review usually takes about a week**, and can take up to three weeks.
- **Credit Riot on the site.** Riot's ["Legal Jibber Jabber" policy](https://www.riotgames.com/en/legal) asks fan projects to show this notice, which is now in every page's footer: "Panther Esports Stats was created under Riot Games' "Legal Jibber Jabber" policy using assets owned by Riot Games. Riot Games does not endorse or sponsor this project." The same policy bars Riot logos and trademarks in the project's name, domain or social accounts.
- **One developer account per person.** The application is filed from the applicant's own Riot developer account, which is fine for a club project. The repo and site are owned by the applicant's personal GitHub account (`trickypenny8285`), and Panther Esports is the first team using it.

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

**Product URL:** https://stats.mossmaiolo.com/

**Game:** VALORANT

**Product description** (paste as is):

> Panther Esports Stats is a free, non-commercial website built and run by a member of Panther Esports, the student esports club at Florida International University (FIU). It is open to any VALORANT player and any team. Any player can sign in with Riot Sign On to see their own recent matches. Any player can also create a team, or join one with an invite code from its captain. Custom games where at least three signed-in teammates played on the same side count as that team's scrims, and are combined into practice stats that only that team's members can see: agent comps by map, round win rate by buy type (from team loadout value), pistol rounds, how rounds were won or lost, and how often each agent used their ultimate and the round win rate when they did. Panther Esports is the first team using it, and we plan to share it with other collegiate and amateur teams.
>
> Players are only included after they opt in through RSO. We show a player's personal match list only to that player. For anyone who has not signed in, including everyone on the other team in a scrim, we keep only team totals that can't identify anyone (for example, the other team's total loadout value in a round). We never store or show their names or account IDs. There is no scouting: the site never shows an opponent's stats. Members can stop sharing and have their data deleted from the site at any time. There are no ads, no payments and no betting use.

**APIs used:** RSO (OAuth sign-in), ACCOUNT-V1 `/riot/account/v1/accounts/me`, VAL-MATCH-V1 matchlist by PUUID and match by ID.

**User flow** (paste as is, and add the screenshots from step 3):

> 1. A player opens the Team scrims page, reads the notice next to the button that linking their Riot account makes their player data public, and presses Sign in with Riot.
> 2. They log in on Riot's page and agree to share their data.
> 3. Our backend reads their match list and match details.
> 4. They see their own recent matches.
> 5. Optionally, they create a team or join one with an invite code. Custom games where at least three signed-in teammates were on the same side are added to that team's scrim stats, which only its members can see.
> 6. They can press "Stop sharing and delete my data" at any time.

**Monetization:** None. The site is free, with no ads and no paid features.

**Expected users:** about 30 to 60 players from Panther Esports at first, then other teams that sign up. Usage is light: match history is refreshed after scrims, not polled constantly.

## What gets built after approval

GitHub Pages only serves static files, but RSO needs a server to keep the client secret and swap login codes for tokens. After approval, the plan is:

1. A small serverless backend on a free tier (for example Cloudflare Workers with its database) handles RSO sign-in, opt-out and deletion, and fetches match data after scrims.
2. The backend writes the same aggregated data the sample uses. The Scrims page switches from sample to real data, and the preview banner goes away.
3. The production key and RSO client secret are stored as secrets in the backend's settings, never in the repo or in chat.

## Domain verification

Riot checks a file named `riot.txt` at the **root** of your site, for example `https://example.com/riot.txt` ([how to verify](https://developer.riotgames.com/how-to-verify-site.html)). The file holds a text string that Riot gives you after you apply.

The site is served at `https://stats.mossmaiolo.com/` (a subdomain of the operator's personal domain, set as this repo's GitHub Pages custom domain), so the root of the site is the root of that address. Riot's string goes in `site/riot.txt`, which is published at `https://stats.mossmaiolo.com/riot.txt`.

Setup, done once:

1. **Cloudflare DNS** for `mossmaiolo.com`: add a `CNAME` record, name `stats`, target `trickypenny8285.github.io`, proxy status **DNS only** (grey cloud), so GitHub can issue the HTTPS certificate.
2. **GitHub:** repo *Settings → Pages → Custom domain*: `stats.mossmaiolo.com`, then tick *Enforce HTTPS* once the certificate is ready. With the Actions deploy, this setting replaces a `CNAME` file.
3. **Recommended:** verify `mossmaiolo.com` under your account's *Settings → Pages* so no other GitHub account can claim its subdomains ([GitHub docs](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/verifying-your-custom-domain-for-github-pages)).

After Riot verifies the site, its guide says to take the file down.
