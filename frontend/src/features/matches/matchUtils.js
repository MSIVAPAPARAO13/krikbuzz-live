export const MATCH_STATUS_ORDER = {
  live: 0,
  scheduled: 1,
  completed: 2,
  abandoned: 3,
};

export const MATCH_STATUS_FILTERS = [
  { value: "all", label: "All" },
  { value: "live", label: "Live" },
  { value: "scheduled", label: "Scheduled" },
  { value: "completed", label: "Completed" },
  { value: "abandoned", label: "Abandoned" },
];

export const MATCH_FORMAT_OPTIONS = ["T10", "T20", "ODI", "TEST"];

/**
 * Sort matches with live matches first, followed by scheduled, completed, and
 * abandoned, preserving original backend ordering within each status group.
 */
export function sortMatchesForDisplay(matches) {
  if (!Array.isArray(matches)) {
    return [];
  }
  return matches
    .map((match, index) => ({ match, index }))
    .sort((a, b) => {
      const rankA = MATCH_STATUS_ORDER[String(a.match?.status || "").toLowerCase()] ?? 99;
      const rankB = MATCH_STATUS_ORDER[String(b.match?.status || "").toLowerCase()] ?? 99;
      if (rankA !== rankB) {
        return rankA - rankB;
      }
      return a.index - b.index;
    })
    .map((entry) => entry.match);
}

/**
 * Filter matches client-side across team names, short codes, venue, match code,
 * status, and format without inventing unsupported backend query parameters.
 */
export function filterMatches(matches, { query = "", status = "all", format = "all" } = {}) {
  if (!Array.isArray(matches)) {
    return [];
  }
  const normalizedQuery = String(query || "").trim().toLowerCase();
  const normalizedStatus = String(status || "all").toLowerCase();
  const normalizedFormat = String(format || "all").toUpperCase();

  return matches.filter((match) => {
    if (!match || typeof match !== "object") {
      return false;
    }
    if (
      normalizedStatus !== "all" &&
      String(match.status || "").toLowerCase() !== normalizedStatus
    ) {
      return false;
    }
    if (
      normalizedFormat !== "ALL" &&
      String(match.format || "").toUpperCase() !== normalizedFormat
    ) {
      return false;
    }
    if (!normalizedQuery) {
      return true;
    }

    const searchableParts = [
      match.id,
      match.venue,
      match.team_a?.name,
      match.team_a?.short_name,
      match.team_b?.name,
      match.team_b?.short_name,
    ]
      .filter(Boolean)
      .map((part) => String(part).toLowerCase());

    return searchableParts.some((part) => part.includes(normalizedQuery));
  });
}

export function countMatchesByStatus(matches) {
  const counts = {
    all: 0,
    live: 0,
    scheduled: 0,
    completed: 0,
    abandoned: 0,
  };
  if (!Array.isArray(matches)) {
    return counts;
  }
  for (const match of matches) {
    if (!match || typeof match !== "object") continue;
    counts.all += 1;
    const key = String(match.status || "").toLowerCase();
    if (Object.prototype.hasOwnProperty.call(counts, key)) {
      counts[key] += 1;
    }
  }
  return counts;
}

export function formatMatchStartTime(startAt) {
  if (!startAt) {
    return null;
  }
  const parsed = new Date(startAt);
  if (Number.isNaN(parsed.getTime())) {
    return null;
  }
  try {
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    }).format(parsed);
  } catch {
    return parsed.toISOString();
  }
}
