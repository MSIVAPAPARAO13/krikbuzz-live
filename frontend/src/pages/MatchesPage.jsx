import { useCallback, useEffect, useMemo, useState } from "react";
import { RotateCcw, Search } from "lucide-react";

import PageHeader from "../components/common/PageHeader.jsx";
import MatchCard from "../components/cricket/MatchCard.jsx";
import EmptyState from "../components/feedback/EmptyState.jsx";
import ErrorMessage from "../components/feedback/ErrorMessage.jsx";
import LoadingSpinner from "../components/feedback/LoadingSpinner.jsx";
import {
  countMatchesByStatus,
  filterMatches,
  MATCH_FORMAT_OPTIONS,
  MATCH_STATUS_FILTERS,
  sortMatchesForDisplay,
} from "../features/matches/matchUtils.js";
import SeoHead from "../seo/SeoHead.jsx";
import { listMatches } from "../services/api/matchesService.js";

export default function MatchesPage() {
  const [matches, setMatches] = useState([]);
  const [metaTotal, setMetaTotal] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [formatFilter, setFormatFilter] = useState("all");

  const loadMatches = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await listMatches({ limit: 100, offset: 0 });
      const items = Array.isArray(data?.matches) ? data.matches : [];
      setMatches(items);
      setMetaTotal(typeof data?.meta?.total === "number" ? data.meta.total : items.length);
    } catch (err) {
      setError(err?.message || "Unable to load matches.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadMatches();
  }, [loadMatches]);

  const sortedMatches = useMemo(() => sortMatchesForDisplay(matches), [matches]);
  const statusCounts = useMemo(() => countMatchesByStatus(matches), [matches]);
  const filteredMatches = useMemo(
    () =>
      filterMatches(sortedMatches, {
        query: searchQuery,
        status: statusFilter,
        format: formatFilter,
      }),
    [sortedMatches, searchQuery, statusFilter, formatFilter]
  );

  const hasActiveFilters =
    searchQuery.trim().length > 0 || statusFilter !== "all" || formatFilter !== "all";

  const clearFilters = () => {
    setSearchQuery("");
    setStatusFilter("all");
    setFormatFilter("all");
  };

  return (
    <>
      <SeoHead
        title="Cricket Matches Directory"
        description="Browse and filter live, scheduled, and completed cricket matches on Krikbuzz Live."
        canonicalPath="/matches"
      />

      <PageHeader
        title="Matches"
        subtitle="Discover live, upcoming, and completed cricket fixtures."
      />

      {/* Search & Filter Controls */}
      <section aria-label="Match discovery filters" className="kb-card p-3 p-md-4 mb-4">
        <div className="row g-3 align-items-end">
          <div className="col-12 col-md-6">
            <label htmlFor="match-search" className="form-label fw-medium small mb-1">
              Search matches
            </label>
            <div className="input-group">
              <span className="input-group-text bg-white text-muted" aria-hidden="true">
                <Search size={16} />
              </span>
              <input
                id="match-search"
                type="search"
                className="form-control"
                placeholder="Search by team name, short code, venue, or match code..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </div>
          </div>

          <div className="col-12 col-sm-6 col-md-3">
            <label htmlFor="match-format-filter" className="form-label fw-medium small mb-1">
              Format
            </label>
            <select
              id="match-format-filter"
              className="form-select"
              value={formatFilter}
              onChange={(e) => setFormatFilter(e.target.value)}
            >
              <option value="all">All formats</option>
              {MATCH_FORMAT_OPTIONS.map((fmt) => (
                <option key={fmt} value={fmt}>
                  {fmt}
                </option>
              ))}
            </select>
          </div>

          <div className="col-12 col-sm-6 col-md-3 d-flex justify-content-sm-end">
            {hasActiveFilters && (
              <button
                type="button"
                className="btn btn-kb-secondary w-100 d-inline-flex align-items-center justify-content-center gap-1"
                onClick={clearFilters}
              >
                <RotateCcw size={14} aria-hidden="true" />
                <span>Clear filters</span>
              </button>
            )}
          </div>
        </div>

        <div
          className="d-flex flex-wrap align-items-center gap-2 mt-3 pt-3 border-top"
          role="group"
          aria-label="Filter matches by status"
        >
          {MATCH_STATUS_FILTERS.map((option) => {
            const isActive = statusFilter === option.value;
            const count = statusCounts[option.value] ?? 0;
            return (
              <button
                key={option.value}
                type="button"
                className={`btn btn-sm kb-filter-pill kb-tabular ${isActive ? "active" : ""}`.trim()}
                aria-pressed={isActive}
                onClick={() => setStatusFilter(option.value)}
              >
                {option.label} ({count})
              </button>
            );
          })}
        </div>
      </section>

      {loading && (
        <div className="py-4">
          <LoadingSpinner label="Loading matches..." size="md" />
        </div>
      )}

      {!loading && error && (
        <ErrorMessage
          title="Could not load matches"
          message={error}
          onRetry={loadMatches}
        />
      )}

      {!loading && !error && matches.length === 0 && (
        <EmptyState
          title="No matches found"
          description="Matches seeded or created by an administrator will appear here."
        />
      )}

      {!loading && !error && matches.length > 0 && (
        <>
          <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
            <p className="text-muted small mb-0 kb-tabular" aria-live="polite">
              Showing {filteredMatches.length} of {matches.length} loaded matches
              {typeof metaTotal === "number" && metaTotal > matches.length
                ? ` (${metaTotal} total in directory)`
                : ""}
            </p>
          </div>

          {filteredMatches.length === 0 ? (
            <EmptyState
              title="No matches match your filters"
              description="Try clearing your search text or selecting a different match status or format."
              action={
                <button
                  type="button"
                  className="btn btn-kb-secondary btn-sm"
                  onClick={clearFilters}
                >
                  Clear filters
                </button>
              }
            />
          ) : (
            <div className="row g-3">
              {filteredMatches.map((match) => (
                <div key={match.id} className="col-12 col-md-6">
                  <MatchCard match={match} />
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </>
  );
}
