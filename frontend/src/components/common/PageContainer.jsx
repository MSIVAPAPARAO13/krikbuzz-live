export default function PageContainer({ children, className = "" }) {
  return <div className={`container kb-container ${className}`.trim()}>{children}</div>;
}
