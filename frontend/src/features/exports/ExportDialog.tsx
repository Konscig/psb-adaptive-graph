import { useEffect, useMemo, useState } from "react";
import { createReport, type ReportFormat } from "../../api/reports";
import { fetchBundleHistory, type BundleResult } from "../../api/bundles";
import type { DemoRole } from "../coverage/DemoRoleSwitcher";
import { exportGraph } from "../coverage/graph/exportGraph";
import { ReportHistory } from "./ReportHistory";

const GRAPH_FIELDS = [
  ["group", "Группа"],
  ["client_name", "Название клиента"],
  ["present", "Есть ДМС"],
  ["absent", "ДМС не обнаружен"],
  ["disconnected", "ДМС отключён"],
  ["unknown", "Неизвестно"],
  ["total", "Всего клиентов"],
  ["known_count", "Известное состояние"],
  ["observed_share", "Доля среди известных"],
  ["context_products", "Банковский контекст"],
] as const;
const REPORT_FIELDS = {
  coverage: [
    ["snapshot", "Срез"],
    ["applied_filters", "Применённые фильтры"],
    ["dms_counts", "Распределение ДМС"],
    ["dms_share", "Доля ДМС"],
    ["distribution", "Распределение по группам"],
  ],
  bundle: [
    ["snapshot", "Срез"],
    ["applied_filters", "Применённые фильтры"],
    ["bundle_summary", "Совместное наличие ДМС + НС"],
    ["denominators", "Знаменатели"],
    ["unknown_counts", "Неизвестные состояния"],
    ["shares", "Доли"],
    ["low_n", "Порог low_n"],
    ["suppression", "Подавление результата"],
  ],
} as const;

function toggle(selected: string[], field: string) {
  return selected.includes(field) ? selected.filter((item) => item !== field) : [...selected, field];
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export function ExportDialog({
  snapshotId,
  filters,
  filtersHash,
  groupBy,
  level = "clients",
  role,
  currentBundleRun,
  includeContext = false,
  highlightedClientId = null,
}: {
  snapshotId: string;
  filters: Record<string, unknown>;
  filtersHash: string;
  groupBy: string;
  level?: "groups" | "clients";
  role: DemoRole;
  currentBundleRun?: BundleResult | null;
  includeContext?: boolean;
  highlightedClientId?: string | null;
}) {
  const [graphFields, setGraphFields] = useState<string[]>(["group", "client_name", "present", "absent", "disconnected", "unknown", "total", "context_products"]);
  const [graphFormat, setGraphFormat] = useState<"png" | "svg" | "pdf" | "pptx">("svg");
  const [reportFields, setReportFields] = useState<string[]>(["snapshot", "dms_counts", "dms_share", "distribution"]);
  const [reportFormat, setReportFormat] = useState<ReportFormat>("pdf");
  const [sourceKind, setSourceKind] = useState<"coverage" | "bundle">("coverage");
  const [bundleRuns, setBundleRuns] = useState<BundleResult[]>([]);
  const [selectedBundleRunId, setSelectedBundleRunId] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [historyRefresh, setHistoryRefresh] = useState(0);

  useEffect(() => {
    let active = true;
    if (!snapshotId) return () => { active = false; };
    void fetchBundleHistory(snapshotId)
      .then((response) => { if (active) setBundleRuns(response.items); })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить запуски связки"); });
    return () => { active = false; };
  }, [snapshotId]);

  const availableBundleRuns = useMemo(() => {
    const runs = currentBundleRun ? [currentBundleRun, ...bundleRuns] : bundleRuns;
    return [...new Map(runs.filter((item) => item.snapshot_id === snapshotId).map((item) => [item.run_id, item])).values()];
  }, [currentBundleRun, bundleRuns, snapshotId]);
  const selectedBundleRun = availableBundleRuns.find((item) => item.run_id === selectedBundleRunId) ?? availableBundleRuns[0] ?? null;
  const reportOptions = REPORT_FIELDS[sourceKind];

  useEffect(() => {
    if (currentBundleRun && currentBundleRun.snapshot_id === snapshotId) setSelectedBundleRunId(currentBundleRun.run_id);
  }, [currentBundleRun, snapshotId]);

  async function exportCurrentGraph() {
    setLoading(true);
    setError("");
    setSuccess("");
    try {
      const blob = await exportGraph({ snapshotId, filters, filtersHash, groupBy, level, includeContext, highlightedClientId, format: graphFormat, selectedFields: graphFields });
      downloadBlob(blob, `coverage-${snapshotId.slice(0, 8)}.${graphFormat}`);
      setSuccess(`Граф экспортирован в ${graphFormat.toUpperCase()}.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось экспортировать граф");
    } finally {
      setLoading(false);
    }
  }

  async function createSelectedReport() {
    setLoading(true);
    setError("");
    setSuccess("");
    try {
      const report = await createReport({
        sourceKind,
        snapshotId,
        ...(sourceKind === "bundle" && selectedBundleRun ? { runId: selectedBundleRun.run_id } : {}),
        filters,
        filtersHash: sourceKind === "bundle" && selectedBundleRun ? selectedBundleRun.filters_hash : filtersHash,
        format: reportFormat,
        selectedFields: reportFields,
        demoRole: role,
      });
      setHistoryRefresh((value) => value + 1);
      setSuccess(`Отчёт ${report.format.toUpperCase()} сохранён. Его можно открыть в истории ниже.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сформировать отчёт");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="workspace-card export-dialog" aria-labelledby="exports-title">
      <div className="section-heading"><div><p className="eyebrow">Срез {snapshotId || "не выбран"}</p><h2 id="exports-title">Экспорт и отчёты</h2></div><span className="data-badge">СИНТЕТИЧЕСКИЕ ДАННЫЕ</span></div>
      <p className="field-hint">Хеш текущих фильтров: {filtersHash || "ожидается загрузка графа"}</p>
      <div className="export-columns">
        <section aria-labelledby="graph-export-title">
          <h3 id="graph-export-title">Экспорт графа</h3>
          <fieldset className="export-fieldset">
            <legend>Формат</legend>
            <div className="export-options">{(["svg", "png", "pdf", "pptx"] as const).map((format) => (
              <label key={format}><input type="radio" name="graph-format" value={format} checked={graphFormat === format} onChange={() => setGraphFormat(format)} /><span>{format.toUpperCase()}</span></label>
            ))}</div>
          </fieldset>
          <fieldset className="export-fieldset">
            <legend>Поля графа</legend>
            <div className="export-options">{GRAPH_FIELDS.map(([field, label]) => (
              <label key={field}><input type="checkbox" checked={graphFields.includes(field)} onChange={() => setGraphFields((current) => toggle(current, field))} /><span>{label}</span></label>
            ))}</div>
          </fieldset>
          <button className="button button-primary" type="button" disabled={loading || graphFields.length === 0 || !filtersHash} onClick={() => void exportCurrentGraph()}>{loading ? "Готовлю…" : "Экспортировать граф"}</button>
        </section>
        <section aria-labelledby="report-create-title">
          <h3 id="report-create-title">Аналитический отчёт</h3>
          <label className="field" htmlFor="report-source"><span>Источник отчёта</span><select id="report-source" value={sourceKind} onChange={(event) => {
            const value = event.currentTarget.value as "coverage" | "bundle";
            setSourceKind(value);
            setReportFields(value === "coverage" ? ["snapshot", "dms_counts", "dms_share", "distribution"] : ["snapshot", "bundle_summary", "denominators", "unknown_counts", "low_n"]);
          }}>
            <option value="coverage">Текущий охват ДМС</option>
            <option value="bundle" disabled={availableBundleRuns.length === 0}>Сохранённый запуск ДМС + НС</option>
          </select></label>
          {sourceKind === "bundle" && <label className="field" htmlFor="bundle-report-run"><span>Запуск ДМС + НС</span><select id="bundle-report-run" value={selectedBundleRun?.run_id ?? ""} onChange={(event) => setSelectedBundleRunId(event.currentTarget.value)}>{availableBundleRuns.map((item) => <option key={item.run_id} value={item.run_id}>{item.snapshot_versions[0]?.snapshot_date} · low_n {item.low_n}</option>)}</select></label>}
          <fieldset className="export-fieldset"><legend>Формат отчёта</legend><div className="export-options">{(["pdf", "pptx"] as const).map((format) => <label key={format}><input type="radio" name="report-format" value={format} checked={reportFormat === format} onChange={() => setReportFormat(format)} /><span>{format.toUpperCase()}</span></label>)}</div></fieldset>
          <fieldset className="export-fieldset"><legend>Поля отчёта</legend><div className="export-options">{reportOptions.map(([field, label]) => <label key={field}><input type="checkbox" checked={reportFields.includes(field)} onChange={() => setReportFields((current) => toggle(current, field))} /><span>{label}</span></label>)}</div></fieldset>
          <button className="button button-primary" type="button" disabled={loading || reportFields.length === 0 || (sourceKind === "bundle" && !selectedBundleRun)} onClick={() => void createSelectedReport()}>{loading ? "Готовлю…" : "Сформировать отчёт"}</button>
        </section>
      </div>
      {error && <p role="alert" className="notice notice-error">{error}</p>}
      {success && <p role="status" className="field-hint">{success}</p>}
      <ReportHistory refreshKey={historyRefresh} />
    </section>
  );
}
