import { Inbox } from "lucide-react";

export default function EmptyState({
  title = "Nothing here yet",
  description,
  action,
}) {
  return (
    <div className="kb-card p-4 text-center">
      <div className="d-inline-flex align-items-center justify-content-center rounded-circle bg-light p-3 mb-3">
        <Inbox size={24} className="text-muted" aria-hidden="true" />
      </div>
      <h2 className="kb-section-title mb-1">{title}</h2>
      {description && <p className="text-muted small mb-3">{description}</p>}
      {action}
    </div>
  );
}
