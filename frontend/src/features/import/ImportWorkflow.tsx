import { useMemo, useRef, useState, type FormEvent } from "react";
import {
  confirmSnapshot,
  createImportPreview,
  type FieldSource,
  type ImportPreview,
  type Snapshot,
} from "../../api/imports";

const MAPPABLE_FIELDS = [
  ["source_client_id", "ID синтетического клиента", true],
  ["client_name", "Название организации", true],
  ["inn", "Синтетический ИНН", false],
  ["region", "Региональный центр", false],
  ["segment", "Сегмент", false],
  ["city", "Город", false],
  ["activity_type", "Вид деятельности", false],
  ["employee_count", "Численность", false],
  ["dms_state", "Состояние ДМС", false],
  ["ns_state", "Состояние НС", false],
  ["nbs_product", "Небанковский продукт", false],
  ["nbs_subtype", "Подтип НБС", false],
  ["nbs_state", "Состояние НБС", false],
  ["bank_product", "Банковский продукт", false],
  ["bank_product_state", "Состояние банковского продукта", false],
  ["bank_product_present", "Продукт есть у клиента", false],
  ["bank_product_context", "Банковский контекст", false],
  ["connected_at", "Дата подключения продукта", false],
  ["disconnected_at", "Дата отключения продукта", false],
  ["is_active", "Активность клиента", false],
  ["holding_flag", "Флаг холдинга", false],
  ["dms_connected_at", "ДМС: дата подключения", false],
  ["dms_disconnected_at", "ДМС: дата отключения", false],
  ["ns_connected_at", "НС: дата подключения", false],
  ["ns_disconnected_at", "НС: дата отключения", false],
  ["snapshot_date", "Дата среза в файле", false],
  ["note", "Синтетическая заметка", false],
] as const;

function mappingKey(mapping: Record<string, string>) {
  return JSON.stringify(Object.entries(mapping).sort(([left], [right]) => left.localeCompare(right)));
}

function Citation({ source }: { source: FieldSource }) {
  return (
    <figure className="import-citation">
      <blockquote>{source.quote}</blockquote>
      <figcaption>{source.locator}{source.label_text && ` · ${source.label_text} (${source.label_locator})`}</figcaption>
    </figure>
  );
}

export function ImportWorkflow({ onSnapshotCreated }: { onSnapshotCreated?: (snapshot: Snapshot) => void } = {}) {
  const [file, setFile] = useState<File | null>(null);
  const [uploadMode, setUploadMode] = useState<"auto" | "document" | "columns">("auto");
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [previewMapping, setPreviewMapping] = useState<Record<string, string>>({});
  const [snapshotDate, setSnapshotDate] = useState("");
  const [acceptedWarnings, setAcceptedWarnings] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmed, setConfirmed] = useState("");
  const confirmation = useRef<{ request: string; key: string } | null>(null);

  const fromDocument = preview?.extraction_method === "document";
  const mappingIsCurrent = preview !== null && (fromDocument || mappingKey(mapping) === mappingKey(previewMapping));
  const allWarningsAccepted = preview?.warnings.every((warning) => acceptedWarnings.includes(warning)) ?? false;
  const canConfirm = Boolean(
    preview?.can_confirm &&
      mappingIsCurrent &&
      snapshotDate &&
      allWarningsAccepted &&
      !busy,
  );

  const warningLabels = useMemo(
    () =>
      Object.fromEntries(
        preview?.issues
          .filter((issue) => issue.severity === "warning")
          .map((issue) => [issue.code, issue.message]) ?? [],
      ),
    [preview],
  );

  async function showPreview(selectedFile: File, selectedMapping?: Record<string, string>) {
    setBusy(true);
    setError("");
    setConfirmed("");
    try {
      const result = await createImportPreview(selectedFile, selectedMapping, uploadMode === "document" ? "document" : "auto");
      const appliedMapping = selectedMapping ?? result.proposed_mapping;
      setPreview(result);
      setMapping(appliedMapping);
      setPreviewMapping(appliedMapping);
      setSnapshotDate(result.suggested_snapshot_date ?? "");
      setAcceptedWarnings([]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось прочитать файл");
      setPreview(null);
    } finally {
      setBusy(false);
    }
  }

  async function onSubmitFile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (file) await showPreview(file, uploadMode === "columns" ? {} : undefined);
  }

  async function onApplyMapping() {
    if (file) await showPreview(file, mapping);
  }

  async function onConfirm() {
    if (!preview || !canConfirm) return;
    setBusy(true);
    setError("");
    try {
      const payload = {
        preview_id: preview.preview_id,
        column_mapping: mapping,
        snapshot_date: snapshotDate,
        accepted_warnings: [...acceptedWarnings].sort(),
      };
      const request = JSON.stringify(payload);
      if (confirmation.current?.request !== request) {
        confirmation.current = { request, key: crypto.randomUUID() };
      }
      const snapshot = await confirmSnapshot(payload, confirmation.current.key);
      setConfirmed(`${snapshot.snapshot_date} · версия ${snapshot.version}`);
      setPreview(null);
      onSnapshotCreated?.(snapshot);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось подтвердить срез");
    } finally {
      setBusy(false);
    }
  }

  function toggleWarning(code: string) {
    setAcceptedWarnings((current) =>
      current.includes(code) ? current.filter((item) => item !== code) : [...current, code],
    );
  }

  return (
    <section className="workspace-card" aria-labelledby="import-title">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Администратор · только synthetic</p>
          <h2 id="import-title">Подготовить срез</h2>
        </div>
        <span className="data-badge">СИНТЕТИЧЕСКИЕ ДАННЫЕ</span>
      </div>

      <ol className="import-flow-steps" aria-label="Шаги подготовки среза">
        <li><b>1</b><span>Загрузить файл</span></li>
        <li><b>2</b><span>Проверить извлечённые данные</span></li>
        <li><b>3</b><span>Подтвердить дату и срез</span></li>
        <li><b>4</b><span>Смотреть обновлённый анализ</span></li>
      </ol>

      <form className="upload-form" onSubmit={onSubmitFile}>
        <label className="field file-field">
          <span id="import-file-label">Файл с организациями</span>
          <input
            type="file"
            accept=".csv,.tsv,.xlsx,.docx,.pdf"
            aria-labelledby="import-file-label"
            aria-describedby="import-file-formats"
            disabled={busy}
            onChange={(event) => {
              const selected = event.currentTarget.files?.[0] ?? null;
              setFile(selected);
              setUploadMode("auto");
              setPreview(null);
              setError("");
              setConfirmed("");
            }}
          />
          <small id="import-file-formats">CSV, TSV, XLSX, DOCX или PDF с текстовым слоем · до 10 МБ. Для свободного XLSX выберите извлечение моделью или сопоставьте колонки вручную.</small>
        </label>
        {file?.name.toLowerCase().endsWith(".xlsx") && (
          <label className="field">
            <span>Обработка Excel</span>
            <select
              value={uploadMode}
              disabled={busy}
              onChange={(event) => {
                setUploadMode(event.currentTarget.value as typeof uploadMode);
                setPreview(null);
                setError("");
                setConfirmed("");
              }}
            >
              <option value="auto">Автоматически</option>
              <option value="columns">Сопоставить колонки вручную</option>
              <option value="document">Извлечь поля моделью</option>
            </select>
          </label>
        )}
        <button className="button button-primary" type="submit" disabled={!file || busy}>
          {busy ? "Обработка…" : "Загрузить и проверить"}
        </button>
      </form>

      {error && <p className="notice notice-error" role="alert">{error}</p>}
      {confirmed && <p className="notice notice-success" role="status">Срез сохранён: {confirmed}</p>}

      {preview && (
        <div className="preview-content">
          <div className="preview-summary">
            <span>{preview.row_count} строк</span>
            {!fromDocument && <span>{preview.columns.length} колонок</span>}
            {!fromDocument && <span>Предпросмотр первых {preview.rows.length} строк</span>}
            <span>Действует до {new Date(preview.expires_at).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })}</span>
          </div>

          {!fromDocument && <fieldset className="mapping-fieldset" disabled={busy}>
            <legend>Сопоставление колонок</legend>
            <p className="field-hint">Проверьте автоматический выбор. После изменения нажмите «Применить сопоставление», чтобы пересчитать проверку.</p>
            <div className="mapping-grid">
              {MAPPABLE_FIELDS.map(([field, label, required]) => (
                <label className="field" key={field}>
                  <span>{label}{required ? " *" : ""}</span>
                  <select
                    value={mapping[field] ?? ""}
                    onChange={(event) => {
                      const value = event.currentTarget.value;
                      setMapping((current) => {
                        const next = { ...current };
                        if (value) next[field] = value;
                        else delete next[field];
                        return next;
                      });
                    }}
                  >
                    <option value="">Не сопоставлять</option>
                    {preview.columns.map((column) => (
                      <option value={column} key={column}>{column}</option>
                    ))}
                  </select>
                </label>
              ))}
            </div>
            {!mappingIsCurrent && (
              <button className="button button-secondary" type="button" onClick={onApplyMapping}>
                Применить сопоставление и проверить снова
              </button>
            )}
          </fieldset>}

          {fromDocument && preview.rows.map((row, index) => (
            <details className="import-document-row" key={index} open={index === 0}>
              <summary>{row.client_name ?? "Клиент без названия"}{row.source_client_id && ` · ${row.source_client_id}`}</summary>
              <dl>
                {MAPPABLE_FIELDS.filter(([field]) => field !== "snapshot_date" && row[field] != null).map(([field, label]) => {
                  const source = preview.field_sources?.[index]?.[field];
                  return (
                    <div key={field}>
                      <dt>{label}</dt>
                      <dd>
                        {row[field]}{source && <Citation source={source} />}
                        {source?.related_sources && (
                          <details>
                            <summary>Связанные фрагменты</summary>
                            {source.related_sources.map((related) => <Citation key={`${related.locator}:${related.excerpt_sha256}`} source={related} />)}
                          </details>
                        )}
                      </dd>
                    </div>
                  );
                })}
              </dl>
            </details>
          ))}

          <div className="date-confirmation">
            <label className="field" htmlFor="snapshot-date">
              <span>Подтвердите дату этого среза</span>
              <input
                id="snapshot-date"
                type="date"
                value={snapshotDate}
                onChange={(event) => setSnapshotDate(event.currentTarget.value)}
                readOnly={fromDocument && Boolean(preview.suggested_snapshot_date)}
                required
              />
            </label>
            <p>{preview.suggested_snapshot_date ? "Проверьте указанную в документе дату среза." : "Укажите дату среза."}</p>
            {preview.suggested_snapshot_date && preview.snapshot_date_sources?.map((source) => (
              <Citation key={source.locator} source={source} />
            ))}
          </div>

          {preview.issues.length > 0 && (
            <div className="issue-panel" aria-labelledby="issues-title">
              <div className="issue-heading">
                <h3 id="issues-title">Проверка данных</h3>
                <span>{preview.issues_total} замечаний</span>
              </div>
              <ul className="issue-list">
                {preview.issues.map((issue, index) => (
                  <li className={`issue issue-${issue.severity}`} key={`${issue.code}-${issue.row ?? "file"}-${index}`}>
                    <span className="issue-tag">{issue.severity === "error" ? "Блокирует" : "Предупреждение"}</span>
                    <span>{issue.message}</span>
                    <small>{issue.row ? `${fromDocument ? "Запись" : "Строка"} ${issue.row}` : "Файл"}{issue.field ? ` · ${issue.field}` : ""}</small>
                    {issue.sources?.map((source) => (
                      <Citation key={`${source.locator}:${source.value}`} source={source} />
                    ))}
                  </li>
                ))}
              </ul>
              {preview.issues_total > preview.issues.length && (
                <p className="field-hint">Показаны первые {preview.issues.length} из {preview.issues_total} замечаний.</p>
              )}
            </div>
          )}

          {preview.warnings.length > 0 && (
            <fieldset className="warning-acceptance">
              <legend>Подтвердите принятие предупреждений</legend>
              {preview.warnings.map((warning) => (
                <label className="checkbox-row" key={warning}>
                  <input
                    type="checkbox"
                    checked={acceptedWarnings.includes(warning)}
                    onChange={() => toggleWarning(warning)}
                  />
                  <span>{warningLabels[warning] ?? warning}</span>
                </label>
              ))}
            </fieldset>
          )}

          {!preview.can_confirm && <p className="notice notice-error">Сохранение заблокировано: исправьте ошибки в файле и загрузите его снова.</p>}
          {preview.can_confirm && !mappingIsCurrent && <p className="notice notice-warning">Сопоставление изменено. Сначала пересчитайте предпросмотр.</p>}
          <button className="button button-primary" type="button" onClick={onConfirm} disabled={!canConfirm}>
            Подтвердить и сохранить один срез
          </button>
        </div>
      )}
    </section>
  );
}
