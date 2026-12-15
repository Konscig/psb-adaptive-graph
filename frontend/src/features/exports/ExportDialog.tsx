import { useState } from "react";
import { createReport, type ReportFormat } from "../../api/reports";
import type { DemoRole } from "../coverage/DemoRoleSwitcher";
import { exportGraph } from "../coverage/graph/exportGraph";
import { ReportHistory } from "./ReportHistory";

const GRAPH_FIELDS = ["group", "client_name", "present", "absent", "disconnected", "unknown", "total", "known_count", "observed_share", "context_products"];
const REPORT_OPTIONS = [
  { code: "snapshot", label: "Дата и версия среза", description: "Идентификатор и версия исходных данных." },
  { code: "applied_filters", label: "Фильтры и продукты", description: "Выбранные продукты и фильтры компаний." },
  { code: "product_summary", label: "Сводка по продуктам", description: "Состояния, известные статусы и доля среди известных." },
  { code: "product_states", label: "Матрица статусов", description: "Строка компании × столбец продукта." },
  { code: "product_recommendations", label: "Продукты для обсуждения", description: "По каждой компании: что предложить, почему и какой вопрос уточнить." },
  { code: "company_briefs", label: "Подробно по каждой компании", description: "Отдельный блок: профиль, продукты, предложения, заметки и сохранённый анализ ИИ." },
  { code: "company_profile", label: "Поля витрины компаний", description: "Выбери столбцы профиля, которые попадут в выгрузку." },
  { code: "manager_notes", label: "Заметки менеджера", description: "Сохранённые заметки для того же среза и набора фильтров." },
] as const;
const COMPANY_FIELD_OPTIONS = [
  { code: "source_client_id", label: "ID компании" },
  { code: "client_name", label: "Название компании" },
  { code: "inn", label: "ИНН" },
  { code: "region", label: "Региональный центр" },
  { code: "segment", label: "Сегмент" },
  { code: "city", label: "Город" },
  { code: "activity_type", label: "Вид деятельности" },
  { code: "employee_count", label: "Численность" },
  { code: "is_active", label: "Активность клиента" },
] as const;
const DEFAULT_REPORT_FIELDS = REPORT_OPTIONS.filter((item) => item.code !== "company_briefs").map((item) => item.code);
const DEFAULT_COMPANY_FIELDS = COMPANY_FIELD_OPTIONS.map((item) => item.code);

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function ExportDialog({
  snapshotId,
  snapshotDate,
  filters,
  filterSummary,
  filtersHash,
  groupBy,
  level = "clients",
  role,
  includeContext = false,
  highlightedClientId = null,
}: {
  snapshotId: string;
  snapshotDate?: string;
  filters: Record<string, unknown>;
  filterSummary?: string[];
  filtersHash: string;
  groupBy: string;
  level?: "groups" | "clients";
  role: DemoRole;
  includeContext?: boolean;
  highlightedClientId?: string | null;
}) {
  const [reportFormat, setReportFormat] = useState<ReportFormat>("xlsx");
  const [graphFormat, setGraphFormat] = useState<"png" | "svg" | "pdf" | "pptx">("png");
  const [selectedFields, setSelectedFields] = useState<string[]>([...DEFAULT_REPORT_FIELDS]);
  const [selectedCompanyFields, setSelectedCompanyFields] = useState<string[]>([...DEFAULT_COMPANY_FIELDS]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [historyRefresh, setHistoryRefresh] = useState(0);

  const currentFilters = filterSummary?.length ? filterSummary : ["Все компании выбранного среза"];

  function toggleReportField(field: string) {
    setSelectedFields((current) => current.includes(field) ? current.filter((item) => item !== field) : [...current, field]);
  }

  function toggleCompanyField(field: string) {
    setSelectedCompanyFields((current) => current.includes(field) ? current.filter((item) => item !== field) : [...current, field]);
  }

  async function exportCurrentGraph() {
    setLoading(true);
    setError("");
    setSuccess("");
    try {
      const blob = await exportGraph({ snapshotId, filters, filtersHash, groupBy, level, includeContext, highlightedClientId, format: graphFormat, selectedFields: GRAPH_FIELDS });
      downloadBlob(blob, `coverage-${snapshotDate ?? snapshotId.slice(0, 8)}.${graphFormat}`);
      setSuccess(`Граф сохранён в формате ${graphFormat.toUpperCase()}.`);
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
        sourceKind: "coverage",
        snapshotId,
        filters,
        filtersHash,
        format: reportFormat,
        selectedFields,
        companyFields: selectedFields.includes("company_profile") ? selectedCompanyFields : [],
        demoRole: role,
      });
      const response = await fetch(report.download_url);
      if (!response.ok) throw new Error("Отчёт создан, но файл не удалось скачать");
      downloadBlob(await response.blob(), `Отчёт-${snapshotDate ?? "срез"}.${reportFormat}`);
      setHistoryRefresh((value) => value + 1);
      setSuccess(`Отчёт по активным фильтрам сформирован и скачан (${reportFormat.toUpperCase()}).`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сформировать отчёт");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="workspace-card export-dialog" aria-labelledby="exports-title">
      <div className="section-heading">
        <div><p className="eyebrow">Срез {snapshotDate ?? snapshotId.slice(0, 8)}</p><h2 id="exports-title">Экспорт текущей выборки</h2></div>
        <span className="data-badge">СИНТЕТИЧЕСКИЕ ДАННЫЕ</span>
      </div>
      <p className="export-lead">Excel содержит сводку по каждому выбранному продукту и полную матрицу «компания × продукт». Фильтры и набор продуктов совпадают с текущим экраном.</p>

      <div className="export-filter-summary" aria-label="Активные фильтры отчёта">
        <div><span>Активные фильтры</span><strong>{currentFilters.length === 1 && currentFilters[0].startsWith("Все компании") ? "Без дополнительных фильтров" : currentFilters.join(" · ")}</strong></div>
        <small>Ключ выборки: {filtersHash.slice(0, 12)}</small>
      </div>

      <ReportHistory refreshKey={historyRefresh} />

      <div className="export-main-controls">
        <div className="export-format-picker" role="group" aria-label="Формат отчёта">
          {(["pptx", "pdf", "xlsx"] as const).map((format) => (
            <button type="button" key={format} aria-pressed={reportFormat === format} onClick={() => setReportFormat(format)}>
              <strong>{format === "xlsx" ? "Excel" : format.toUpperCase()}</strong>
              <span>{format === "pptx" ? "Слайд для презентации" : format === "pdf" ? "Готовый лист отчёта" : "Сводка и полная таблица"}</span>
            </button>
          ))}
        </div>

        <fieldset className="export-field-picker">
          <legend>Выбери, что включить в отчёт</legend>
          <div className="export-field-grid">
            {REPORT_OPTIONS.map((item) => (
              <label className={`export-field-option${selectedFields.includes(item.code) ? " is-selected" : ""}`} key={item.code}>
                <input type="checkbox" checked={selectedFields.includes(item.code)} onChange={() => toggleReportField(item.code)} />
                <span><strong>{item.label}</strong><small>{item.description}</small></span>
              </label>
            ))}
          </div>
          {selectedFields.includes("company_profile") && (
            <fieldset className="export-company-fields">
              <legend>Поля профиля компании</legend>
              <div>{COMPANY_FIELD_OPTIONS.map((item) => (
                <label key={item.code}><input type="checkbox" checked={selectedCompanyFields.includes(item.code)} onChange={() => toggleCompanyField(item.code)} /><span>{item.label}</span></label>
              ))}</div>
            </fieldset>
          )}
          <p className="field-hint">Excel добавит отдельные листы и полные таблицы. PDF и PPTX включат отмеченные разделы. «Нет записи» и «Статус не указан» не считаются отсутствием продукта.</p>
        </fieldset>
        <div className="export-includes"><span>Выбрано разделов</span><strong>{selectedFields.length}{selectedFields.includes("company_profile") ? ` · полей компании ${selectedCompanyFields.length}` : ""}</strong></div>
        <button className="button button-primary export-report-button" type="button" disabled={loading || !filtersHash || selectedFields.length === 0 || (selectedFields.includes("company_profile") && selectedCompanyFields.length === 0)} onClick={() => void createSelectedReport()}>
          {loading ? "Формирую…" : `Скачать отчёт ${reportFormat === "xlsx" ? "Excel" : reportFormat.toUpperCase()}`}
        </button>
      </div>

      <details className="graph-export-details">
        <summary>Скачать только граф</summary>
        <div className="graph-export-row">
          <label className="field" htmlFor="graph-export-format"><span>Формат графа</span><select id="graph-export-format" value={graphFormat} onChange={(event) => setGraphFormat(event.currentTarget.value as typeof graphFormat)}>
            <option value="png">PNG</option><option value="svg">SVG</option><option value="pdf">PDF</option><option value="pptx">PPTX</option>
          </select></label>
          <button type="button" className="button button-secondary" disabled={loading || !filtersHash} onClick={() => void exportCurrentGraph()}>{loading ? "Готовлю…" : "Скачать граф"}</button>
        </div>
      </details>

      {error && <p role="alert" className="notice notice-error">{error}</p>}
      {success && <p role="status" className="notice notice-success">{success}</p>}
    </section>
  );
}
