import { useCallback, useEffect, useRef, useState } from "react";
import { Pencil, UserPlus, Users } from "lucide-react";

import {
  PLAYER_ROLE_VALUES,
  parsePositiveIntId,
  validateSquadCreateInput,
} from "../../features/admin/adminUtils.js";
import {
  addSquadMember,
  createPlayer,
  listAdminPlayers,
  updateSquadMember,
} from "../../services/api/adminService.js";
import { PrimaryButton, SecondaryButton } from "../common/Buttons.jsx";
import ResponsiveTable from "../common/ResponsiveTable.jsx";
import EmptyState from "../feedback/EmptyState.jsx";
import ErrorMessage from "../feedback/ErrorMessage.jsx";
import LoadingSpinner from "../feedback/LoadingSpinner.jsx";

export default function AdminSquadPanel({
  matchId,
  match,
  squad,
  loading,
  error,
  onRetry,
  onSquadChanged,
}) {
  const [playerIdInput, setPlayerIdInput] = useState("");
  const [teamIdInput, setTeamIdInput] = useState("");
  const [roleInMatch, setRoleInMatch] = useState("");
  const [isCaptain, setIsCaptain] = useState(false);
  const [isWicketKeeper, setIsWicketKeeper] = useState(false);
  const [fieldErrors, setFieldErrors] = useState({});
  const [addError, setAddError] = useState(null);
  const [addSuccess, setAddSuccess] = useState(null);
  const [isAdding, setIsAdding] = useState(false);

  const [editingMember, setEditingMember] = useState(null);
  const [editRole, setEditRole] = useState("");
  const [editCaptain, setEditCaptain] = useState(false);
  const [editKeeper, setEditKeeper] = useState(false);
  const [editError, setEditError] = useState(null);
  const [isUpdating, setIsUpdating] = useState(false);

  const [availablePlayers, setAvailablePlayers] = useState([]);
  const [showNewPlayerForm, setShowNewPlayerForm] = useState(false);
  const [newPlayerTeamId, setNewPlayerTeamId] = useState("");
  const [newPlayerName, setNewPlayerName] = useState("");
  const [newPlayerRole, setNewPlayerRole] = useState("all_rounder");
  const [newPlayerError, setNewPlayerError] = useState(null);
  const [newPlayerSuccess, setNewPlayerSuccess] = useState(null);
  const [isCreatingPlayer, setIsCreatingPlayer] = useState(false);

  const addInFlightRef = useRef(false);
  const editInFlightRef = useRef(false);

  const teams = [match?.team_a, match?.team_b].filter(Boolean);

  const loadAvailablePlayers = useCallback(async () => {
    const teamIds = [match?.team_a?.id, match?.team_b?.id].filter(Boolean);
    if (teamIds.length === 0) {
      setAvailablePlayers([]);
      return;
    }
    const results = await Promise.all(
      teamIds.map((tid) =>
        listAdminPlayers({ team_id: tid, limit: 100 }).catch(() => null)
      )
    );
    const combined = [];
    for (const res of results) {
      if (Array.isArray(res?.players)) {
        combined.push(...res.players);
      }
    }
    setAvailablePlayers(combined);
  }, [match?.team_a?.id, match?.team_b?.id]);

  useEffect(() => {
    setPlayerIdInput("");
    setTeamIdInput("");
    setRoleInMatch("");
    setIsCaptain(false);
    setIsWicketKeeper(false);
    setFieldErrors({});
    setAddError(null);
    setAddSuccess(null);
    setEditingMember(null);
    setEditError(null);
    setNewPlayerError(null);
    setNewPlayerSuccess(null);
    if (match?.team_a?.id) {
      setNewPlayerTeamId(String(match.team_a.id));
    }
    loadAvailablePlayers();
  }, [matchId, match?.team_a?.id, loadAvailablePlayers]);

  const rows = Array.isArray(squad) ? squad : [];

  const handleCreatePlayer = async (event) => {
    event.preventDefault();
    if (isCreatingPlayer) return;
    const tid = parsePositiveIntId(newPlayerTeamId);
    const trimmed = newPlayerName.trim();
    if (!tid || !trimmed) {
      setNewPlayerError("Select a team and enter a player name.");
      return;
    }
    setNewPlayerError(null);
    setNewPlayerSuccess(null);
    setIsCreatingPlayer(true);
    try {
      const created = await createPlayer({
        team_id: tid,
        name: trimmed,
        role: newPlayerRole || null,
      });
      setAvailablePlayers((prev) => [...prev, created]);
      setPlayerIdInput(String(created.id));
      setTeamIdInput(String(created.team_id));
      if (created.role) setRoleInMatch(created.role);
      setNewPlayerSuccess(`Player "${created.name}" (#${created.id}) created.`);
      setNewPlayerName("");
    } catch (err) {
      setNewPlayerError(err?.message || "Unable to create player.");
    } finally {
      setIsCreatingPlayer(false);
    }
  };

  const handleAddMember = async (event) => {
    event.preventDefault();
    if (addInFlightRef.current) return;

    const { isValid, errors, payload } = validateSquadCreateInput({
      player_id: playerIdInput,
      team_id: teamIdInput,
      role_in_match: roleInMatch,
      is_captain: isCaptain,
      is_wicket_keeper: isWicketKeeper,
    });

    if (!isValid) {
      setFieldErrors(errors);
      setAddError(null);
      return;
    }

    setFieldErrors({});
    setAddError(null);
    setAddSuccess(null);
    setIsAdding(true);
    addInFlightRef.current = true;

    try {
      const created = await addSquadMember(matchId, payload);
      setAddSuccess(
        `Added ${created.player?.name || `Player #${payload.player_id}`} to ${
          created.team?.name || "squad"
        }.`
      );
      setPlayerIdInput("");
      setRoleInMatch("");
      setIsCaptain(false);
      setIsWicketKeeper(false);
      onSquadChanged?.();
    } catch (err) {
      setAddError(err?.message || "Unable to add player to squad.");
    } finally {
      addInFlightRef.current = false;
      setIsAdding(false);
    }
  };

  const startEditing = (member) => {
    setEditingMember(member);
    setEditRole(member.role_in_match || "");
    setEditCaptain(Boolean(member.is_captain));
    setEditKeeper(Boolean(member.is_wicket_keeper));
    setEditError(null);
  };

  const handleUpdateMember = async (event) => {
    event.preventDefault();
    if (!editingMember || editInFlightRef.current) return;

    setEditError(null);
    setIsUpdating(true);
    editInFlightRef.current = true;

    try {
      await updateSquadMember(matchId, editingMember.player.id, {
        role_in_match: editRole || null,
        is_captain: editCaptain,
        is_wicket_keeper: editKeeper,
      });
      setEditingMember(null);
      onSquadChanged?.();
    } catch (err) {
      setEditError(err?.message || "Unable to update squad assignment.");
    } finally {
      editInFlightRef.current = false;
      setIsUpdating(false);
    }
  };

  const columns = [
    {
      key: "player",
      header: "Player",
      render: (m) => (
        <div>
          <span className="fw-semibold text-body">{m.player?.name}</span>{" "}
          <span className="text-muted small kb-tabular">(#{m.player?.id})</span>
        </div>
      ),
    },
    {
      key: "team",
      header: "Team",
      render: (m) => (
        <span className="small">
          {m.team?.name} ({m.team?.short_name})
        </span>
      ),
    },
    {
      key: "role",
      header: "Match Role",
      render: (m) => (
        <span className="small text-capitalize">
          {(m.role_in_match || m.player?.role || "—").replaceAll("_", " ")}
        </span>
      ),
    },
    {
      key: "flags",
      header: "Leadership",
      render: (m) => (
        <div className="d-flex flex-wrap gap-1">
          {m.is_captain && <span className="badge text-bg-success">Captain</span>}
          {m.is_wicket_keeper && <span className="badge text-bg-info">WK</span>}
          {!m.is_captain && !m.is_wicket_keeper && (
            <span className="text-muted small">—</span>
          )}
        </div>
      ),
    },
    {
      key: "actions",
      header: "Edit",
      align: "end",
      render: (m) => (
        <SecondaryButton
          type="button"
          className="btn-sm d-inline-flex align-items-center gap-1"
          onClick={() => startEditing(m)}
          aria-label={`Edit squad assignment for ${m.player?.name}`}
        >
          <Pencil size={13} aria-hidden="true" />
          <span>Edit</span>
        </SecondaryButton>
      ),
    },
  ];

  return (
    <section aria-labelledby="admin-squad-heading" className="kb-card p-3 p-md-4">
      <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 pb-3 mb-3 border-bottom">
        <div className="d-flex align-items-center gap-2">
          <Users size={18} className="text-primary flex-shrink-0" aria-hidden="true" />
          <div>
            <h2 id="admin-squad-heading" className="kb-section-title mb-0">
              Squad Management (Match #{matchId})
            </h2>
            <p className="text-muted small mb-0">
              Assign and update match players, roles, captaincy, and wicket-keepers.
            </p>
          </div>
        </div>
        <span className="badge text-bg-light border text-dark kb-tabular">
          {rows.length} {rows.length === 1 ? "player" : "players"}
        </span>
      </div>

      {loading && (
        <div className="py-3">
          <LoadingSpinner label="Loading match squads..." />
        </div>
      )}

      {!loading && error && (
        <ErrorMessage
          title="Could not load match squad"
          message={error}
          onRetry={onRetry}
        />
      )}

      {!loading && !error && rows.length === 0 && (
        <div className="mb-4">
          <EmptyState
            title="No players assigned yet"
            description="Assign players using their player ID below."
          />
        </div>
      )}

      {!loading && !error && rows.length > 0 && (
        <div className="mb-4">
          <ResponsiveTable
            caption={`Match ${matchId} assigned squad`}
            columns={columns}
            rows={rows}
            rowKey={(m) => m.player?.id}
          />
        </div>
      )}

      {editingMember && (
        <form
          onSubmit={handleUpdateMember}
          className="border rounded p-3 bg-light mb-4"
          aria-label={`Update squad assignment for ${editingMember.player?.name}`}
        >
          <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
            <h3 className="kb-section-title mb-0">
              Update {editingMember.player?.name} (#{editingMember.player?.id})
            </h3>
            <SecondaryButton
              type="button"
              className="btn-sm"
              onClick={() => setEditingMember(null)}
              disabled={isUpdating}
            >
              Cancel
            </SecondaryButton>
          </div>

          {editError && (
            <div className="mb-3">
              <ErrorMessage title="Update failed" message={editError} />
            </div>
          )}

          <div className="row g-3 align-items-center">
            <div className="col-12 col-md-4">
              <label htmlFor="edit-squad-role" className="form-label small fw-medium">
                Role in match
              </label>
              <select
                id="edit-squad-role"
                className="form-select"
                value={editRole}
                onChange={(e) => setEditRole(e.target.value)}
                disabled={isUpdating}
              >
                {PLAYER_ROLE_VALUES.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div className="col-6 col-md-3 pt-md-4">
              <div className="form-check">
                <input
                  id="edit-squad-captain"
                  type="checkbox"
                  className="form-check-input"
                  checked={editCaptain}
                  onChange={(e) => setEditCaptain(e.target.checked)}
                  disabled={isUpdating}
                />
                <label htmlFor="edit-squad-captain" className="form-check-label small">
                  Captain
                </label>
              </div>
            </div>

            <div className="col-6 col-md-3 pt-md-4">
              <div className="form-check">
                <input
                  id="edit-squad-keeper"
                  type="checkbox"
                  className="form-check-input"
                  checked={editKeeper}
                  onChange={(e) => setEditKeeper(e.target.checked)}
                  disabled={isUpdating}
                />
                <label htmlFor="edit-squad-keeper" className="form-check-label small">
                  Wicket-keeper
                </label>
              </div>
            </div>

            <div className="col-12 col-md-2 pt-md-4 d-grid">
              <PrimaryButton type="submit" disabled={isUpdating} className="btn-sm">
                {isUpdating ? "Saving..." : "Save"}
              </PrimaryButton>
            </div>
          </div>
        </form>
      )}

      {/* Add Player Form */}
      <form onSubmit={handleAddMember} noValidate className="pt-3 border-top">
        <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-3">
          <h3 className="kb-section-title mb-0">Assign Player to Squad</h3>
          <SecondaryButton
            type="button"
            className="btn-sm"
            onClick={() => setShowNewPlayerForm((prev) => !prev)}
          >
            {showNewPlayerForm ? "Hide New Player" : "+ Register New Player"}
          </SecondaryButton>
        </div>

        {showNewPlayerForm && (
          <div className="border rounded p-3 bg-light mb-3">
            <div className="small fw-semibold mb-2">Register Player for Participating Team</div>
            {newPlayerError && (
              <div className="mb-2">
                <ErrorMessage title="Player creation failed" message={newPlayerError} />
              </div>
            )}
            {newPlayerSuccess && (
              <div className="alert alert-success small py-2 mb-2" role="status">
                {newPlayerSuccess}
              </div>
            )}
            <div className="row g-2 align-items-end">
              <div className="col-12 col-md-3">
                <label htmlFor="new-player-team" className="form-label small fw-medium mb-1">
                  Team
                </label>
                <select
                  id="new-player-team"
                  className="form-select form-select-sm"
                  value={newPlayerTeamId}
                  onChange={(e) => setNewPlayerTeamId(e.target.value)}
                  disabled={isCreatingPlayer}
                >
                  {teams.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.name} ({t.short_name})
                    </option>
                  ))}
                </select>
              </div>
              <div className="col-12 col-md-4">
                <label htmlFor="new-player-name" className="form-label small fw-medium mb-1">
                  Player name
                </label>
                <input
                  id="new-player-name"
                  type="text"
                  maxLength={100}
                  className="form-control form-control-sm"
                  value={newPlayerName}
                  onChange={(e) => setNewPlayerName(e.target.value)}
                  placeholder="e.g. Rohit Sharma"
                  disabled={isCreatingPlayer}
                />
              </div>
              <div className="col-12 col-md-3">
                <label htmlFor="new-player-role" className="form-label small fw-medium mb-1">
                  Role
                </label>
                <select
                  id="new-player-role"
                  className="form-select form-select-sm"
                  value={newPlayerRole}
                  onChange={(e) => setNewPlayerRole(e.target.value)}
                  disabled={isCreatingPlayer}
                >
                  {PLAYER_ROLE_VALUES.filter((o) => o.value).map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="col-12 col-md-2 d-grid">
                <SecondaryButton
                  type="button"
                  className="btn-sm"
                  disabled={isCreatingPlayer}
                  onClick={handleCreatePlayer}
                >
                  {isCreatingPlayer ? "Saving..." : "Add Player"}
                </SecondaryButton>
              </div>
            </div>
          </div>
        )}

        {addSuccess && (
          <div className="alert alert-success small mb-3" role="status">
            {addSuccess}
          </div>
        )}
        {addError && (
          <div className="mb-3">
            <ErrorMessage title="Could not assign player" message={addError} />
          </div>
        )}

        <div className="row g-3 align-items-end">
          <div className="col-12 col-sm-6 col-md-3">
            <label htmlFor="add-squad-player-id" className="form-label small fw-medium">
              Player ID <span className="text-danger">*</span>
            </label>
            <div className="input-group has-validation">
              <input
                id="add-squad-player-id"
                type="number"
                min="1"
                className={`form-control ${fieldErrors.player_id ? "is-invalid" : ""}`.trim()}
                value={playerIdInput}
                onChange={(e) => {
                  setPlayerIdInput(e.target.value);
                  if (fieldErrors.player_id) {
                    setFieldErrors((prev) => ({ ...prev, player_id: undefined }));
                  }
                }}
                placeholder="e.g. 1"
                disabled={isAdding}
                required
              />
              {availablePlayers.length > 0 && (
                <select
                  aria-label="Quick select registered player"
                  className="form-select"
                  value=""
                  onChange={(e) => {
                    const pid = Number.parseInt(e.target.value, 10);
                    const picked = availablePlayers.find((p) => p.id === pid);
                    if (picked) {
                      setPlayerIdInput(String(picked.id));
                      setTeamIdInput(String(picked.team_id));
                      if (picked.role) setRoleInMatch(picked.role);
                      setFieldErrors((prev) => ({ ...prev, player_id: undefined }));
                    }
                  }}
                  disabled={isAdding}
                >
                  <option value="">Players...</option>
                  {availablePlayers.map((p) => {
                    const tShort = teams.find((t) => t.id === p.team_id)?.short_name || `T${p.team_id}`;
                    return (
                      <option key={p.id} value={p.id}>
                        #{p.id} {p.name} ({tShort})
                      </option>
                    );
                  })}
                </select>
              )}
              {fieldErrors.player_id && (
                <div className="invalid-feedback">{fieldErrors.player_id}</div>
              )}
            </div>
          </div>

          <div className="col-12 col-sm-6 col-md-3">
            <label htmlFor="add-squad-team-id" className="form-label small fw-medium">
              Team (optional)
            </label>
            <select
              id="add-squad-team-id"
              className={`form-select ${fieldErrors.team_id ? "is-invalid" : ""}`.trim()}
              value={teamIdInput}
              onChange={(e) => setTeamIdInput(e.target.value)}
              disabled={isAdding}
            >
              <option value="">Use player&apos;s team</option>
              {teams.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} ({t.short_name})
                </option>
              ))}
            </select>
          </div>

          <div className="col-12 col-sm-6 col-md-3">
            <label htmlFor="add-squad-role" className="form-label small fw-medium">
              Role in match
            </label>
            <select
              id="add-squad-role"
              className="form-select"
              value={roleInMatch}
              onChange={(e) => setRoleInMatch(e.target.value)}
              disabled={isAdding}
            >
              {PLAYER_ROLE_VALUES.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div className="col-12 col-sm-6 col-md-3 d-flex flex-column gap-1">
            <div className="form-check">
              <input
                id="add-squad-captain"
                type="checkbox"
                className="form-check-input"
                checked={isCaptain}
                onChange={(e) => setIsCaptain(e.target.checked)}
                disabled={isAdding}
              />
              <label htmlFor="add-squad-captain" className="form-check-label small">
                Captain
              </label>
            </div>
            <div className="form-check">
              <input
                id="add-squad-keeper"
                type="checkbox"
                className="form-check-input"
                checked={isWicketKeeper}
                onChange={(e) => setIsWicketKeeper(e.target.checked)}
                disabled={isAdding}
              />
              <label htmlFor="add-squad-keeper" className="form-check-label small">
                Wicket-keeper
              </label>
            </div>
          </div>
        </div>

        <div className="mt-3">
          <PrimaryButton
            type="submit"
            disabled={isAdding}
            className="d-inline-flex align-items-center gap-1"
          >
            {isAdding ? (
              <LoadingSpinner label="Assigning player..." />
            ) : (
              <>
                <UserPlus size={15} aria-hidden="true" />
                <span>Add to Squad</span>
              </>
            )}
          </PrimaryButton>
        </div>
      </form>
    </section>
  );
}
