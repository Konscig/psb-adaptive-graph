import { useEffect, useState, type FormEvent } from "react";
import {
  createSnapshotRevision,
  listSnapshots,
  type RevisionChange,
  type Snapshot,
} from "../../api/imports";

const REVISION_FIELDS = [
  ["display_name", "Название организации", "text"],
  ["region", "Региональный центр", "text"],
  ["segment", "Сегмент", "text"],
  ["city", "Город", "text"],
  ["activity_type", "Вид деятельности", "text"],
  ["employee_count", "Численность", "number"],
  ["dms_state", "Состояние ДМС", "state"],
  ["ns_state", "Состояние НС", "state"],
  ["dms_connected_at", "ДМС: дата подключения", "date"],
  ["dms_disconnected_at", "ДМС: дата отключения", "date"],
  ["ns_connected_at", "НС: дата подключения", "date"],
  ["ns_disconnected_at", "НС: дата отключения", "date"],
  ["note", "Синтетическая заметка", "text"],
] as const;

type EditableChange = { source_client_id: string; field: string; value: string };

function formatTimestamp(value: string | null) {
  return value ? new Date(value).toLocaleString("ru-RU") : "не указано";
}

export function SnapshotRevisionPanel({
  onSnapshotCreated,
  showHistory = true,
}: {
  onSnapshotCreated?: (snapshot: Snapshot) => void;
  showHistory?: boolean;
} = {}) {
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [changes, setChanges] = useState<EditableChange[]>([
    { source_client_id: "", field: "region", value: "" },
  ]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  const selected = snapshots.find((snapshot) => snapshot.snapshot_id === selectedId) ?? null;

  async function refreshSnapshots() {
    setLoading(true);
    try {
      const response = await listSnapshots();
      setSnapshots(response.items);
      setSelectedId((current) => current || response.items[0]?.snapshot_id || "");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить историю срезов");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refreshSnapshots();
  }, []);

  function updateChange(index: number, key: keyof EditableChange, value: string) {
    setChanges((current) => current.map((change, item) => item === index ? { ...change, [key]: value } : change));
  }

  async function submitRevision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    setError("");
    setMessage("");
    const payload: RevisionChange[] = changes.map((change) => {
      const value = change.field === "employee_count" && change.value !== ""
        ? Number(change.value)
        : change.value || null;
      return { source_client_id: change.source_client_id.trim(), field: change.field, value };
    });
    if (payload.some((change) => !change.source_client_id || change.value === null)) {
      setError("Укажите ID клиента и новое значение для каждой корректировки.");
      return;
    }

    setBusy(true);
    try {
      const created = await createSnapshotRevision({
        snapshotId: selected.snapshot_id,
        expectedSourceVersion: selected.version,
        changes: payload,
      });
      setMessage(`Создана версия ${created.version} от ${created.snapshot_date}. Исходная версия сохранена.`);
      setChanges([{ source_client_id: "", field: "region", value: "" }]);
      await refreshSnapshots();
      setSelectedId(created.snapshot_id);
      onSnapshotCreated?.(created);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось создать версию с корректировками");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="workspace-card" aria-labelledby="revision-title">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Неизменяемая история</p>
          <h2 id="revision-title">Корректировка среза</h2>
        </div>
        <button className="button button-quiet" type="button" onClick={() => void refreshSnapshots()} disabled={loading || busy}>
          Обновить историю
        </button>
      </div>

      {loading ? <p className="field-hint">Загружаю версии срезов…</p> : snapshots.length === 0 ? (
        <p className="empty-state">Срезов пока нет. Сначала загрузите и подтвердите синтетический файл.</p>
      ) : (
        <>
          <label className="field" htmlFor="revision-source">
            <span>Исходная версия</span>
            <select id="revision-source" value={selectedId} onChange={(event) => setSelectedId(event.currentTarget.value)}>
              {snapshots.map((snapshot) => (
                <option value={snapshot.snapshot_id} key={snapshot.snapshot_id}>
                  {snapshot.snapshot_date} · версия {snapshot.version}{snapshot.parent_snapshot_id ? " · корректировка" : ""}
                </option>
              ))}
            </select>
          </label>

          {selected && (
            <div className="snapshot-metadata">
              <span><strong>Подтверждено:</strong> {formatTimestamp(selected.confirmed_at)}</span>
              <span><strong>Роль:</strong> {selected.confirmed_by_demo_role ?? "не указана"}</span>
              {selected.parent_snapshot_id && <span><strong>Родительская версия:</strong> {selected.parent_version ?? "не указана"}</span>}
              <span><strong>Изменённые поля:</strong> {selected.changed_entities.length ? selected.changed_entities.map((entry) => `${entry.source_client_id}: ${entry.fields.join(", ")}`).join("; ") : "исходный импорт"}</span>
            </div>
          )}

          <form className="revision-form" onSubmit={submitRevision}>
            <h3>Пакет изменений</h3>
            <p className="field-hint">Каждый пакет создаёт одну новую версию. Исходные данные и прежние версии остаются доступными.</p>
            {changes.map((change, index) => {
              const fieldInfo = REVISION_FIELDS.find(([field]) => field === change.field);
              const inputType = fieldInfo?.[2] ?? "text";
              return (
                <fieldset className="change-row" key={index}>
                  <legend>Изменение {index + 1}</legend>
                  <label className="field">
                    <span>DEMO-ID клиента</span>
                    <input
                      value={change.source_client_id}
                      onChange={(event) => updateChange(index, "source_client_id", event.currentTarget.value)}
                      placeholder="DEMO-001"
                      required
                    />
                  </label>
                  <label className="field">
                    <span>Поле</span>
                    <select value={change.field} onChange={(event) => updateChange(index, "field", event.currentTarget.value)}>
                      {REVISION_FIELDS.map(([field, label]) => <option value={field} key={field}>{label}</option>)}
                    </select>
                  </label>
                  <label className="field">
                    <span>Новое значение</span>
                    {inputType === "state" ? (
                      <select value={change.value} onChange={(event) => updateChange(index, "value", event.currentTarget.value)} required>
                        <option value="">Выберите состояние</option>
                        <option value="present">Есть</option>
                        <option value="absent">Не подключён</option>
                        <option value="unknown">Статус не указан</option>
                        <option value="disconnected">Отключено</option>
                      </select>
                    ) : (
                      <input
                        type={inputType}
                        min={inputType === "number" ? "0" : undefined}
                        value={change.value}
                        onChange={(event) => updateChange(index, "value", event.currentTarget.value)}
                        required
                      />
                    )}
                  </label>
                  {changes.length > 1 && (
                    <button className="button button-quiet remove-change" type="button" onClick={() => setChanges((current) => current.filter((_, item) => item !== index))}>
                      Удалить изменение
                    </button>
                  )}
                </fieldset>
              );
            })}
            <div className="form-actions">
              <button className="button button-secondary" type="button" onClick={() => setChanges((current) => [...current, { source_client_id: "", field: "region", value: "" }])}>
                Добавить изменение
              </button>
              <button className="button button-primary" type="submit" disabled={busy || !selected}>
                {busy ? "Сохраняю…" : "Подтвердить пакет и создать версию"}
              </button>
            </div>
          </form>
        </>
      )}

      {error && <p className="notice notice-error" role="alert">{error}</p>}
      {message && <p className="notice notice-success" role="status">{message}</p>}

      {showHistory && snapshots.length > 0 && (
        <div className="history-list" aria-label="История версий срезов">
          <h3>История версий</h3>
          {snapshots.map((snapshot) => (
            <article className="history-item" key={snapshot.snapshot_id}>
              <div>
                <strong>{snapshot.snapshot_date} · версия {snapshot.version}</strong>
                <span>{snapshot.parent_snapshot_id ? `Родительская версия: ${snapshot.parent_version ?? "—"}` : "Первичный импорт"}</span>
              </div>
              <div>
                <span>{snapshot.confirmed_by_demo_role ?? "роль не указана"} · {formatTimestamp(snapshot.confirmed_at)}</span>
                <span>{snapshot.changed_entities.length ? snapshot.changed_entities.map((item) => `${item.source_client_id}: ${item.fields.join(", ")}`).join("; ") : "Без последующих изменений"}</span>
              </div>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
