import { useEffect, useRef, useState } from "react";
import { CheckCircle2, Lock, Target } from "lucide-react";
import { Link, useLocation } from "react-router-dom";

import { useAuth } from "../../context/AuthContext.jsx";
import {
  computePredictionOpportunity,
  formatSettlementLabel,
  PREDICTION_BUCKETS,
} from "../../features/matches/predictionUtils.js";
import { submitPrediction } from "../../services/api/predictionsService.js";
import { PrimaryButton } from "../common/Buttons.jsx";
import ErrorMessage from "../feedback/ErrorMessage.jsx";
import LoadingSpinner from "../feedback/LoadingSpinner.jsx";

export default function PredictionsSection({
  matchCode,
  match,
  activeInnings,
  balls,
  predictionsByKey,
  lastSettlement,
  onPredictionSaved,
  onMatchStateRefresh,
}) {
  const { isAuthenticated, isFan } = useAuth();
  const location = useLocation();

  const [selectedBucket, setSelectedBucket] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const inFlightRef = useRef(false);

  const opportunity = computePredictionOpportunity({
    match,
    activeInnings,
    balls,
  });

  const inningsNo = activeInnings?.innings;
  const targetKey =
    inningsNo && opportunity.targetOver
      ? `${inningsNo}:${opportunity.targetOver}`
      : null;
  const currentKey =
    inningsNo && opportunity.currentOver
      ? `${inningsNo}:${opportunity.currentOver}`
      : null;

  const targetPrediction = targetKey ? predictionsByKey[targetKey] : null;
  const currentOverPrediction =
    currentKey && currentKey !== targetKey ? predictionsByKey[currentKey] : null;

  useEffect(() => {
    setError(null);
    setSelectedBucket("");
  }, [targetKey]);

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (
      inFlightRef.current ||
      !isFan ||
      !opportunity.isMatchEligible ||
      !opportunity.targetOver ||
      !inningsNo ||
      !selectedBucket ||
      targetPrediction
    ) {
      return;
    }

    setError(null);
    setIsSubmitting(true);
    inFlightRef.current = true;

    try {
      const saved = await submitPrediction(matchCode, {
        innings: inningsNo,
        over: opportunity.targetOver,
        bucket: selectedBucket,
      });
      onPredictionSaved?.(saved);
      setSelectedBucket("");
    } catch (err) {
      if (err?.status === 409) {
        setError(null);
        setSelectedBucket("");
        onMatchStateRefresh?.();
      } else {
        setError(err?.message || "Unable to submit prediction.");
        if (err?.status === 422) {
          onMatchStateRefresh?.();
        }
      }
    } finally {
      inFlightRef.current = false;
      setIsSubmitting(false);
    }
  };

  const recentUserPredictions = Object.values(predictionsByKey || {}).sort(
    (a, b) => b.innings - a.innings || b.over - a.over
  );
  const legalBallsInCurrentOver = Number.isFinite(activeInnings?.legal_balls)
    ? activeInnings.legal_balls % 6
    : 0;

  return (
    <section aria-labelledby="predictions-heading" className="kb-card p-3 p-md-4">
      <div className="d-flex flex-wrap align-items-center justify-content-between gap-2 pb-3 mb-3 border-bottom">
        <div className="d-flex align-items-center gap-2">
          <Target size={18} className="text-primary flex-shrink-0" aria-hidden="true" />
          <h2 id="predictions-heading" className="kb-section-title mb-0">
            Over Predictions
          </h2>
        </div>
        {opportunity.isMatchEligible && opportunity.targetOver && (
          <span className="badge text-bg-light border text-dark kb-tabular">
            Innings {inningsNo} · Over {opportunity.targetOver}
          </span>
        )}
      </div>

      {opportunity.currentOverStarted && opportunity.currentOver && (
        <div
          className="alert alert-light border small d-flex align-items-start gap-2 mb-3"
          role="status"
        >
          <Lock size={15} className="text-muted flex-shrink-0 mt-1" aria-hidden="true" />
          <div>
            <strong>Over {opportunity.currentOver} is locked</strong> (first delivery bowled
            <span className="kb-tabular"> · {legalBallsInCurrentOver}/6 legal balls</span>).
            {opportunity.targetOver && (
              <div className="text-muted mt-1 kb-tabular">
                Predictions for Over {opportunity.targetOver} close before its first delivery.
              </div>
            )}
            {currentOverPrediction && (
              <div className="text-muted mt-1">
                Your pick for Over {opportunity.currentOver}:{" "}
                <span className="fw-semibold text-body">
                  {currentOverPrediction.bucket} runs
                </span>{" "}
                (
                {currentOverPrediction.status === "scored"
                  ? formatSettlementLabel(currentOverPrediction)
                  : "Locked — awaiting settlement"}
                )
              </div>
            )}
          </div>
        </div>
      )}

      {!isAuthenticated ? (
        <div className="border rounded p-3 bg-light">
          <p className="small text-muted mb-3">
            Log in or create a fan account to predict total runs in the next over
            (10 pts exact, 3 pts adjacent).
          </p>
          <div className="d-flex flex-wrap gap-2">
            <Link
              to="/login"
              state={{ from: location }}
              className="btn btn-kb-primary btn-sm"
            >
              Log in to predict
            </Link>
            <Link
              to="/signup"
              state={{ from: location }}
              className="btn btn-kb-secondary btn-sm"
            >
              Sign up
            </Link>
          </div>
        </div>
      ) : !isFan ? (
        <div className="alert alert-info small mb-0" role="status">
          Fan account required to submit over predictions. Administrator accounts
          cannot submit fan predictions.
        </div>
      ) : !opportunity.isMatchEligible ? (
        <p className="text-muted small mb-0">{opportunity.reason}</p>
      ) : targetPrediction ? (
        <div className="alert alert-success small mb-0 d-flex align-items-start gap-2" role="status">
          <CheckCircle2 size={16} className="flex-shrink-0 mt-1" aria-hidden="true" />
          <div>
            <div className="fw-semibold">
              Prediction locked in for Innings {targetPrediction.innings}, Over{" "}
              {targetPrediction.over}: {targetPrediction.bucket} runs
            </div>
            {targetPrediction.status === "scored" ? (
              <div className="mt-1 kb-tabular">
                Result: {targetPrediction.actual_bucket} runs ·{" "}
                <strong>{formatSettlementLabel(targetPrediction)}</strong>
              </div>
            ) : (
              <div className="text-muted mt-1">
                Status: {targetPrediction.status} · Points settle automatically when the
                over completes.
              </div>
            )}
          </div>
        </div>
      ) : (
        <form onSubmit={handleSubmit} noValidate>
          <p className="small text-muted mb-2">
            Predict batting-team runs for{" "}
            <strong className="text-body kb-tabular">
              Innings {inningsNo}, Over {opportunity.targetOver}
            </strong>
            :
          </p>

          {error && (
            <div className="mb-3">
              <ErrorMessage title="Prediction unavailable" message={error} />
            </div>
          )}

          <div
            className="row g-2 mb-3"
            role="group"
            aria-label={`Select run bucket for over ${opportunity.targetOver}`}
          >
            {PREDICTION_BUCKETS.map((bucket) => {
              const isSelected = selectedBucket === bucket.value;
              return (
                <div key={bucket.value} className="col-4">
                  <button
                    type="button"
                    className={`btn w-100 kb-bucket-btn p-2 text-center ${
                      isSelected ? "active" : ""
                    }`.trim()}
                    aria-pressed={isSelected}
                    disabled={isSubmitting}
                    onClick={() => {
                      setSelectedBucket(bucket.value);
                      if (error) setError(null);
                    }}
                  >
                    <div className="fw-bold kb-tabular">{bucket.label}</div>
                    <div className="small opacity-75 d-none d-sm-block">{bucket.hint}</div>
                  </button>
                </div>
              );
            })}
          </div>

          <div className="d-grid">
            <PrimaryButton
              type="submit"
              disabled={isSubmitting || !selectedBucket}
            >
              {isSubmitting ? (
                <LoadingSpinner label="Submitting prediction..." />
              ) : (
                `Submit prediction for Over ${opportunity.targetOver}`
              )}
            </PrimaryButton>
          </div>
        </form>
      )}

      {lastSettlement && (
        <div className="mt-3 pt-3 border-top small text-muted kb-tabular" role="status">
          Last settled: Innings {lastSettlement.innings}, Over {lastSettlement.over} —{" "}
          <strong className="text-body">{lastSettlement.actual_runs} runs</strong> (
          {lastSettlement.actual_bucket})
        </div>
      )}

      {recentUserPredictions.length > 0 && (
        <div className="mt-3 pt-3 border-top">
          <h3 className="small fw-semibold text-muted text-uppercase mb-2">
            Your Predictions
          </h3>
          <ul className="list-unstyled mb-0 d-flex flex-column gap-2">
            {recentUserPredictions.map((pred) => (
              <li
                key={`${pred.innings}:${pred.over}`}
                className="border rounded px-3 py-2 small d-flex flex-wrap align-items-center justify-content-between gap-2 bg-light"
              >
                <span className="kb-tabular">
                  <strong>
                    Inn {pred.innings} · Ov {pred.over}
                  </strong>{" "}
                  — Pick: {pred.bucket}
                </span>
                {pred.status === "scored" ? (
                  <span className="badge text-bg-success kb-tabular">
                    {formatSettlementLabel(pred)}
                    {pred.actual_bucket ? ` (Actual: ${pred.actual_bucket})` : ""}
                  </span>
                ) : (
                  <span className="badge text-bg-secondary text-capitalize">
                    {pred.status}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
