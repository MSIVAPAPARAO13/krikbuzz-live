import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Play, PlusCircle, RotateCcw, Search, Wrench } from "lucide-react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";

import AdminMatchEditorPanel from "../components/admin/AdminMatchEditorPanel.jsx";
import AdminSquadPanel from "../components/admin/AdminSquadPanel.jsx";
import { PrimaryButton, SecondaryButton } from "../components/common/Buttons.jsx";
import PageHeader from "../components/common/PageHeader.jsx";
import ResponsiveTable from "../components/common/ResponsiveTable.jsx";
import StatusBadge from "../components/common/StatusBadge.jsx";
import ConfirmDialog from "../components/feedback/ConfirmDialog.jsx";
import EmptyState from "../components/feedback/EmptyState.jsx";
import ErrorMessage from "../components/feedback/ErrorMessage.jsx";
import LoadingSpinner from "../components/feedback/LoadingSpinner.jsx";
import {
  extractKnownTeamsFromMatches,
  MATCH_FORMAT_VALUES,
  MATCH_STATUS_VALUES,
  parsePositiveIntId,
  validateCreateMatchInput,
} from "../features/admin/adminUtils.js";
import {
  countMatchesByStatus,
  filterMatches,
  formatMatchStartTime,
  MATCH_FORMAT_OPTIONS,
  MATCH_STATUS_FILTERS,
  sortMatchesForDisplay,
} from "../features/matches/matchUtils.js";
import SeoHead from "../seo/SeoHead.jsx";
import {
  createMatch,
  createTeam,
  getAdminMatch,
  listAdminMatches,
  listAdminTeams,
  listMatchSquad,
  simulateDelivery,
} from "../services/api/adminService.js";
import { listMatches } from "../services/api/matchesService.js";

export default function AdminMatchesPage() {
  const { matchId: routeMatchId } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();

  // Directory state
  const [matches, setMatches] = useState([]);
  const [adminMatchIdByCode, setAdminMatchIdByCode] = useState({});
  const [dbTeams, setDbTeams] = useState([]);
  const [metaTotal, setMetaTotal] = useState(null);
  const [loadingList, setLoadingList] = useState(true);
  const [listError, setListError] = useState(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [formatFilter, setFormatFilter] = useState("all");

  // Create match form state
  const [showCreateForm, setShowCreateForm] = useState(
    () => searchParams.get("create") === "1"
  );
  const [createDraft, setCreateDraft] = useState({
    external_code: "",
    format: "T20",
    status: "scheduled",
    team_a_id: "",
    team_b_id: "",
    overs_limit: "20",
    venue: "",
    start_at: "",
  });
  const [createFieldErrors, setCreateFieldErrors] = useState({});
  const [createError, setCreateError] = useState(null);
  const [createSuccess, setCreateSuccess] = useState(null);
  const [isCreating, setIsCreating] = useState(false);
  const createInFlightRef = useRef(false);

  // Inline create team state
  const [showTeamCreator, setShowTeamCreator] = useState(false);
  const [newTeamName, setNewTeamName] = useState("");
  const [newTeamShort, setNewTeamShort] = useState("");
  const [teamCreateError, setTeamCreateError] = useState(null);
  const [teamCreateSuccess, setTeamCreateSuccess] = useState(null);
  const [isCreatingTeam, setIsCreatingTeam] = useState(false);

  // Admin match detail + squad editor (requires internal integer match_id)
  const [matchIdInput, setMatchIdInput] = useState(routeMatchId || "");
  const [matchIdError, setMatchIdError] = useState(null);
  const [activeMatchId, setActiveMatchId] = useState(null);
  const [adminMatch, setAdminMatch] = useState(null);
  const [adminMatchLoading, setAdminMatchLoading] = useState(false);
  const [adminMatchError, setAdminMatchError] = useState(null);
  const [squad, setSquad] = useState([]);
  const [squadLoading, setSquadLoading] = useState(false);
  const [squadError, setSquadError] = useState(null);

  // Row-level simulator confirmation
  const [simTargetCode, setSimTargetCode] = useState(null);
  const [simBusy, setSimBusy] = useState(false);
  const [simFeedback, setSimFeedback] = useState(null);
  const [simError, setSimError] = useState(null);
  const simInFlightRef = useRef(false);

  const loadMatches = useCallback(async () => {
    setLoadingList(true);
    setListError(null);
    try {
      const [data, adminData, teamsData] = await Promise.all([
        listMatches({ limit: 100, offset: 0 }),
        listAdminMatches({ limit: 100, offset: 0 }).catch(() => null),
        listAdminTeams({ limit: 100, offset: 0 }).catch(() => null),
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
      if (Array.isArray(teamsData?.teams)) {
        setDbTeams(teamsData.teams);
      }
    } catch (err) {
      setListError(err?.message || "Unable to load matches.");
    } finally {
      setLoadingList(false);
    }
  }, []);

  const loadAdminMatchAndSquad = useCallback(async (numericId) => {
    setActiveMatchId(numericId);
    setAdminMatchLoading(true);
    setSquadLoading(true);
    setAdminMatchError(null);
    setSquadError(null);

    const [matchRes, squadRes] = await Promise.allSettled([
      getAdminMatch(numericId),
      listMatchSquad(numericId),
    ]);

    if (matchRes.status === "fulfilled") {
      setAdminMatch(matchRes.value);
    } else {
      setAdminMatch(null);
      setAdminMatchError(
        matchRes.reason?.message || `Unable to load admin match #${numericId}.`
      );
    }
    setAdminMatchLoading(false);

    if (squadRes.status === "fulfilled") {
      setSquad(Array.isArray(squadRes.value?.squad) ? squadRes.value.squad : []);
    } else {
      setSquad([]);
      setSquadError(
        squadRes.reason?.message || `Unable to load squad for match #${numericId}.`
      );
    }
    setSquadLoading(false);
  }, []);

  const refreshSquadOnly = useCallback(async () => {
    if (!activeMatchId) return;
    setSquadLoading(true);
    setSquadError(null);
    try {
      const data = await listMatchSquad(activeMatchId);
      setSquad(Array.isArray(data?.squad) ? data.squad : []);
    } catch (err) {
      setSquadError(err?.message || "Unable to refresh squad.");
    } finally {
      setSquadLoading(false);
    }
  }, [activeMatchId]);

  useEffect(() => {
    loadMatches();
  }, [loadMatches]);

  useEffect(() => {
    if (searchParams.get("create") === "1") {
      setShowCreateForm(true);
    }
  }, [searchParams]);

  useEffect(() => {
    if (!routeMatchId) {
      setActiveMatchId(null);
      setAdminMatch(null);
      setSquad([]);
      return;
    }
    setMatchIdInput(routeMatchId);
    const parsed = parsePositiveIntId(routeMatchId);
    if (!parsed) {
      setMatchIdError(
        "Internal match ID must be a positive integer (never an external code)."
      );
      setActiveMatchId(null);
      setAdminMatch(null);
      return;
    }
    setMatchIdError(null);
    loadAdminMatchAndSquad(parsed);
  }, [routeMatchId, loadAdminMatchAndSquad]);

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
  const knownTeams = useMemo(() => {
    const merged = new Map();
    for (const t of extractKnownTeamsFromMatches(matches)) {
      merged.set(t.id, t);
    }
    for (const t of dbTeams) {
      if (t && Number.isInteger(t.id) && t.name) {
        merged.set(t.id, t);
      }
    }
    return Array.from(merged.values()).sort((a, b) => a.id - b.id);
  }, [matches, dbTeams]);

  const handleCreateTeam = async (event) => {
    event.preventDefault();
    if (isCreatingTeam) return;
    const trimmedName = newTeamName.trim();
    const trimmedShort = newTeamShort.trim().toUpperCase();
    if (!trimmedName || !trimmedShort) {
      setTeamCreateError("Team name and short code (e.g. IND) are both required.");
      return;
    }
    setTeamCreateError(null);
    setTeamCreateSuccess(null);
    setIsCreatingTeam(true);
    try {
      const createdTeam = await createTeam({
        name: trimmedName,
        short_name: trimmedShort,
      });
      setDbTeams((prev) =>
        [...prev.filter((t) => t.id !== createdTeam.id), createdTeam].sort(
          (a, b) => a.id - b.id
        )
      );
      setCreateDraft((prev) => {
        if (!prev.team_a_id) {
          return { ...prev, team_a_id: String(createdTeam.id) };
        }
        if (!prev.team_b_id && String(createdTeam.id) !== String(prev.team_a_id)) {
          return { ...prev, team_b_id: String(createdTeam.id) };
        }
        return prev;
      });
      setTeamCreateSuccess(
        `Team "${createdTeam.name}" (${createdTeam.short_name}, ID #${createdTeam.id}) created.`
      );
      setNewTeamName("");
      setNewTeamShort("");
    } catch (err) {
      setTeamCreateError(err?.message || "Unable to create team.");
    } finally {
      setIsCreatingTeam(false);
    }
  };

  const hasActiveFilters =
    searchQuery.trim().length > 0 || statusFilter !== "all" || formatFilter !== "all";

  const clearFilters = () => {
    setSearchQuery("");
    setStatusFilter("all");
    setFormatFilter("all");
  };

  const handleCreateSubmit = async (event) => {
    event.preventDefault();
    if (createInFlightRef.current) return;

    const { isValid, errors, payload } = validateCreateMatchInput(createDraft);
    if (!isValid) {
      setCreateFieldErrors(errors);
      setCreateError(null);
      return;
    }

    setCreateFieldErrors({});
    setCreateError(null);
    setCreateSuccess(null);
    setIsCreating(true);
    createInFlightRef.current = true;

    try {
      const created = await createMatch(payload);
      setCreateSuccess(created);
      setCreateDraft({
        external_code: "",
        format: "T20",
        status: "scheduled",
        team_a_id: "",
        team_b_id: "",
        overs_limit: "20",
        venue: "",
        start_at: "",
      });
      await loadMatches();
    } catch (err) {
      if (err?.fieldErrors && Object.keys(err.fieldErrors).length > 0) {
        setCreateFieldErrors(err.fieldErrors);
      }
      setCreateError(err?.message || "Unable to create match.");
    } finally {
      createInFlightRef.current = false;
      setIsCreating(false);
    }
  };

  const handleMatchLookupSubmit = (event) => {
    event.preventDefault();
    const parsed = parsePositiveIntId(matchIdInput);
    if (!parsed) {
      setMatchIdError(
        "Enter a positive integer internal match ID (e.g. 1), not an external code."
      );
      return;
    }
    setMatchIdError(null);
    navigate(`/admin/matches/${parsed}`);
  };

  const handleConfirmSimulate = async () => {
    if (!simTargetCode || simInFlightRef.current) return;
    setSimError(null);
    setSimFeedback(null);
    setSimBusy(true);
    simInFlightRef.current = true;

    try {
      const res = await simulateDelivery(simTargetCode);
      setSimFeedback(
        `Simulated 1 delivery for "${simTargetCode}" (sequence #${res?.sequence}, over ${res?.over}).`
      );
      setSimTargetCode(null);
    } catch (err) {
      setSimError(err?.message || `Simulation failed for "${simTargetCode}".`);
      setSimTargetCode(null);
    } finally {
      simInFlightRef.current = false;
      setSimBusy(false);
    }
  };

  const matchColumns = [
    {
      key: "id",
      header: "Code",
      render: (m) => <code className="small text-body">{m.id}</code>,
    },
    {
      key: "fixture",
      header: "Fixture",
      render: (m) => (
        <div>
          <div className="fw-semibold text-body">
            {m.team_a?.name} ({m.team_a?.short_name}) vs {m.team_b?.name} (
            {m.team_b?.short_name})
          </div>
          {m.venue && <div className="text-muted small">{m.venue}</div>}
        </div>
      ),
    },
    {
      key: "format",
      header: "Format",
      render: (m) => (
        <span className="small kb-tabular">
          {m.format} &middot; {m.overs_limit} ov
        </span>
      ),
    },
    {
      key: "status",
      header: "Status",
      render: (m) => <StatusBadge status={m.status} />,
    },
    {
      key: "start_at",
      header: "Scheduled",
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
            <SecondaryButton
              type="button"
              className="btn-sm d-inline-flex align-items-center gap-1"
              onClick={() => setSimTargetCode(m.id)}
              aria-label={`Simulate 1 delivery for ${m.id}`}
            >
              <Play size={13} aria-hidden="true" />
              <span>Simulate</span>
            </SecondaryButton>
          </div>
        );
      },
    },
  ];

  return (
    <>
      <SeoHead
        title="Admin Match Management"
        description="Create, edit, simulate, and manage match squads on Krikbuzz Live."
        canonicalPath="/admin/matches"
        noindex
      />

      <PageHeader
        title="Match & Squad Management"
        subtitle="Create fixtures, update match details, manage squads, and trigger single-delivery simulation."
        actions={
          <>
            <PrimaryButton
              type="button"
              className="btn-sm d-inline-flex align-items-center gap-1"
              onClick={() => setShowCreateForm((prev) => !prev)}
            >
              <PlusCircle size={15} aria-hidden="true" />
              <span>{showCreateForm ? "Hide Create Match" : "Create Match"}</span>
            </PrimaryButton>
            <Link to="/admin" className="btn btn-kb-secondary btn-sm">
              Back to Dashboard
            </Link>
          </>
        }
      />

      {simFeedback && (
        <div className="alert alert-success small mb-4" role="status">
          {simFeedback}
        </div>
      )}
      {simError && (
        <div className="mb-4">
          <ErrorMessage title="Simulation error" message={simError} />
        </div>
      )}

      {/* Create Match Section */}
      {showCreateForm && (
        <section
          aria-labelledby="create-match-heading"
          className="kb-card p-3 p-md-4 mb-4"
        >
          <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-1">
            <h2 id="create-match-heading" className="kb-section-title mb-0">
              Create New Match
            </h2>
            <SecondaryButton
              type="button"
              className="btn-sm"
              onClick={() => setShowTeamCreator((prev) => !prev)}
            >
              {showTeamCreator ? "Hide New Team" : "+ Create New Team"}
            </SecondaryButton>
          </div>
          <p className="text-muted small mb-3">
            Select two distinct teams (or create new teams first) and provide a unique external match code.
          </p>

          {showTeamCreator && (
            <form
              onSubmit={handleCreateTeam}
              className="border rounded p-3 bg-light mb-3"
              aria-label="Create new cricket team"
            >
              <div className="small fw-semibold mb-2">Register New Team</div>
              {teamCreateError && (
                <div className="mb-2">
                  <ErrorMessage title="Could not create team" message={teamCreateError} />
                </div>
              )}
              {teamCreateSuccess && (
                <div className="alert alert-success small py-2 mb-2" role="status">
                  {teamCreateSuccess}
                </div>
              )}
              <div className="row g-2 align-items-end">
                <div className="col-12 col-md-5">
                  <label htmlFor="new-team-name" className="form-label small fw-medium mb-1">
                    Team name
                  </label>
                  <input
                    id="new-team-name"
                    type="text"
                    maxLength={100}
                    className="form-control form-control-sm"
                    value={newTeamName}
                    onChange={(e) => setNewTeamName(e.target.value)}
                    placeholder="e.g. Mumbai Mavericks"
                    disabled={isCreatingTeam}
                  />
                </div>
                <div className="col-12 col-md-4">
                  <label htmlFor="new-team-short" className="form-label small fw-medium mb-1">
                    Short code
                  </label>
                  <input
                    id="new-team-short"
                    type="text"
                    maxLength={10}
                    className="form-control form-control-sm"
                    value={newTeamShort}
                    onChange={(e) => setNewTeamShort(e.target.value)}
                    placeholder="e.g. MMV"
                    disabled={isCreatingTeam}
                  />
                </div>
                <div className="col-12 col-md-3 d-grid">
                  <PrimaryButton type="submit" className="btn-sm" disabled={isCreatingTeam}>
                    {isCreatingTeam ? "Saving..." : "Add Team"}
                  </PrimaryButton>
                </div>
              </div>
            </form>
          )}

          {createSuccess && (
            <div className="alert alert-success small mb-3 d-flex flex-wrap align-items-center justify-content-between gap-2" role="status">
              <span>
                Match <strong>{createSuccess.id}</strong> ({createSuccess.team_a?.short_name} vs{" "}
                {createSuccess.team_b?.short_name}) created.
              </span>
              <span className="d-inline-flex flex-wrap gap-2">
                {adminMatchIdByCode[createSuccess.id] && (
                  <Link
                    to={`/admin/matches/${adminMatchIdByCode[createSuccess.id]}`}
                    className="fw-semibold"
                  >
                    Manage Squads &amp; Innings (#{adminMatchIdByCode[createSuccess.id]})
                  </Link>
                )}
                <Link
                  to={`/matches/${encodeURIComponent(createSuccess.id)}`}
                  className="fw-semibold"
                >
                  Open Match Centre
                </Link>
              </span>
            </div>
          )}

          {createError && (
            <div className="mb-3">
              <ErrorMessage title="Could not create match" message={createError} />
            </div>
          )}

          <form onSubmit={handleCreateSubmit} noValidate>
            <div className="row g-3">
              <div className="col-12 col-md-4">
                <label htmlFor="create-external-code" className="form-label small fw-medium">
                  External match code <span className="text-danger">*</span>
                </label>
                <input
                  id="create-external-code"
                  type="text"
                  maxLength={30}
                  className={`form-control ${
                    createFieldErrors.external_code ? "is-invalid" : ""
                  }`.trim()}
                  value={createDraft.external_code}
                  onChange={(e) => {
                    setCreateDraft((p) => ({ ...p, external_code: e.target.value }));
                    if (createFieldErrors.external_code) {
                      setCreateFieldErrors((p) => ({ ...p, external_code: undefined }));
                    }
                  }}
                  placeholder="e.g. ipl-2026-m1"
                  disabled={isCreating}
                  required
                />
                {createFieldErrors.external_code && (
                  <div className="invalid-feedback">
                    {createFieldErrors.external_code}
                  </div>
                )}
              </div>

              <div className="col-6 col-md-3">
                <label htmlFor="create-format" className="form-label small fw-medium">
                  Format <span className="text-danger">*</span>
                </label>
                <select
                  id="create-format"
                  className={`form-select ${
                    createFieldErrors.format ? "is-invalid" : ""
                  }`.trim()}
                  value={createDraft.format}
                  onChange={(e) =>
                    setCreateDraft((p) => ({ ...p, format: e.target.value }))
                  }
                  disabled={isCreating}
                >
                  {MATCH_FORMAT_VALUES.map((fmt) => (
                    <option key={fmt} value={fmt}>
                      {fmt}
                    </option>
                  ))}
                </select>
              </div>

              <div className="col-6 col-md-3">
                <label htmlFor="create-status" className="form-label small fw-medium">
                  Status
                </label>
                <select
                  id="create-status"
                  className="form-select"
                  value={createDraft.status}
                  onChange={(e) =>
                    setCreateDraft((p) => ({ ...p, status: e.target.value }))
                  }
                  disabled={isCreating}
                >
                  {MATCH_STATUS_VALUES.map((st) => (
                    <option key={st} value={st}>
                      {st}
                    </option>
                  ))}
                </select>
              </div>

              <div className="col-12 col-md-2">
                <label htmlFor="create-overs" className="form-label small fw-medium">
                  Overs <span className="text-danger">*</span>
                </label>
                <input
                  id="create-overs"
                  type="number"
                  min="1"
                  className={`form-control ${
                    createFieldErrors.overs_limit ? "is-invalid" : ""
                  }`.trim()}
                  value={createDraft.overs_limit}
                  onChange={(e) =>
                    setCreateDraft((p) => ({ ...p, overs_limit: e.target.value }))
                  }
                  disabled={isCreating}
                  required
                />
                {createFieldErrors.overs_limit && (
                  <div className="invalid-feedback">
                    {createFieldErrors.overs_limit}
                  </div>
                )}
              </div>

              <div className="col-12 col-md-6">
                <label htmlFor="create-team-a" className="form-label small fw-medium">
                  Team A ID <span className="text-danger">*</span>
                </label>
                <div className="input-group has-validation">
                  <input
                    id="create-team-a"
                    type="number"
                    min="1"
                    className={`form-control ${
                      createFieldErrors.team_a_id ? "is-invalid" : ""
                    }`.trim()}
                    value={createDraft.team_a_id}
                    onChange={(e) => {
                      setCreateDraft((p) => ({ ...p, team_a_id: e.target.value }));
                      if (createFieldErrors.team_a_id) {
                        setCreateFieldErrors((p) => ({ ...p, team_a_id: undefined }));
                      }
                    }}
                    placeholder="Integer team ID (e.g. 1)"
                    disabled={isCreating}
                    required
                  />
                  {knownTeams.length > 0 && (
                    <select
                      aria-label="Quick select known Team A"
                      className="form-select"
                      value=""
                      onChange={(e) => {
                        if (e.target.value) {
                          setCreateDraft((p) => ({ ...p, team_a_id: e.target.value }));
                          setCreateFieldErrors((p) => ({ ...p, team_a_id: undefined }));
                        }
                      }}
                      disabled={isCreating}
                    >
                      <option value="">Known teams...</option>
                      {knownTeams.map((t) => (
                        <option key={t.id} value={t.id}>
                          #{t.id} {t.name} ({t.short_name})
                        </option>
                      ))}
                    </select>
                  )}
                  {createFieldErrors.team_a_id && (
                    <div className="invalid-feedback">{createFieldErrors.team_a_id}</div>
                  )}
                </div>
              </div>

              <div className="col-12 col-md-6">
                <label htmlFor="create-team-b" className="form-label small fw-medium">
                  Team B ID <span className="text-danger">*</span>
                </label>
                <div className="input-group has-validation">
                  <input
                    id="create-team-b"
                    type="number"
                    min="1"
                    className={`form-control ${
                      createFieldErrors.team_b_id ? "is-invalid" : ""
                    }`.trim()}
                    value={createDraft.team_b_id}
                    onChange={(e) => {
                      setCreateDraft((p) => ({ ...p, team_b_id: e.target.value }));
                      if (createFieldErrors.team_b_id) {
                        setCreateFieldErrors((p) => ({ ...p, team_b_id: undefined }));
                      }
                    }}
                    placeholder="Integer team ID (e.g. 2)"
                    disabled={isCreating}
                    required
                  />
                  {knownTeams.length > 0 && (
                    <select
                      aria-label="Quick select known Team B"
                      className="form-select"
                      value=""
                      onChange={(e) => {
                        if (e.target.value) {
                          setCreateDraft((p) => ({ ...p, team_b_id: e.target.value }));
                          setCreateFieldErrors((p) => ({ ...p, team_b_id: undefined }));
                        }
                      }}
                      disabled={isCreating}
                    >
                      <option value="">Known teams...</option>
                      {knownTeams.map((t) => (
                        <option key={t.id} value={t.id}>
                          #{t.id} {t.name} ({t.short_name})
                        </option>
                      ))}
                    </select>
                  )}
                  {createFieldErrors.team_b_id && (
                    <div className="invalid-feedback">{createFieldErrors.team_b_id}</div>
                  )}
                </div>
              </div>

              <div className="col-12 col-md-6">
                <label htmlFor="create-venue" className="form-label small fw-medium">
                  Venue (optional)
                </label>
                <input
                  id="create-venue"
                  type="text"
                  maxLength={120}
                  className="form-control"
                  value={createDraft.venue}
                  onChange={(e) =>
                    setCreateDraft((p) => ({ ...p, venue: e.target.value }))
                  }
                  placeholder="Stadium, City"
                  disabled={isCreating}
                />
              </div>

              <div className="col-12 col-md-6">
                <label htmlFor="create-start-at" className="form-label small fw-medium">
                  Scheduled start time (optional)
                </label>
                <input
                  id="create-start-at"
                  type="datetime-local"
                  className="form-control"
                  value={createDraft.start_at}
                  onChange={(e) =>
                    setCreateDraft((p) => ({ ...p, start_at: e.target.value }))
                  }
                  disabled={isCreating}
                />
              </div>
            </div>

            <div className="mt-3 d-flex justify-content-end">
              <PrimaryButton type="submit" disabled={isCreating}>
                {isCreating ? (
                  <LoadingSpinner label="Creating match..." />
                ) : (
                  "Create Match"
                )}
              </PrimaryButton>
            </div>
          </form>
        </section>
      )}

      {/* Admin Editor & Squad Lookup by Internal Integer Match ID */}
      <section aria-labelledby="admin-lookup-heading" className="kb-card p-3 p-md-4 mb-4">
        <div className="d-flex align-items-center gap-2 mb-2">
          <Wrench size={18} className="text-primary flex-shrink-0" aria-hidden="true" />
          <h2 id="admin-lookup-heading" className="kb-section-title mb-0">
            Edit Match &amp; Manage Squads (by Internal Match ID)
          </h2>
        </div>
        <p className="text-muted small mb-3">
          Admin match and squad endpoints (<code>/api/admin/matches/&#123;match_id&#125;</code>) require the numeric database <code>match_id</code> rather than public <code>external_code</code>.
        </p>

        <form onSubmit={handleMatchLookupSubmit} noValidate className="row g-2 align-items-end">
          <div className="col-12 col-sm-6 col-md-4">
            <label htmlFor="admin-match-id-input" className="form-label small fw-medium mb-1">
              Internal Match ID (integer)
            </label>
            <input
              id="admin-match-id-input"
              type="text"
              inputMode="numeric"
              className={`form-control ${matchIdError ? "is-invalid" : ""}`.trim()}
              value={matchIdInput}
              onChange={(e) => {
                setMatchIdInput(e.target.value);
                if (matchIdError) setMatchIdError(null);
              }}
              placeholder="e.g. 1"
            />
            {matchIdError && <div className="invalid-feedback">{matchIdError}</div>}
          </div>
          <div className="col-12 col-sm-auto">
            <PrimaryButton type="submit" className="w-100">
              Load Match &amp; Squad
            </PrimaryButton>
          </div>
          {activeMatchId && (
            <div className="col-12 col-sm-auto">
              <SecondaryButton
                type="button"
                className="w-100"
                onClick={() => navigate("/admin/matches")}
              >
                Close Editor
              </SecondaryButton>
            </div>
          )}
        </form>
      </section>

      {activeMatchId && adminMatchLoading && (
        <div className="py-3 mb-4">
          <LoadingSpinner label={`Loading admin match #${activeMatchId}...`} />
        </div>
      )}

      {activeMatchId && !adminMatchLoading && adminMatchError && (
        <div className="mb-4">
          <ErrorMessage
            title="Could not load admin match"
            message={adminMatchError}
            onRetry={() => loadAdminMatchAndSquad(activeMatchId)}
          />
        </div>
      )}

      {activeMatchId && !adminMatchLoading && adminMatch && (
        <>
          <AdminMatchEditorPanel
            matchId={activeMatchId}
            match={adminMatch}
            onUpdated={(updated) => {
              setAdminMatch(updated);
              loadMatches();
            }}
          />

          <AdminSquadPanel
            matchId={activeMatchId}
            match={adminMatch}
            squad={squad}
            loading={squadLoading}
            error={squadError}
            onRetry={refreshSquadOnly}
            onSquadChanged={refreshSquadOnly}
          />
        </>
      )}

      {/* Match Directory & Filters */}
      <section aria-labelledby="admin-directory-heading" className="kb-card p-3 p-md-4 mt-4">
        <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 pb-3 mb-3 border-bottom">
          <div>
            <h2 id="admin-directory-heading" className="kb-section-title mb-0">
              Matches Directory
            </h2>
            <p className="text-muted small mb-0 kb-tabular">
              Showing {filteredMatches.length} of {matches.length} loaded matches
              {typeof metaTotal === "number" && metaTotal > matches.length
                ? ` (${metaTotal} total)`
                : ""}
            </p>
          </div>
        </div>

        <div className="row g-3 align-items-end mb-3">
          <div className="col-12 col-md-6">
            <label htmlFor="admin-match-search" className="form-label small fw-medium mb-1">
              Search matches
            </label>
            <div className="input-group">
              <span className="input-group-text bg-white text-muted" aria-hidden="true">
                <Search size={16} />
              </span>
              <input
                id="admin-match-search"
                type="search"
                className="form-control"
                placeholder="Search by team, short code, venue, or external code..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
              />
            </div>
          </div>

          <div className="col-12 col-sm-6 col-md-3">
            <label htmlFor="admin-format-filter" className="form-label small fw-medium mb-1">
              Format
            </label>
            <select
              id="admin-format-filter"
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

          <div className="col-12 col-sm-6 col-md-3">
            {hasActiveFilters && (
              <SecondaryButton
                type="button"
                className="w-100 d-inline-flex align-items-center justify-content-center gap-1"
                onClick={clearFilters}
              >
                <RotateCcw size={14} aria-hidden="true" />
                <span>Clear filters</span>
              </SecondaryButton>
            )}
          </div>
        </div>

        <div
          className="d-flex flex-wrap gap-2 pb-3 mb-3 border-bottom"
          role="group"
          aria-label="Filter admin matches by status"
        >
          {MATCH_STATUS_FILTERS.map((opt) => {
            const isActive = statusFilter === opt.value;
            return (
              <button
                key={opt.value}
                type="button"
                className={`btn btn-sm kb-filter-pill kb-tabular ${isActive ? "active" : ""}`.trim()}
                aria-pressed={isActive}
                onClick={() => setStatusFilter(opt.value)}
              >
                {opt.label} ({statusCounts[opt.value] ?? 0})
              </button>
            );
          })}
        </div>

        {loadingList && (
          <div className="py-4">
            <LoadingSpinner label="Loading matches..." size="md" />
          </div>
        )}

        {!loadingList && listError && (
          <ErrorMessage
            title="Could not load matches"
            message={listError}
            onRetry={loadMatches}
          />
        )}

        {!loadingList && !listError && matches.length === 0 && (
          <EmptyState
            title="No matches found"
            description="Create a match above to populate the directory."
          />
        )}

        {!loadingList && !listError && matches.length > 0 && filteredMatches.length === 0 && (
          <EmptyState
            title="No matches match your filters"
            description="Try clearing your search or selecting another status or format."
            action={
              <SecondaryButton type="button" className="btn-sm" onClick={clearFilters}>
                Clear filters
              </SecondaryButton>
            }
          />
        )}

        {!loadingList && !listError && filteredMatches.length > 0 && (
          <ResponsiveTable
            caption="Admin matches directory"
            columns={matchColumns}
            rows={filteredMatches}
            rowKey={(m) => m.id}
          />
        )}
      </section>

      <ConfirmDialog
        open={Boolean(simTargetCode)}
        title="Simulate One Delivery"
        message={`This triggers POST /api/matches/${simTargetCode}/simulate to generate and broadcast one live delivery for match "${simTargetCode}". Continue?`}
        confirmLabel="Simulate 1 Delivery"
        busy={simBusy}
        onConfirm={handleConfirmSimulate}
        onCancel={() => setSimTargetCode(null)}
      />
    </>
  );
}
