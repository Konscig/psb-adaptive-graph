import { useState } from "react";
import { submitCardFeedback } from "../../api/cards";
import type { DemoRole } from "../coverage/DemoRoleSwitcher";

export function CardFeedbackForm({ cardId, role }: { cardId: string; role: DemoRole }) {
  const [choice, setChoice] = useState<"accepted" | "postponed" | "irrelevant">("postponed");
  const [reason, setReason] = useState("");
  const [message, setMessage] = useState("");
  const [saving, setSaving] = useState(false);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setMessage("");
    try {
      const saved = await submitCardFeedback(cardId, { choice, reason, demo_role: role });
      setMessage(saved.meaning);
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
      <p>Запись сохраняется отдельно и не меняет факты или статус карточки.</p>
      <label className="field" htmlFor="card-feedback-choice">
        <span>Решение по разбору</span>
        <select id="card-feedback-choice" value={choice} onChange={(event) => setChoice(event.currentTarget.value as typeof choice)}>
          <option value="accepted">Принято к рассмотрению</option>
          <option value="postponed">Отложено</option>
          <option value="irrelevant">Не актуально</option>
        </select>
      </label>
      <label className="field" htmlFor="card-feedback-reason">
        <span>Причина</span>
        <textarea id="card-feedback-reason" value={reason} onChange={(event) => setReason(event.currentTarget.value)} required maxLength={1000} rows={3} />
      </label>
      <button className="button button-primary" type="submit" disabled={saving || !reason.trim()}>{saving ? "Сохраняю…" : "Сохранить мнение"}</button>
      {message && <p role="status" className="field-hint">{message}</p>}
    </form>
  );
}
