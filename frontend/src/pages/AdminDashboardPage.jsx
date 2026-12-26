import { useCallback, useEffect, useMemo, useState } from "react";
import { Activity, CalendarClock, PlusCircle, Shield, Trophy } from "lucide-react";
import { Link } from "react-router-dom";

import PageHeader from "../components/common/PageHeader.jsx";
import ResponsiveTable from "../components/common/ResponsiveTable.jsx";
import StatusBadge from "../components/common/StatusBadge.jsx";
import EmptyState from "../components/feedback/EmptyState.jsx";
import ErrorMessage from "../components/feedback/ErrorMessage.jsx";
import LoadingSpinner from "../components/feedback/LoadingSpinner.jsx";
import {
  countMatchesByStatus,
  formatMatchStartTime,
  sortMatchesForDisplay,
} from "../features/matches/matchUtils.js";
import SeoHead from "../seo/SeoHead.jsx";
import { listAdminMatches } from "../services/api/adminService.js";
import { listMatches } from "../services/api/matchesService.js";

export default function AdminDashboardPage() {
  const [matches, setMatches] = useState([]);
  const [adminMatchIdByCode, setAdminMatchIdByCode] = useState({});
  const [metaTotal, setMetaTotal] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadDashboard = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [data, adminData] = await Promise.all([
        listMatches({ limit: 100, offset: 0 }),
        listAdminMatches({ limit: 100, offset: 0 }).catch(() => null),
      ]);
      const items = Array.isArray(data?.matches) ? data.matches : [];
      setMatches(items);
      setMetaTotal(typeof data?.meta?.total === "number" ? data.meta.total : items.length);
      const idMap = {};
      if (Array.isArray(adminData?.matches)) {
        for (const am of adminData.matches) {
          if (am?.id && Number.isInteger(am.match_id)) {
            idMap[am.id] = am.match_id;
          }
        }
      }
      setAdminMatchIdByCode(idMap);
    } catch (err) {
      setError(err?.message || "Unable to load match overview.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadDashboard();
  }, [loadDashboard]);

  const counts = useMemo(() => countMatchesByStatus(matches), [matches]);
  const recentMatches = useMemo(
    () => sortMatchesForDisplay(matches).slice(0, 8),
    [matches]
  );

  const isPartialDirectory =
    typeof metaTotal === "number" && metaTotal > matches.length;

  const statCards = [
    { label: "Loaded Matches", value: counts.all, icon: Trophy, status: null },
    { label: "Live", value: counts.live, icon: Activity, status: "live" },
    { label: "Scheduled", value: counts.scheduled, icon: CalendarClock, status: "scheduled" },
    { label: "Completed", value: counts.completed, icon: Shield, status: "completed" },
    { label: "Abandoned", value: counts.abandoned, icon: Shield, status: "abandoned" },
  ];

  const matchColumns = [
    {
      key: "id",
      header: "External Code",
      render: (m) => <code className="small text-body">{m.id}</code>,
    },
    {
      key: "fixture",
      header: "Match",
      render: (m) => (
        <span className="fw-semibold text-body">
          {m.team_a?.name} vs {m.team_b?.name}
        </span>
      ),
    },
    {
      key: "format",
      header: "Format",
      render: (m) => <span className="kb-tabular">{m.format}</span>,
    },
    {
      key: "status",
      header: "Status",
      render: (m) => <StatusBadge status={m.status} />,
    },
    {
      key: "start_at",
      header: "Start",
      render: (m) => (
        <span className="text-muted small kb-tabular">
          {formatMatchStartTime(m.start_at) || "—"}
        </span>
      ),
    },
    {
      key: "actions",
      header: "Actions",
      align: "end",
      render: (m) => {
        const numericId = adminMatchIdByCode[m.id];
        return (
          <div className="d-inline-flex flex-wrap justify-content-end gap-2">
            {numericId && (
              <Link
                to={`/admin/matches/${numericId}`}
                className="btn btn-kb-secondary btn-sm"
              >
                Manage
              </Link>
            )}
            <Link
              to={`/matches/${encodeURIComponent(m.id)}`}
              className="btn btn-kb-secondary btn-sm"
            >
              Match Centre
            </Link>
          </div>
        );
      },
    },
  ];

  return (
    <>
      <SeoHead
        title="Admin Console"
        description="Krikbuzz Live match administration."
        canonicalPath="/admin"
        noindex
      />

      <PageHeader
        title="Admin Console"
        subtitle="Manage matches, squads, and live simulation controls."
        actions={
          <>
            <Link
              to="/admin/matches?create=1"
              className="btn btn-kb-primary btn-sm d-inline-flex align-items-center gap-1"
            >
              <PlusCircle size={15} aria-hidden="true" />
              <span>Create Match</span>
            </Link>
            <Link to="/admin/matches" className="btn btn-kb-secondary btn-sm">
              Manage Matches &amp; Squads
            </Link>
          </>
        }
      />

      {loading && (
        <div className="py-4">
          <LoadingSpinner label="Loading admin dashboard..." size="md" />
        </div>
      )}

      {!loading && error && (
        <ErrorMessage
          title="Could not load admin dashboard"
          message={error}
          onRetry={loadDashboard}
        />
      )}

      {!loading && !error && (
        <>
          {isPartialDirectory && (
            <div className="alert alert-light border small mb-4" role="status">
              Showing statistics for the first {matches.length} matches returned out of{" "}
              <strong className="kb-tabular">{metaTotal}</strong> total matches in the directory.
            </div>
          )}

          <section aria-label="Match status counts" className="row g-3 mb-4">
            {statCards.map((card) => {
              const Icon = card.icon;
              return (
                <div key={card.label} className="col-6 col-md-4 col-lg">
                  <div className="kb-card p-3 h-100">
                    <div className="d-flex align-items-center justify-content-between gap-2 mb-2">
                      <span className="small text-muted fw-medium">{card.label}</span>
                      <Icon size={16} className="text-primary" aria-hidden="true" />
                    </div>
                    <div className="fs-3 fw-bold kb-tabular text-body">{card.value}</div>
                  </div>
                </div>
              );
            })}
          </section>

          <section aria-labelledby="admin-recent-matches-heading" className="kb-card p-3 p-md-4">
            <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 pb-3 mb-3 border-bottom">
              <div>
                <h2 id="admin-recent-matches-heading" className="kb-section-title mb-0">
                  Active Directory Matches
                </h2>
                <p className="text-muted small mb-0">
                  Loaded from public <code>GET /api/matches</code> (newest/live first).
                </p>
              </div>
              <Link to="/admin/matches" className="btn btn-kb-secondary btn-sm">
                Open Match Management
              </Link>
            </div>

            {recentMatches.length === 0 ? (
              <EmptyState
                title="No matches found"
                description="Create your first match to begin managing squads and live play."
                action={
                  <Link to="/admin/matches?create=1" className="btn btn-kb-primary btn-sm">
                    Create Match
                  </Link>
                }
              />
            ) : (
              <ResponsiveTable
                caption="Recent Krikbuzz Live matches"
                columns={matchColumns}
                rows={recentMatches}
                rowKey={(m) => m.id}
              />
            )}
          </section>
        </>
      )}
    </>
  );
}
