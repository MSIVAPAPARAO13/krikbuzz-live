export default function ResponsiveTable({
  columns,
  rows,
  rowKey,
  rowClassName,
  caption,
  emptyMessage = "No records available.",
}) {
  if (!rows || rows.length === 0) {
    return <p className="text-muted small mb-0">{emptyMessage}</p>;
  }

  return (
    <div className="table-responsive">
      <table className="table table-hover align-middle kb-table mb-0">
        {caption && <caption className="visually-hidden">{caption}</caption>}
        <thead>
          <tr>
            {columns.map((col) => (
              <th
                key={col.key}
                scope="col"
                className={col.align === "end" ? "text-end" : ""}
              >
                {col.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, idx) => (
            <tr
              key={rowKey ? rowKey(row, idx) : idx}
              className={rowClassName ? rowClassName(row) : undefined}
            >
              {columns.map((col) => (
                <td
                  key={col.key}
                  className={`${col.align === "end" ? "text-end" : ""} ${
                    col.numeric ? "kb-tabular" : ""
                  }`.trim()}
                >
                  {col.render ? col.render(row) : row[col.key]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
