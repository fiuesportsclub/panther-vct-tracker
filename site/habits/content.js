"use strict";
/* Names for the ids in Riot's match data. On the live site, agent ids and map paths come from
   VAL-CONTENT-V1. Riot's content data has no roles, so they are listed here by agent name.
   An agent missing from ROLES is left out of role comparisons rather than guessed. */
(function (root) {
  const ROLES = {
    Duelist: ["Iso", "Jett", "Neon", "Phoenix", "Raze", "Reyna", "Waylay", "Yoru"],
    Initiator: ["Breach", "Fade", "Gekko", "KAY/O", "Skye", "Sova", "Tejo"],
    Controller: ["Astra", "Brimstone", "Clove", "Harbor", "Omen", "Viper"],
    Sentinel: ["Chamber", "Cypher", "Deadlock", "Killjoy", "Sage", "Veto", "Vyse"],
  };
  const MAPS = {
    "/Game/Maps/Ascent/Ascent": "Ascent", "/Game/Maps/Duality/Duality": "Bind",
    "/Game/Maps/Triad/Triad": "Haven", "/Game/Maps/Bonsai/Bonsai": "Split",
    "/Game/Maps/Jam/Jam": "Lotus", "/Game/Maps/Juliett/Juliett": "Sunset",
    "/Game/Maps/Port/Port": "Icebox", "/Game/Maps/Foxtrot/Foxtrot": "Breeze",
    "/Game/Maps/Canyon/Canyon": "Fracture", "/Game/Maps/Pitt/Pitt": "Pearl",
    "/Game/Maps/Infinity/Infinity": "Abyss", "/Game/Maps/Rook/Rook": "Corrode",
  };
  const roleOf = (name) => Object.keys(ROLES).find((r) => ROLES[r].includes(name)) || null;
  const api = { ROLES, MAPS, roleOf };
  if (typeof module === "object" && module.exports) module.exports = api; else root.HabitContent = api;
})(typeof self !== "undefined" ? self : this);
