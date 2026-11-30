import { useEffect, useState } from "react";
import { fetchReports, type ReportMetadata } from "../../api/reports";

export function ReportHistory({ refreshKey = 0 }: { refreshKey?: number }) {
  const [reports, setReports] = useState<ReportMetadata[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    void fetchReports()
      .then((response) => { if (active) setReports(response.items); })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить историю отчётов"); });
    return () => { active = false; };
  }, [refreshKey]);

  return (
    <section className="report-history" aria-labelledby="report-history-title">
      <h3 id="report-history-title">Сохранённые отчёты</h3>
      {error && <p className="notice notice-error" role="alert">{error}</p>}
      {reports.length ? (
        <ul>{reports.map((report) => (
          <li key={report.report_id}>
            <span>{report.snapshot_versions[0]?.snapshot_date} · {report.format.toUpperCase()} · {report.report_id.slice(0, 8)}</span>
            <a href={report.download_url} download>Открыть отчёт</a>
          </li>
        ))}</ul>
      ) : !error ? <p className="field-hint">Сохранённых отчётов пока нет.</p> : null}
    </section>
  );
}
