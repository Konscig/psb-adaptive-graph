import { useState } from "react";
import { submitCardFeedback, type CardFeedback } from "../../api/cards";
import type { DemoRole } from "../coverage/DemoRoleSwitcher";

const CHOICE_LABELS: Record<string, string> = {
  accepted: "Принято к рассмотрению",
  postponed: "Отложено",
  irrelevant: "Не актуально",
};

export function CardFeedbackForm({ cardId, role, feedback = [] }: { cardId: string; role: DemoRole; feedback?: CardFeedback[] }) {
  const [choice, setChoice] = useState<"accepted" | "postponed" | "irrelevant">("postponed");
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState("");
  const [saving, setSaving] = useState(false);
  const [savedFeedback, setSavedFeedback] = useState(feedback);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setMessage("");
    try {
      const saved = await submitCardFeedback(cardId, { choice, reason, demo_role: role });
      setMessage(saved.meaning);
      setSavedFeedback((current) => [{
        feedback_id: saved.feedback_id,
        choice: saved.choice,
        reason: saved.reason,
        demo_role: role,
        created_at: saved.created_at,
      }, ...current]);
      setReason("");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Не удалось сохранить мнение");
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="card-feedback" onSubmit={(event) => void submit(event)}>
      <h4>Мнение менеджера</h4>
      <p>Заметка сохраняется в истории этой карточки и не меняет факты или статусы продуктов.</p>
      <label className="field" htmlFor="card-feedback-choice">
        <span>Решение по разбору</span>
        <select id="card-feedback-choice" value={choice} onChange={(event) => setChoice(event.currentTarget.value as typeof choice)}>
          <option value="accepted">Принято к рассмотрению</option>
          <option value="postponed">Отложено</option>
          <option value="irrelevant">Не актуально</option>
        </select>
      </label>
      <label className="field" htmlFor="card-feedback-reason">
        <span>Заметка менеджера</span>
        <textarea id="card-feedback-reason" value={reason} onChange={(event) => setReason(event.currentTarget.value)} required maxLength={1000} rows={3} />
      </label>
      <button className="button button-primary" type="submit" disabled={saving || !reason.trim()}>{saving ? "Сохраняю…" : "Сохранить мнение"}</button>
      {message && <p role="status" className="field-hint">{message}</p>}
      <section className="saved-manager-notes" aria-label="Сохранённые заметки менеджера">
        <div className="saved-manager-notes-heading"><strong>Сохранённые заметки</strong><span>{savedFeedback.length}</span></div>
        {savedFeedback.length ? <ul>{savedFeedback.map((item) => (
          <li key={item.feedback_id}>
            <div><strong>{CHOICE_LABELS[item.choice] ?? item.choice}</strong><time>{item.created_at ? new Date(item.created_at).toLocaleString("ru-RU") : "Дата не указана"}</time></div>
            <p>{item.reason}</p>
          </li>
        ))}</ul> : <p className="field-hint">После сохранения заметка появится здесь и станет доступна для экспорта по выбранному срезу.</p>}
      </section>
    </form>
  );
}
