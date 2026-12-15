import { useEffect, useState } from "react";
import { fetchReports, type ReportMetadata } from "../../api/reports";

export function ReportHistory({ refreshKey = 0 }: { refreshKey?: number }) {
  const [reports, setReports] = useState<ReportMetadata[]>([]);
  const [error, setError] = useState("");
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    let active = true;
    void fetchReports()
      .then((response) => { if (active) setReports(response.items); })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить историю отчётов"); });
    return () => { active = false; };
  }, [refreshKey]);

  return (
    <section className="report-history" aria-labelledby="report-history-title">
      <h3 id="report-history-title">Готовые отчёты — можно открыть сразу</h3>
      <p className="field-hint">Сформированы заранее и сохранены для этого стенда; не нужно ждать генерации во время встречи.</p>
      {error && <p className="notice notice-error" role="alert">{error}</p>}
      {reports.length ? (
        <>
          <ul>{(showAll ? reports : reports.slice(0, 6)).map((report) => (
            <li key={report.report_id}>
              <span>
                {report.snapshot_versions[0]?.snapshot_date} · v{report.snapshot_versions[0]?.version ?? "—"} · {report.format.toUpperCase()}
                {report.generated_at ? ` · ${new Date(report.generated_at).toLocaleString("ru-RU")}` : ""}
              </span>
              <a href={report.download_url} download>Открыть отчёт</a>
            </li>
          ))}</ul>
          {reports.length > 6 && (
            <button type="button" className="button button-quiet" onClick={() => setShowAll((value) => !value)}>
              {showAll ? "Свернуть список" : `Показать все (${reports.length})`}
            </button>
          )}
        </>
      ) : !error ? <p className="field-hint">Сохранённых отчётов пока нет.</p> : null}
    </section>
  );
}
