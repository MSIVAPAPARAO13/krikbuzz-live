import { AlertTriangle } from "lucide-react";

import { SecondaryButton } from "../common/Buttons.jsx";

export default function ErrorMessage({
  title = "Something went wrong",
  message = "Unable to complete the request. Please try again.",
  onRetry,
  retryLabel = "Try again",
}) {
  return (
    <div className="alert alert-danger d-flex flex-column flex-sm-row align-items-sm-center justify-content-between gap-3 mb-0" role="alert">
      <div className="d-flex align-items-start gap-2">
        <AlertTriangle size={20} className="flex-shrink-0 mt-1" aria-hidden="true" />
        <div>
          <div className="fw-semibold">{title}</div>
          <div className="small">{message}</div>
        </div>
      </div>
      {onRetry && (
        <SecondaryButton onClick={onRetry} className="btn-sm flex-shrink-0">
          {retryLabel}
        </SecondaryButton>
      )}
    </div>
  );
}
