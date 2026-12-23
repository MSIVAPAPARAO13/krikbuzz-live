import { useEffect } from "react";

import { PrimaryButton, SecondaryButton } from "../common/Buttons.jsx";

export default function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = "Confirm",
  cancelLabel = "Cancel",
  busy = false,
  onConfirm,
  onCancel,
}) {
  useEffect(() => {
    if (!open || busy) {
      return undefined;
    }
    const handleKeyDown = (event) => {
      if (event.key === "Escape") {
        onCancel?.();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [open, busy, onCancel]);

  if (!open) {
    return null;
  }

  return (
    <div
      className="modal d-block"
      tabIndex="-1"
      role="dialog"
      aria-modal="true"
      aria-labelledby="kb-confirm-title"
      style={{ backgroundColor: "rgba(24, 32, 28, 0.5)" }}
    >
      <div className="modal-dialog modal-dialog-centered">
        <div className="modal-content">
          <div className="modal-header">
            <h2 id="kb-confirm-title" className="modal-title fs-5">
              {title}
            </h2>
            <button
              type="button"
              className="btn-close"
              aria-label="Close"
              disabled={busy}
              onClick={onCancel}
            />
          </div>
          <div className="modal-body">
            <p className="mb-0">{message}</p>
          </div>
          <div className="modal-footer">
            <SecondaryButton onClick={onCancel} disabled={busy}>
              {cancelLabel}
            </SecondaryButton>
            <PrimaryButton onClick={onConfirm} disabled={busy}>
              {busy ? "Working..." : confirmLabel}
            </PrimaryButton>
          </div>
        </div>
      </div>
    </div>
  );
}
