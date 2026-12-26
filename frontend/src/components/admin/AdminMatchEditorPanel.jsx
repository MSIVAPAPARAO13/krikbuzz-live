import { useCallback, useEffect, useRef, useState } from "react";
import { Play, PlusCircle, Save } from "lucide-react";

import {
  buildMatchUpdatePayload,
  MATCH_FORMAT_VALUES,
  MATCH_STATUS_VALUES,
  parsePositiveIntId,
  toDateTimeLocalInput,
  TOSS_DECISION_VALUES,
} from "../../features/admin/adminUtils.js";
import {
  createInnings,
  simulateDelivery,
  updateAdminMatch,
} from "../../services/api/adminService.js";
import { listInnings } from "../../services/api/matchesService.js";
import { PrimaryButton, SecondaryButton } from "../common/Buttons.jsx";
import StatusBadge from "../common/StatusBadge.jsx";
import ConfirmDialog from "../feedback/ConfirmDialog.jsx";
import ErrorMessage from "../feedback/ErrorMessage.jsx";
import LoadingSpinner from "../feedback/LoadingSpinner.jsx";

function createDraftFromMatch(match) {
  return {
    format: match?.format || "T20",
    status: match?.status || "scheduled",
    overs_limit: match?.overs_limit ?? 20,
    venue: match?.venue || "",
    start_at: toDateTimeLocalInput(match?.start_at),
    toss_winner_id: match?.toss_winner?.id ? String(match.toss_winner.id) : "",
    toss_decision: match?.toss_decision || "",
    winner_id: match?.winner?.id ? String(match.winner.id) : "",
    result_summary: match?.result_summary || "",
  };
}

export default function AdminMatchEditorPanel({ matchId, match, onUpdated }) {
  const [draft, setDraft] = useState(() => createDraftFromMatch(match));
  const [fieldErrors, setFieldErrors] = useState({});
  const [saveError, setSaveError] = useState(null);
  const [saveSuccess, setSaveSuccess] = useState(null);
  const [isSaving, setIsSaving] = useState(false);

  const [confirmSimulate, setConfirmSimulate] = useState(false);
  const [isSimulating, setIsSimulating] = useState(false);
  const [simResult, setSimResult] = useState(null);
  const [simError, setSimError] = useState(null);

  const saveInFlightRef = useRef(false);
  const simInFlightRef = useRef(false);
  const inningsInFlightRef = useRef(false);

  const [inningsList, setInningsList] = useState([]);
  const [battingTeamId, setBattingTeamId] = useState("");
  const [targetRunsInput, setTargetRunsInput] = useState("");
  const [inningsError, setInningsError] = useState(null);
  const [inningsSuccess, setInningsSuccess] = useState(null);
  const [isCreatingInnings, setIsCreatingInnings] = useState(false);

  const loadInningsList = useCallback(async () => {
    try {
      const data = await listInnings(matchId);
      setInningsList(Array.isArray(data?.innings) ? data.innings : []);
    } catch {
      setInningsList([]);
    }
  }, [matchId]);

  useEffect(() => {
    setDraft(createDraftFromMatch(match));
    setFieldErrors({});
    setSaveError(null);
    setSaveSuccess(null);
    setSimResult(null);
    setSimError(null);
    setInningsError(null);
    setInningsSuccess(null);
    setTargetRunsInput("");
    if (match?.team_a?.id) {
      setBattingTeamId(String(match.team_a.id));
    }
    loadInningsList();
  }, [match, loadInningsList]);

  if (!match) {
    return null;
  }

  const participatingTeams = [match.team_a, match.team_b].filter(Boolean);

  const handleFieldChange = (field, value) => {
    setDraft((prev) => ({ ...prev, [field]: value }));
    if (fieldErrors[field]) {
      setFieldErrors((prev) => ({ ...prev, [field]: undefined }));
    }
    if (saveSuccess) setSaveSuccess(null);
  };

  const handleSave = async (event) => {
    event.preventDefault();
    if (saveInFlightRef.current) return;

    const { isValid, errors, diff } = buildMatchUpdatePayload(match, draft);
    if (!isValid) {
      setFieldErrors(errors);
      setSaveError(null);
      return;
    }

    if (Object.keys(diff).length === 0) {
      setSaveSuccess("No changes to save.");
      setSaveError(null);
      return;
    }

    setFieldErrors({});
    setSaveError(null);
    setSaveSuccess(null);
    setIsSaving(true);
    saveInFlightRef.current = true;

    try {
      const updated = await updateAdminMatch(matchId, diff);
      onUpdated?.(updated);
      setSaveSuccess(`Match #${matchId} (${updated.id}) updated successfully.`);
    } catch (err) {
      if (err?.fieldErrors && Object.keys(err.fieldErrors).length > 0) {
        setFieldErrors(err.fieldErrors);
      }
      setSaveError(err?.message || "Unable to update match.");
    } finally {
      saveInFlightRef.current = false;
      setIsSaving(false);
    }
  };

  const handleConfirmSimulate = async () => {
    if (simInFlightRef.current) return;
    setSimError(null);
    setSimResult(null);
    setIsSimulating(true);
    simInFlightRef.current = true;

    try {
      const res = await simulateDelivery(match.id);
      setSimResult(
        `Generated 1 delivery for ${match.id}: sequence #${res?.sequence}, over ${res?.over}.`
      );
      setConfirmSimulate(false);
    } catch (err) {
      setSimError(err?.message || "Unable to simulate delivery for this match.");
      setConfirmSimulate(false);
    } finally {
      simInFlightRef.current = false;
      setIsSimulating(false);
    }
  };

  const handleCreateInnings = async (event) => {
    event.preventDefault();
    if (inningsInFlightRef.current || participatingTeams.length < 2) return;
    const batId = parsePositiveIntId(battingTeamId);
    const bowlTeam = participatingTeams.find((t) => t.id !== batId);
    if (!batId || !bowlTeam) {
      setInningsError("Select a valid batting team.");
      return;
    }
    const targetVal = String(targetRunsInput || "").trim();
    const parsedTarget = targetVal ? parsePositiveIntId(targetVal) : null;
    if (targetVal && !parsedTarget) {
      setInningsError("Target runs must be a positive integer.");
      return;
    }

    setInningsError(null);
    setInningsSuccess(null);
    setIsCreatingInnings(true);
    inningsInFlightRef.current = true;
    try {
      const created = await createInnings(matchId, {
        batting_team_id: batId,
        bowling_team_id: bowlTeam.id,
        target_runs: parsedTarget,
      });
      setInningsSuccess(
        `Innings ${created.innings} started (${created.batting_team?.short_name} batting).`
      );
      setTargetRunsInput("");
      await loadInningsList();
    } catch (err) {
      setInningsError(err?.message || "Unable to create innings.");
    } finally {
      inningsInFlightRef.current = false;
      setIsCreatingInnings(false);
    }
  };

  return (
    <section aria-labelledby="admin-edit-match-heading" className="kb-card p-3 p-md-4 mb-4">
      <div className="d-flex flex-column flex-md-row align-items-md-center justify-content-between gap-2 pb-3 mb-3 border-bottom">
        <div>
          <div className="d-flex flex-wrap align-items-center gap-2">
            <h2 id="admin-edit-match-heading" className="kb-section-title mb-0">
              Edit Match #{matchId}
            </h2>
            <StatusBadge status={match.status} />
          </div>
          <p className="text-muted small mb-0 mt-1">
            {match.team_a?.name} ({match.team_a?.short_name}) vs {match.team_b?.name} (
            {match.team_b?.short_name}) &middot; External code:{" "}
            <strong className="text-body">{match.id}</strong> (immutable)
          </p>
        </div>

        <SecondaryButton
          type="button"
          className="btn-sm d-inline-flex align-items-center gap-1 flex-shrink-0"
          onClick={() => setConfirmSimulate(true)}
          disabled={isSimulating}
        >
          <Play size={14} aria-hidden="true" />
          <span>Simulate 1 Delivery</span>
        </SecondaryButton>
      </div>

      {simResult && (
        <div className="alert alert-success small mb-3" role="status">
          {simResult}
        </div>
      )}
      {simError && (
        <div className="mb-3">
          <ErrorMessage title="Simulation failed" message={simError} />
        </div>
      )}
      {saveSuccess && (
        <div className="alert alert-success small mb-3" role="status">
          {saveSuccess}
        </div>
      )}
      {saveError && (
        <div className="mb-3">
          <ErrorMessage title="Match update failed" message={saveError} />
        </div>
      )}

      <form onSubmit={handleSave} noValidate>
        <div className="row g-3">
          <div className="col-12 col-sm-6 col-md-4">
            <label htmlFor="edit-match-format" className="form-label fw-medium small">
              Format
            </label>
            <select
              id="edit-match-format"
              className={`form-select ${fieldErrors.format ? "is-invalid" : ""}`.trim()}
              value={draft.format}
              onChange={(e) => handleFieldChange("format", e.target.value)}
              disabled={isSaving}
            >
              {MATCH_FORMAT_VALUES.map((fmt) => (
                <option key={fmt} value={fmt}>
                  {fmt}
                </option>
              ))}
            </select>
            {fieldErrors.format && (
              <div className="invalid-feedback">{fieldErrors.format}</div>
            )}
          </div>

          <div className="col-12 col-sm-6 col-md-4">
            <label htmlFor="edit-match-status" className="form-label fw-medium small">
              Status
            </label>
            <select
              id="edit-match-status"
              className={`form-select ${fieldErrors.status ? "is-invalid" : ""}`.trim()}
              value={draft.status}
              onChange={(e) => handleFieldChange("status", e.target.value)}
              disabled={isSaving}
            >
              {MATCH_STATUS_VALUES.map((st) => (
                <option key={st} value={st}>
                  {st}
                </option>
              ))}
            </select>
            {fieldErrors.status && (
              <div className="invalid-feedback">{fieldErrors.status}</div>
            )}
          </div>

          <div className="col-12 col-sm-6 col-md-4">
            <label htmlFor="edit-match-overs" className="form-label fw-medium small">
              Overs limit
            </label>
            <input
              id="edit-match-overs"
              type="number"
              min="1"
              className={`form-control ${fieldErrors.overs_limit ? "is-invalid" : ""}`.trim()}
              value={draft.overs_limit}
              onChange={(e) => handleFieldChange("overs_limit", e.target.value)}
              disabled={isSaving}
            />
            {fieldErrors.overs_limit && (
              <div className="invalid-feedback">{fieldErrors.overs_limit}</div>
            )}
          </div>

          <div className="col-12 col-md-6">
            <label htmlFor="edit-match-venue" className="form-label fw-medium small">
              Venue
            </label>
            <input
              id="edit-match-venue"
              type="text"
              maxLength={120}
              className={`form-control ${fieldErrors.venue ? "is-invalid" : ""}`.trim()}
              value={draft.venue}
              onChange={(e) => handleFieldChange("venue", e.target.value)}
              placeholder="Stadium, City"
              disabled={isSaving}
            />
            {fieldErrors.venue && (
              <div className="invalid-feedback">{fieldErrors.venue}</div>
            )}
          </div>

          <div className="col-12 col-md-6">
            <label htmlFor="edit-match-start" className="form-label fw-medium small">
              Scheduled start time
            </label>
            <input
              id="edit-match-start"
              type="datetime-local"
              className={`form-control ${fieldErrors.start_at ? "is-invalid" : ""}`.trim()}
              value={draft.start_at}
              onChange={(e) => handleFieldChange("start_at", e.target.value)}
              disabled={isSaving}
            />
            {fieldErrors.start_at && (
              <div className="invalid-feedback">{fieldErrors.start_at}</div>
            )}
          </div>

          <div className="col-12 col-sm-6 col-md-4">
            <label htmlFor="edit-match-toss-winner" className="form-label fw-medium small">
              Toss winner
            </label>
            <select
              id="edit-match-toss-winner"
              className={`form-select ${fieldErrors.toss_winner_id ? "is-invalid" : ""}`.trim()}
              value={draft.toss_winner_id}
              onChange={(e) => handleFieldChange("toss_winner_id", e.target.value)}
              disabled={isSaving}
            >
              <option value="">Not recorded</option>
              {participatingTeams.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} ({t.short_name})
                </option>
              ))}
            </select>
            {fieldErrors.toss_winner_id && (
              <div className="invalid-feedback">{fieldErrors.toss_winner_id}</div>
            )}
          </div>

          <div className="col-12 col-sm-6 col-md-4">
            <label htmlFor="edit-match-toss-decision" className="form-label fw-medium small">
              Toss decision
            </label>
            <select
              id="edit-match-toss-decision"
              className={`form-select ${fieldErrors.toss_decision ? "is-invalid" : ""}`.trim()}
              value={draft.toss_decision}
              onChange={(e) => handleFieldChange("toss_decision", e.target.value)}
              disabled={isSaving}
            >
              <option value="">Not recorded</option>
              {TOSS_DECISION_VALUES.map((dec) => (
                <option key={dec} value={dec}>
                  {dec}
                </option>
              ))}
            </select>
            {fieldErrors.toss_decision && (
              <div className="invalid-feedback">{fieldErrors.toss_decision}</div>
            )}
          </div>

          <div className="col-12 col-sm-6 col-md-4">
            <label htmlFor="edit-match-winner" className="form-label fw-medium small">
              Match winner
            </label>
            <select
              id="edit-match-winner"
              className={`form-select ${fieldErrors.winner_id ? "is-invalid" : ""}`.trim()}
              value={draft.winner_id}
              onChange={(e) => handleFieldChange("winner_id", e.target.value)}
              disabled={isSaving}
            >
              <option value="">None</option>
              {participatingTeams.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} ({t.short_name})
                </option>
              ))}
            </select>
          </div>

          <div className="col-12">
            <label htmlFor="edit-match-result" className="form-label fw-medium small">
              Result summary
            </label>
            <input
              id="edit-match-result"
              type="text"
              maxLength={200}
              className={`form-control ${fieldErrors.result_summary ? "is-invalid" : ""}`.trim()}
              value={draft.result_summary}
              onChange={(e) => handleFieldChange("result_summary", e.target.value)}
              placeholder="e.g. Coastal Cyclones won by 12 runs"
              disabled={isSaving}
            />
            {fieldErrors.result_summary && (
              <div className="invalid-feedback">{fieldErrors.result_summary}</div>
            )}
          </div>
        </div>

        <div className="mt-3 d-flex justify-content-end">
          <PrimaryButton
            type="submit"
            disabled={isSaving}
            className="d-inline-flex align-items-center gap-1"
          >
            {isSaving ? (
              <LoadingSpinner label="Saving changes..." />
            ) : (
              <>
                <Save size={15} aria-hidden="true" />
                <span>Save Match Changes</span>
              </>
            )}
          </PrimaryButton>
        </div>
      </form>

      <div className="pt-4 mt-4 border-top">
        <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-2">
          <h3 className="kb-section-title mb-0">Innings Setup</h3>
          <span className="badge text-bg-light border text-dark kb-tabular">
            {inningsList.length} {inningsList.length === 1 ? "innings" : "innings"}
          </span>
        </div>

        {inningsList.length > 0 && (
          <div className="d-flex flex-wrap gap-2 mb-3">
            {inningsList.map((inn) => (
              <span
                key={inn.innings}
                className="badge text-bg-light border text-dark py-2 px-3 kb-tabular"
              >
                Innings {inn.innings}: {inn.batting_team?.short_name} vs{" "}
                {inn.bowling_team?.short_name} ({inn.status})
                {inn.target_runs ? ` · Target ${inn.target_runs}` : ""}
              </span>
            ))}
          </div>
        )}

        {inningsSuccess && (
          <div className="alert alert-success small mb-3" role="status">
            {inningsSuccess}
          </div>
        )}
        {inningsError && (
          <div className="mb-3">
            <ErrorMessage title="Innings setup failed" message={inningsError} />
          </div>
        )}

        <form onSubmit={handleCreateInnings} noValidate className="row g-2 align-items-end">
          <div className="col-12 col-sm-5">
            <label htmlFor="create-innings-batting-team" className="form-label small fw-medium mb-1">
              Batting team
            </label>
            <select
              id="create-innings-batting-team"
              className="form-select form-select-sm"
              value={battingTeamId}
              onChange={(e) => setBattingTeamId(e.target.value)}
              disabled={isCreatingInnings}
            >
              {participatingTeams.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name} ({t.short_name})
                </option>
              ))}
            </select>
          </div>
          <div className="col-12 col-sm-4">
            <label htmlFor="create-innings-target" className="form-label small fw-medium mb-1">
              Target runs (optional)
            </label>
            <input
              id="create-innings-target"
              type="number"
              min="1"
              className="form-control form-control-sm"
              value={targetRunsInput}
              onChange={(e) => setTargetRunsInput(e.target.value)}
              placeholder="e.g. 165"
              disabled={isCreatingInnings}
            />
          </div>
          <div className="col-12 col-sm-3 d-grid">
            <SecondaryButton
              type="submit"
              disabled={isCreatingInnings}
              className="btn-sm d-inline-flex align-items-center justify-content-center gap-1"
            >
              <PlusCircle size={14} aria-hidden="true" />
              <span>{isCreatingInnings ? "Creating..." : "Create Innings"}</span>
            </SecondaryButton>
          </div>
        </form>
      </div>

      <ConfirmDialog
        open={confirmSimulate}
        title="Simulate One Delivery"
        message={`This submits one simulated delivery to match "${match.id}" via POST /api/matches/${match.id}/simulate, updating live scores and connected viewers. Continue?`}
        confirmLabel="Simulate 1 Delivery"
        busy={isSimulating}
        onConfirm={handleConfirmSimulate}
        onCancel={() => setConfirmSimulate(false)}
      />
    </section>
  );
}
