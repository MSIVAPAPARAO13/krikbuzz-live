import { RefreshCw, Trophy } from "lucide-react";

import { useAuth } from "../../context/AuthContext.jsx";
import ResponsiveTable from "../common/ResponsiveTable.jsx";
import EmptyState from "../feedback/EmptyState.jsx";
import ErrorMessage from "../feedback/ErrorMessage.jsx";
import LoadingSpinner from "../feedback/LoadingSpinner.jsx";

export default function LeaderboardSection({
  entries,
  loading,
  refreshing,
  error,
  onRetry,
  onRefresh,
  lastUpdatedNote,
}) {
  const { user } = useAuth();
  const rows = Array.isArray(entries) ? entries : [];

  const columns = [
    {
      key: "rank",
      header: "#",
      numeric: true,
      render: (entry) => (
        <span className="fw-semibold kb-tabular">{entry.rank}</span>
      ),
    },
    {
      key: "display_name",
      header: "Fan",
      render: (entry) => {
        const isCurrentUser = Boolean(user?.id && entry.user_id === user.id);
        return (
          <div className="d-flex align-items-center gap-2 min-w-0">
            <span className="fw-medium text-body text-break">
              {entry.display_name}
            </span>
            {isCurrentUser && (
              <span className="badge bg-success text-white">You</span>
            )}
          </div>
        );
      },
    },
    {
      key: "points",
      header: "Pts",
      align: "end",
      numeric: true,
      render: (entry) => <span className="fw-bold">{entry.points}</span>,
    },
    {
      key: "exact_hits",
      header: "Exact",
      align: "end",
      numeric: true,
    },
    {
      key: "adjacent_hits",
      header: "Adj",
      align: "end",
      numeric: true,
    },
    {
      key: "total_predictions",
      header: "Picks",
      align: "end",
      numeric: true,
    },
  ];

  return (
    <section aria-labelledby="leaderboard-heading" className="kb-card p-3 p-md-4">
      <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 pb-3 mb-3 border-bottom">
        <div className="d-flex align-items-center gap-2">
          <Trophy size={18} className="text-primary flex-shrink-0" aria-hidden="true" />
          <div>
            <h2 id="leaderboard-heading" className="kb-section-title mb-0">
              Match Leaderboard
            </h2>
            {lastUpdatedNote && (
              <div className="text-muted small kb-tabular">{lastUpdatedNote}</div>
            )}
          </div>
        </div>

        <button
          type="button"
          className="btn btn-kb-secondary btn-sm d-inline-flex align-items-center gap-1"
          onClick={onRefresh}
          disabled={loading || refreshing}
          aria-label="Refresh match leaderboard"
        >
          <RefreshCw size={13} aria-hidden="true" />
          <span>{refreshing ? "Refreshing..." : "Refresh"}</span>
        </button>
      </div>

      {loading && (
        <div className="py-3">
          <LoadingSpinner label="Loading leaderboard..." />
        </div>
      )}

      {!loading && error && (
        <ErrorMessage
          title="Could not load leaderboard"
          message={error}
          onRetry={onRetry}
        />
      )}

      {!loading && !error && rows.length === 0 && (
        <EmptyState
          title="No scored predictions yet"
          description="Fan rankings appear here once overs with predictions settle."
        />
      )}

      {!loading && !error && rows.length > 0 && (
        <ResponsiveTable
          caption="Match prediction leaderboard"
          columns={columns}
          rows={rows}
          rowKey={(entry) => entry.user_id}
          rowClassName={(entry) =>
            user?.id && entry.user_id === user.id ? "kb-leaderboard-self" : undefined
          }
        />
      )}
    </section>
  );
}
