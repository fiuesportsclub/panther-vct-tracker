"""SQLite storage. One file, data/tracker.db by default (override with TRACKER_DB)."""
from __future__ import annotations

import os
import pathlib
import sqlite3

DEFAULT_PATH = pathlib.Path(__file__).resolve().parent.parent / "data" / "tracker.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS series (
  id TEXT PRIMARY KEY,
  start_time TEXT,
  tournament TEXT,
  region TEXT,
  teams TEXT,
  finished INTEGER DEFAULT 0,
  summary_at TEXT
);

-- One row per map played.
CREATE TABLE IF NOT EXISTS maps (
  game_id TEXT PRIMARY KEY,
  series_id TEXT NOT NULL,
  seq INTEGER,
  map TEXT,
  patch TEXT,
  finished INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS map_teams (
  game_id TEXT,
  team_id TEXT,
  team_name TEXT,
  won INTEGER,
  score INTEGER,
  comp TEXT,              -- five agents, sorted, comma separated
  PRIMARY KEY (game_id, team_id)
);

CREATE TABLE IF NOT EXISTS map_players (
  game_id TEXT,
  team_id TEXT,
  player_id TEXT,
  player_name TEXT,
  agent TEXT,
  PRIMARY KEY (game_id, player_id)
);

-- One row per team per round.
CREATE TABLE IF NOT EXISTS rounds (
  game_id TEXT,
  round_no INTEGER,
  team_id TEXT,
  side TEXT,
  won INTEGER,
  win_type TEXT,
  PRIMARY KEY (game_id, round_no, team_id)
);

-- Captured live only: team loadout value while all ten players were still alive.
CREATE TABLE IF NOT EXISTS round_economy (
  game_id TEXT,
  round_no INTEGER,
  team_id TEXT,
  loadout_value INTEGER,   -- highest team loadout seen before the first death
  money INTEGER,           -- unspent credits at that sample
  samples INTEGER,
  PRIMARY KEY (game_id, round_no, team_id)
);

-- Captured live only: an ult is counted when a player's ultimate points drop between polls.
CREATE TABLE IF NOT EXISTS ult_uses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  game_id TEXT,
  round_no INTEGER,
  round_uncertain INTEGER, -- 1 if the ult could not be placed in one round for sure
  prev_round INTEGER,      -- live round at the previous poll
  round_reason TEXT,       -- how round_no was chosen when the round changed (see live.place_ult)
  team_id TEXT,
  player_id TEXT,
  player_name TEXT,
  agent TEXT,
  points_before INTEGER,
  clock_seconds INTEGER,
  clock_ticks_backwards INTEGER,
  clock_type TEXT,         -- GRID clock type (round phase), as given
  team_alive INTEGER,
  enemy_alive INTEGER,
  team_loadout INTEGER,
  captured_at TEXT,
  UNIQUE (game_id, player_id, round_no, points_before)
);
"""


def connect(path: str | os.PathLike | None = None) -> sqlite3.Connection:
    path = pathlib.Path(path or os.environ.get("TRACKER_DB") or DEFAULT_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


# Columns added after the first release: (table, column, type). Added in place to older databases.
ADDED_COLUMNS = [
    ("ult_uses", "prev_round", "INTEGER"),
    ("ult_uses", "round_reason", "TEXT"),
]


def _migrate(conn: sqlite3.Connection) -> None:
    for table, column, kind in ADDED_COLUMNS:
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    conn.commit()
