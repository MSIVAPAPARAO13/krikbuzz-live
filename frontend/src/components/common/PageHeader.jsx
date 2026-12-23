export default function PageHeader({ title, subtitle, badge, actions }) {
  return (
    <div className="d-flex flex-column flex-md-row align-items-md-center justify-content-between gap-3 pb-3 mb-4 border-bottom">
      <div>
        <div className="d-flex flex-wrap align-items-center gap-2">
          <h1 className="kb-page-title mb-0">{title}</h1>
          {badge}
        </div>
        {subtitle && (
          <p className="text-muted mb-0 mt-1">{subtitle}</p>
        )}
      </div>
      {actions && (
        <div className="d-flex flex-wrap align-items-center gap-2">{actions}</div>
      )}
    </div>
  );
}
