import { useEffect, useMemo, useState, type FormEvent } from "react";
import {
  createSnapshotRevision,
  type RevisionChange,
  type Snapshot,
} from "../../api/imports";
import type { EvidenceCard } from "../../api/cards";

type EditField =
  | "display_name"
  | "region"
  | "segment"
  | "city"
  | "activity_type"
  | "employee_count"
  | "note"
  | "dms_state"
  | "ns_state"
  | "dms_connected_at"
  | "dms_disconnected_at"
  | "ns_connected_at"
  | "ns_disconnected_at";

type FormValues = Record<EditField, string>;

function factValue(card: EvidenceCard, kind: string): string {
  const fact = card.card_payload.facts.find((item) => item.kind === kind);
  const value = fact?.values?.[0];
  return value === null || value === undefined ? "" : String(value);
}

function productState(card: EvidenceCard, code: string) {
  return card.card_payload.products.find((item) => item.code === code);
}

function initialStateValue(value: string): string {
  if (value === "not_observed") return "";
  return ["present", "absent", "disconnected", "unknown"].includes(value) ? value : "";
}

function initialForm(card: EvidenceCard): FormValues {
  const profile = card.card_payload.profile as Record<string, unknown>;
  const dms = productState(card, "NBS-DMS");
  const ns = productState(card, "NBS-NS");
  const text = (value: unknown) => value === null || value === undefined ? "" : String(value);
  return {
    display_name: text(profile.display_name ?? card.display_name),
    region: text(profile.region),
    segment: text(profile.segment),
    city: text(profile.city),
    activity_type: text(profile.activity_type),
    employee_count: text(profile.employee_count),
    note: factValue(card, "note"),
    dms_state: initialStateValue(dms?.state ?? factValue(card, "dms_state")),
    ns_state: initialStateValue(ns?.state ?? factValue(card, "ns_state")),
    dms_connected_at: (dms?.connected_at ?? factValue(card, "dms_connected_at")).slice(0, 10),
    dms_disconnected_at: (dms?.disconnected_at ?? factValue(card, "dms_disconnected_at")).slice(0, 10),
    ns_connected_at: (ns?.connected_at ?? factValue(card, "ns_connected_at")).slice(0, 10),
    ns_disconnected_at: (ns?.disconnected_at ?? factValue(card, "ns_disconnected_at")).slice(0, 10),
  };
}

export function CompanyEditModal({
  card,
  snapshotId,
  onClose,
  onSaved,
}: {
  card: EvidenceCard;
  snapshotId: string;
  onClose: () => void;
  onSaved: (snapshot: Snapshot, sourceClientId: string) => void;
}) {
  const initial = useMemo(() => initialForm(card), [card]);
  const [values, setValues] = useState<FormValues>(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !busy) onClose();
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [busy, onClose]);

  function setField(field: EditField, value: string) {
    setValues((current) => ({ ...current, [field]: value }));
  }

  function buildChanges(): RevisionChange[] | string {
    const changes: RevisionChange[] = [];
    const source = card.source_client_id;
    const textOrNull = (value: string) => value.trim() ? value.trim() : null;
    const addText = (field: EditField, allowNull: boolean) => {
      const next = textOrNull(values[field]);
      const previous = textOrNull(initial[field]);
      if (next !== previous) changes.push({ source_client_id: source, field, value: allowNull ? next : (next ?? "") });
    };

    if (!values.display_name.trim()) return "Название организации не может быть пустым.";
    if (values.display_name.trim() !== initial.display_name.trim()) {
      changes.push({ source_client_id: source, field: "display_name", value: values.display_name.trim() });
    }
    for (const field of ["region", "segment", "city", "activity_type"] as const) addText(field, true);

    const employeeRaw = values.employee_count.trim();
    if (employeeRaw) {
      if (!/^\d+$/.test(employeeRaw)) return "Численность должна быть неотрицательным целым числом.";
    }
    const nextEmployee = employeeRaw ? Number(employeeRaw) : null;
    const previousEmployee = initial.employee_count.trim() ? Number(initial.employee_count.trim()) : null;
    if (nextEmployee !== previousEmployee) changes.push({ source_client_id: source, field: "employee_count", value: nextEmployee });

    if (values.note.trim() !== initial.note.trim()) {
      if (values.note.length > 4000) return "Заметка не должна превышать 4000 символов.";
      changes.push({ source_client_id: source, field: "note", value: values.note.trim() || null });
    }

    for (const [prefix, stateField] of [["dms", "dms_state"], ["ns", "ns_state"]] as const) {
      const nextState = values[stateField];
      const previousState = initial[stateField];
      const connectedField = `${prefix}_connected_at` as EditField;
      const disconnectedField = `${prefix}_disconnected_at` as EditField;
      if (nextState && nextState !== previousState) changes.push({ source_client_id: source, field: stateField, value: nextState });
      if (nextState === "disconnected" && !values[disconnectedField]) {
        return `Для состояния «Отключён» (${prefix === "dms" ? "ДМС" : "НС"}) укажите дату отключения.`;
      }
      if (values[connectedField] && values[disconnectedField] && values[disconnectedField] < values[connectedField]) {
        return `Дата отключения (${prefix === "dms" ? "ДМС" : "НС"}) не может быть раньше даты подключения.`;
      }
      for (const dateField of [connectedField, disconnectedField]) {
        if (values[dateField] !== initial[dateField]) {
          changes.push({ source_client_id: source, field: dateField, value: values[dateField] || null });
        }
      }
    }
    return changes;
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const result = buildChanges();
    if (typeof result === "string") {
      setError(result);
      return;
    }
    if (!result.length) {
      setError("Вы не изменили ни одного поля.");
      return;
    }
    setBusy(true);
    try {
      const created = await createSnapshotRevision({
        snapshotId,
        expectedSourceVersion: card.card_payload.snapshot_version,
        changes: result,
        origin: "card_edit",
      });
      onSaved(created, card.source_client_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить изменения");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="company-edit-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) onClose(); }}>
      <section className="company-edit-dialog" role="dialog" aria-modal="true" aria-labelledby="company-edit-title">
        <header>
          <div>
            <p className="eyebrow">Транзакция в базу · {card.source_client_id}</p>
            <h3 id="company-edit-title">Изменить данные компании</h3>
          </div>
          <button type="button" className="git-modal-close" onClick={onClose} disabled={busy} aria-label="Закрыть форму изменения">×</button>
        </header>
        <p className="field-hint">
          Изменения создадут новую версию среза (v{card.card_payload.snapshot_version + 1}) и отдельную транзакцию с ID
          в истории. Текущая версия и все прошлые транзакции сохранятся.
        </p>
        <form className="company-edit-form" onSubmit={submit}>
          <fieldset>
            <legend>Профиль компании</legend>
            <div className="company-edit-grid">
              <label className="field company-edit-wide"><span>Название организации *</span><input value={values.display_name} onChange={(event) => setField("display_name", event.currentTarget.value)} required /></label>
              <label className="field"><span>Региональный центр</span><input value={values.region} onChange={(event) => setField("region", event.currentTarget.value)} /></label>
              <label className="field"><span>Сегмент</span><input value={values.segment} onChange={(event) => setField("segment", event.currentTarget.value)} /></label>
              <label className="field"><span>Город</span><input value={values.city} onChange={(event) => setField("city", event.currentTarget.value)} /></label>
              <label className="field"><span>Вид деятельности</span><input value={values.activity_type} onChange={(event) => setField("activity_type", event.currentTarget.value)} /></label>
              <label className="field"><span>Численность</span><input type="number" min={0} value={values.employee_count} onChange={(event) => setField("employee_count", event.currentTarget.value)} /></label>
            </div>
          </fieldset>
          <fieldset>
            <legend>Заметка менеджера</legend>
            <label className="field">
              <span>Текст заметки</span>
              <textarea value={values.note} maxLength={4000} rows={3} onChange={(event) => setField("note", event.currentTarget.value)} />
            </label>
          </fieldset>
          <fieldset>
            <legend>Продукты страхования</legend>
            <div className="company-edit-product-row">
              <label className="field"><span>ДМС</span>
                <select value={values.dms_state} onChange={(event) => setField("dms_state", event.currentTarget.value)}>
                  <option value="" disabled>Нет записи</option>
                  <option value="present">Есть</option>
                  <option value="absent">Не подключён</option>
                  <option value="disconnected">Отключён</option>
                  <option value="unknown">Статус не указан</option>
                </select>
              </label>
              <label className="field"><span>ДМС подключён с</span><input type="date" value={values.dms_connected_at} onChange={(event) => setField("dms_connected_at", event.currentTarget.value)} /></label>
              <label className="field"><span>ДМС отключён с</span><input type="date" value={values.dms_disconnected_at} onChange={(event) => setField("dms_disconnected_at", event.currentTarget.value)} /></label>
            </div>
            <div className="company-edit-product-row">
              <label className="field"><span>НС</span>
                <select value={values.ns_state} onChange={(event) => setField("ns_state", event.currentTarget.value)}>
                  <option value="" disabled>Нет записи</option>
                  <option value="present">Есть</option>
                  <option value="absent">Не подключён</option>
                  <option value="disconnected">Отключён</option>
                  <option value="unknown">Статус не указан</option>
                </select>
              </label>
              <label className="field"><span>НС подключён с</span><input type="date" value={values.ns_connected_at} onChange={(event) => setField("ns_connected_at", event.currentTarget.value)} /></label>
              <label className="field"><span>НС отключён с</span><input type="date" value={values.ns_disconnected_at} onChange={(event) => setField("ns_disconnected_at", event.currentTarget.value)} /></label>
            </div>
          </fieldset>
          {error && <p role="alert" className="notice notice-error">{error}</p>}
          <footer>
            <button type="button" className="button button-secondary" onClick={onClose} disabled={busy}>Отмена</button>
            <button type="submit" className="button button-primary" disabled={busy}>{busy ? "Сохраняю транзакцию…" : "Сохранить и создать версию"}</button>
          </footer>
        </form>
      </section>
    </div>
  );
}
