"""GraphQL documents for GRID Open Access (Central Data and Series State).

Valorant-only fields are requested through inline fragments (`... on XxxValorant`).
Economy (money, loadoutValue) and ultimatePoints exist only on the game-level snapshot,
never on round segments, which is why the live poller exists.
"""

LIST_SERIES = """
query ListSeries($after: Cursor, $from: String!, $to: String!, $titleId: ID!) {
  allSeries(
    filter: { titleId: $titleId, startTimeScheduled: { gte: $from, lte: $to } }
    orderBy: StartTimeScheduled
    orderDirection: ASC
    first: 50
    after: $after
  ) {
    pageInfo { hasNextPage endCursor }
    edges {
      node {
        id
        startTimeScheduled
        tournament { id name }
        teams { baseInfo { id name } }
      }
    }
  }
}
"""

# Finished-series summary: maps, agents, round results. Works for past series.
SERIES_SUMMARY = """
query SeriesSummary($id: ID!) {
  seriesState(id: $id) {
    id
    started
    finished
    startedAt
    format
    teams { id name won score }
    games {
      id
      sequenceNumber
      finished
      map { name }
      titleVersion { name }
      teams {
        id
        name
        side
        won
        score
        players { id name character { name } }
      }
      segments {
        sequenceNumber
        type
        teams {
          id
          side
          won
          ... on SegmentTeamStateValorant { winType }
        }
      }
    }
  }
}
"""

# Live snapshot: everything above plus economy, ult points and who is alive right now.
SERIES_LIVE = """
query SeriesLive($id: ID!) {
  seriesState(id: $id) {
    id
    started
    finished
    updatedAt
    games {
      id
      sequenceNumber
      started
      finished
      map { name }
      clock { currentSeconds ticking ticksBackwards type }
      teams {
        id
        name
        side
        won
        score
        ... on GameTeamStateValorant { money loadoutValue }
        players {
          id
          name
          character { name }
          ... on GamePlayerStateValorant { alive money loadoutValue ultimatePoints }
        }
      }
      segments {
        sequenceNumber
        type
        started
        finished
        teams {
          id
          side
          won
          ... on SegmentTeamStateValorant { winType }
        }
      }
    }
  }
}
"""
