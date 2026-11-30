import { useMemo, useState, type FormEvent } from "react";
import {
  confirmSnapshot,
  createImportPreview,
  type ImportPreview,
} from "../../api/imports";

const MAPPABLE_FIELDS = [
  ["source_client_id", "ID синтетического клиента", true],
  ["client_name", "Название организации", true],
  ["inn", "Синтетический ИНН", false],
  ["region", "Регион", false],
  ["segment", "Сегмент", false],
  ["city", "Город", false],
  ["activity_type", "Вид деятельности", false],
  ["employee_count", "Численность", false],
  ["dms_state", "Состояние ДМС", false],
  ["ns_state", "Состояние НС", false],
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

export function ImportWorkflow() {
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [previewMapping, setPreviewMapping] = useState<Record<string, string>>({});
  const [snapshotDate, setSnapshotDate] = useState("");
  const [acceptedWarnings, setAcceptedWarnings] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirmed, setConfirmed] = useState("");

  const mappingIsCurrent = preview !== null && mappingKey(mapping) === mappingKey(previewMapping);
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
      const result = await createImportPreview(selectedFile, selectedMapping);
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
    if (file) await showPreview(file);
  }

  async function onApplyMapping() {
    if (file) await showPreview(file, mapping);
  }

  async function onConfirm() {
    if (!preview || !canConfirm) return;
    setBusy(true);
    setError("");
    try {
      const snapshot = await confirmSnapshot({
        preview_id: preview.preview_id,
        column_mapping: mapping,
        snapshot_date: snapshotDate,
        accepted_warnings: acceptedWarnings,
      });
      setConfirmed(`${snapshot.snapshot_date} · версия ${snapshot.version}`);
      setPreview(null);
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

      <form className="upload-form" onSubmit={onSubmitFile}>
        <label className="field file-field">
          <span>Файл с организациями</span>
          <input
            type="file"
            accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            onChange={(event) => {
              const selected = event.currentTarget.files?.[0] ?? null;
              setFile(selected);
              setPreview(null);
              setError("");
              setConfirmed("");
            }}
          />
          <small>CSV или XLSX · до 10 МБ и 50 000 строк. XLS и XLSM не поддерживаются.</small>
        </label>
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
            <span>{preview.columns.length} колонок</span>
            <span>Предпросмотр первых {preview.rows.length} строк</span>
            <span>Действует до {new Date(preview.expires_at).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })}</span>
          </div>

          <fieldset className="mapping-fieldset" disabled={busy}>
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
          </fieldset>

          <div className="date-confirmation">
            <label className="field" htmlFor="snapshot-date">
              <span>Подтвердите дату этого среза</span>
              <input
                id="snapshot-date"
                type="date"
                value={snapshotDate}
                onChange={(event) => setSnapshotDate(event.currentTarget.value)}
                required
              />
            </label>
            <p>Если дата найдена в файле, она предложена для проверки. Подтвердите, что это дата среза, или укажите другую.</p>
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
                    <small>{issue.row ? `Строка ${issue.row}` : "Файл"}{issue.field ? ` · ${issue.field}` : ""}</small>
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
