import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  confirmSnapshotDelta,
  createImportPreview,
  listSnapshots,
  previewSnapshotDelta,
  type DeltaPreview,
  type Snapshot,
} from "../../api/imports";

const STATE_LABELS: Record<string, string> = {
  present: "Есть",
  absent: "Не подключён",
  disconnected: "Отключён",
  unknown: "Статус не указан",
  not_observed: "Нет записи",
};

function displayDeltaValue(field: string, value: string | null) {
  if (value === null || value === undefined || value === "") return "—";
  if (field.endsWith("_state")) return STATE_LABELS[value] ?? value;
  return value;
}

export function SnapshotDeltaPanel({ onSnapshotCreated }: { onSnapshotCreated?: (snapshot: Snapshot) => void } = {}) {
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  const [baseId, setBaseId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [delta, setDelta] = useState<DeltaPreview | null>(null);
  const [mapping, setMapping] = useState<Record<string, string>>({});
  const [acceptedWarnings, setAcceptedWarnings] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const confirmation = useRef<{ request: string; key: string } | null>(null);

  const base = snapshots.find((snapshot) => snapshot.snapshot_id === baseId) ?? null;
  const warningMessages = useMemo(() => Object.fromEntries(
    (delta?.issues ?? []).filter((issue) => issue.severity === "warning").map((issue) => [issue.code, issue.message]),
  ), [delta]);
  const allWarningsAccepted = delta?.warnings.every((warning) => acceptedWarnings.includes(warning)) ?? false;
  const canConfirm = Boolean(delta?.can_confirm && allWarningsAccepted && base && !busy);

  async function loadSnapshots(preferredId?: string) {
    try {
      const response = await listSnapshots(false);
      setSnapshots(response.items);
      setBaseId((current) => preferredId ?? (response.items.some((item) => item.snapshot_id === current) ? current : response.items[0]?.snapshot_id ?? ""));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить версии срезов");
    }
  }

  useEffect(() => {
    void loadSnapshots();
  }, []);

  async function onPreview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || !base) return;
    setBusy(true); setError(""); setMessage(""); setDelta(null);
    try {
      const imported = await createImportPreview(file);
      const nextDelta = await previewSnapshotDelta(base.snapshot_id, imported.preview_id);
      setMapping(imported.proposed_mapping);
      setDelta(nextDelta);
      setAcceptedWarnings([]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось рассчитать отличия файла");
    } finally {
      setBusy(false);
    }
  }

  async function onConfirm() {
    if (!base || !delta || !canConfirm) return;
    setBusy(true); setError(""); setMessage("");
    try {
      const payload = {
        snapshotId: base.snapshot_id,
        expectedSourceVersion: base.version,
        previewId: delta.preview_id,
        columnMapping: mapping,
        snapshotDate: base.snapshot_date,
        acceptedWarnings: [...acceptedWarnings].sort(),
      };
      const request = JSON.stringify(payload);
      if (confirmation.current?.request !== request) confirmation.current = { request, key: crypto.randomUUID() };
      const created = await confirmSnapshotDelta(payload, confirmation.current.key);
      setMessage(`Создана версия ${created.version} от ${created.snapshot_date}. Предыдущая версия ${base.version} сохранена в истории.`);
      setDelta(null);
      setFile(null);
      await loadSnapshots(created.snapshot_id);
      onSnapshotCreated?.(created);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось создать версию из обновлённого файла");
    } finally {
      setBusy(false);
    }
  }

  function toggleWarning(code: string) {
    setAcceptedWarnings((current) => current.includes(code) ? current.filter((item) => item !== code) : [...current, code]);
  }

  return (
    <section className="workspace-card snapshot-delta-panel" aria-labelledby="delta-title">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Delta-обновление · версии сохраняются</p>
          <h2 id="delta-title">Загрузить обновлённые файлы менеджеров</h2>
        </div>
        <span className="data-badge">СИНТЕТИЧЕСКИЕ ДАННЫЕ</span>
      </div>
      <p className="field-hint">
        Выберите текущую версию среза и загрузите обновлённый Excel/CSV менеджера. Система покажет только отличия
        (поле: было → стало), добавит новых клиентов и создаст следующую версию за ту же дату. Прежние версии и граф
        обновятся автоматически.
      </p>
      <form className="delta-upload-form" onSubmit={onPreview}>
        <label className="field">
          <span>Обновляемая версия среза</span>
          <select value={baseId} onChange={(event) => { setBaseId(event.currentTarget.value); setDelta(null); }} disabled={busy || !snapshots.length}>
            {snapshots.map((snapshot) => (
              <option key={snapshot.snapshot_id} value={snapshot.snapshot_id}>
                {snapshot.snapshot_date} · версия {snapshot.version}{snapshot.parent_snapshot_id ? " · обновление" : ""}
              </option>
            ))}
          </select>
        </label>
        <label className="field file-field">
          <span>Обновлённый файл менеджера</span>
          <input
            type="file"
            accept=".csv,.tsv,.xlsx,.docx,.pdf"
            disabled={busy}
            onChange={(event) => { setFile(event.currentTarget.files?.[0] ?? null); setDelta(null); setError(""); setMessage(""); }}
          />
        </label>
        <button className="button button-primary" type="submit" disabled={!base || !file || busy}>
          {busy ? "Сравниваю с версией…" : "Показать изменения"}
        </button>
      </form>

      {error && <p className="notice notice-error" role="alert">{error}</p>}
      {message && <p className="notice notice-success" role="status">{message}</p>}

      {delta && base && (
        <div className="delta-preview">
          <div className="delta-summary">
            <strong>Версия {base.snapshot_date} · v{base.version} → новая версия</strong>
            <span>Изменений: {delta.changes_count} · новых клиентов: {delta.new_clients.length} · без изменений: {delta.unchanged_count}</span>
          </div>

          {delta.issues.length > 0 && (
            <div className="issue-panel">
              <h3>Проверка файла</h3>
              <ul className="issue-list">
                {delta.issues.slice(0, 12).map((issue, index) => (
                  <li className={`issue issue-${issue.severity}`} key={`${issue.code}-${issue.row ?? "file"}-${index}`}>
                    <span className="issue-tag">{issue.severity === "error" ? "Блокирует" : "Предупреждение"}</span>
                    <span>{issue.message}</span>
                    <small>{issue.row ? `Строка ${issue.row}` : "Файл"}</small>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {delta.changed_clients.length === 0 && delta.new_clients.length === 0 ? (
            <p className="notice notice-warning">В файле нет отличий от выбранной версии. Дубликат обновления не требуется.</p>
          ) : (
            <div className="delta-columns">
              <div>
                <h3>Изменения по клиентам ({delta.changed_clients.length})</h3>
                {delta.changed_clients.length === 0 ? <p className="field-hint">Изменений по существующим клиентам нет.</p> : (
                  <ul className="delta-change-list">
                    {delta.changed_clients.map((client) => (
                      <li key={client.source_client_id}>
                        <strong>{client.client_name} <small>{client.source_client_id} · строка {client.row_number}</small></strong>
                        <ul>
                          {client.changes.map((change, index) => (
                            <li key={`${client.source_client_id}-${change.field}-${index}`}>
                              <span>{change.label}:</span>{" "}
                              <del>{displayDeltaValue(change.field, change.old_value)}</del>
                              {" → "}
                              <ins>{displayDeltaValue(change.field, change.new_value)}</ins>
                            </li>
                          ))}
                        </ul>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div>
                <h3>Новые клиенты ({delta.new_clients.length})</h3>
                {delta.new_clients.length === 0 ? <p className="field-hint">Новых клиентов в файле нет.</p> : (
                  <ul className="delta-change-list">
                    {delta.new_clients.map((client) => (
                      <li key={client.source_client_id}><strong>{client.client_name}</strong> <small>{client.source_client_id} · строка {client.row_number}</small></li>
                    ))}
                  </ul>
                )}
                <p className="field-hint">Без изменений осталось клиентов: {delta.unchanged_count}. Клиенты, отсутствующие в новом файле, сохранятся из выбранной версии.</p>
              </div>
            </div>
          )}

          {delta.warnings.length > 0 && (
            <fieldset className="warning-acceptance">
              <legend>Подтвердите принятие предупреждений</legend>
              {delta.warnings.map((warning) => (
                <label className="checkbox-row" key={warning}>
                  <input type="checkbox" checked={acceptedWarnings.includes(warning)} onChange={() => toggleWarning(warning)} />
                  <span>{warningMessages[warning] ?? warning}</span>
                </label>
              ))}
            </fieldset>
          )}

          {!delta.can_confirm && <p className="notice notice-error">Обновление недоступно: исправьте блокирующие ошибки или загрузите файл с отличиями.</p>}
          <div className="form-actions">
            <button className="button button-primary" type="button" onClick={() => void onConfirm()} disabled={!canConfirm}>
              {busy ? "Создаю версию…" : `Создать версию ${base.snapshot_date} → v${base.version + 1}`}
            </button>
            <button className="button button-quiet" type="button" onClick={() => setDelta(null)} disabled={busy}>Отменить</button>
          </div>
        </div>
      )}
    </section>
  );
}
