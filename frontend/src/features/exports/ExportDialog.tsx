import { useState } from "react";
import { createReport, type ReportFormat } from "../../api/reports";
import type { DemoRole } from "../coverage/DemoRoleSwitcher";
import { exportGraph } from "../coverage/graph/exportGraph";
import { ReportHistory } from "./ReportHistory";

const GRAPH_FIELDS = ["group", "client_name", "present", "absent", "disconnected", "unknown", "not_observed", "total", "known_count", "observed_share", "context_products"];
const REPORT_OPTIONS = [
  { code: "snapshot", label: "Дата и версия среза", description: "Идентификатор и версия исходных данных." },
  { code: "applied_filters", label: "Фильтры и продукты", description: "Выбранные продукты и фильтры компаний." },
  { code: "dms_counts", label: "Состояния ДМС", description: "Количество компаний по каждому состоянию." },
  { code: "dms_share", label: "Доля ДМС", description: "Доля подключения только среди известных статусов." },
  { code: "product_summary", label: "Сводка по продуктам", description: "Состояния, неизвестные записи и доля подключения." },
  { code: "distribution", label: "Сравнение групп", description: "Продукты и статусы по региональным центрам." },
  { code: "product_states", label: "Матрица статусов", description: "Подробная таблица: компания × выбранный продукт." },
  { code: "product_intersections", label: "Пересечения продуктов", description: "Совместное наличие и явные разрывы; требует 2+ продуктов." },
  { code: "product_recommendations", label: "Темы для обсуждения", description: "Основание, сопоставимые компании и вопрос для проверки." },
  { code: "recommendation_matrix", label: "Экспертная матрица значимости", description: "Веса выбранных продуктовых семейств; показываются параметры с сигналом в выборке." },
  { code: "company_profile", label: "Поля компаний", description: "Выбери столбцы профиля, которые попадут в выгрузку." },
  { code: "company_briefs", label: "Досье компаний", description: "Профиль, статусы, заметки, факты и сохранённый анализ ИИ." },
  { code: "manager_notes", label: "Заметки КМ из среза", description: "Подтверждённые заметки, связанные с компаниями этого среза." },
  { code: "card_feedback", label: "Обратная связь по карточкам", description: "Решения и комментарии по ранее сформированным карточкам." },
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
const OVERVIEW_FIELDS = ["snapshot", "applied_filters", "product_summary", "distribution", "product_recommendations", "recommendation_matrix"];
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
  const [selectedFields, setSelectedFields] = useState<string[]>([...OVERVIEW_FIELDS]);
  const [selectedCompanyFields, setSelectedCompanyFields] = useState<string[]>([...DEFAULT_COMPANY_FIELDS]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [historyRefresh, setHistoryRefresh] = useState(0);

  const currentFilters = filterSummary?.length ? filterSummary : ["Все компании выбранного среза"];
  const selectedProductCount = Array.isArray(filters.product_codes)
    ? filters.product_codes.filter((item): item is string => typeof item === "string").length
    : 1;
  const canCompareProducts = selectedProductCount >= 2;

  function applyPreset(preset: "overview" | "tables" | "briefs") {
    const tableFields = ["product_states", ...(canCompareProducts ? ["product_intersections"] : [])];
    const briefFields = ["company_profile", "company_briefs", "manager_notes", "card_feedback"];
    setSelectedFields([
      ...OVERVIEW_FIELDS,
      ...(preset === "tables" || preset === "briefs" ? tableFields : []),
      ...(preset === "briefs" ? briefFields : []),
    ]);
  }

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
      <p className="export-lead">Собери отчёт под задачу встречи: короткий обзор, таблицы или досье. Во всех форматах сохраняются выбранные фильтры; неизвестный статус не подменяется отсутствием продукта.</p>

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
              <span>{format === "pptx" ? "Презентация с выводами и графиками" : format === "pdf" ? "Многостраничный отчёт для чтения" : "Книга с фильтруемыми таблицами"}</span>
            </button>
          ))}
        </div>

        <fieldset className="export-field-picker">
          <legend>Содержание отчёта</legend>
          <div className="export-presets" role="group" aria-label="Готовые наборы разделов">
            <button type="button" onClick={() => applyPreset("overview")}>Краткий обзор</button>
            <button type="button" onClick={() => applyPreset("tables")}>Обзор + таблицы</button>
            <button type="button" onClick={() => applyPreset("briefs")}>Досье компаний</button>
          </div>
          <div className="export-field-grid">
            {REPORT_OPTIONS.map((item) => (
              <label
                className={`export-field-option${selectedFields.includes(item.code) ? " is-selected" : ""}${item.code === "product_intersections" && !canCompareProducts ? " is-disabled" : ""}`}
                key={item.code}
              >
                <input
                  type="checkbox"
                  checked={selectedFields.includes(item.code)}
                  disabled={item.code === "product_intersections" && !canCompareProducts}
                  onChange={() => toggleReportField(item.code)}
                />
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
          <p className="field-hint">
            {reportFormat === "xlsx"
              ? "Excel создаст отдельные листы, фильтры и форматированные таблицы."
              : reportFormat === "pdf"
                ? "PDF разложит длинные таблицы на страницы и выделит сводные показатели."
                : "PPTX соберёт титульный слайд, обзор и отдельные слайды для выбранных разделов."}
            {" "}«Нет записи» и «Статус не указан» не считаются отсутствием продукта.
          </p>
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
        <p className="field-hint">
          {graphFormat === "svg"
              ? "Векторный масштабируемый граф — удобно увеличивать и вставлять в документы."
              : graphFormat === "png"
                ? "Компактный растровый обзор со статусами; для увеличения и всех компаний лучше SVG, PDF или PPTX."
              : graphFormat === "pdf"
                ? "Печатный обзор графа с отдельными таблицами компаний по группам."
                : "Слайды с диаграммой состояний и читаемыми списками компаний."}
        </p>
      </details>

      {error && <p role="alert" className="notice notice-error">{error}</p>}
      {success && <p role="status" className="notice notice-success">{success}</p>}
    </section>
  );
}
