import { useEffect, useState } from "react";

type EventRow = {
  event_id: string;
  operation_id: string;
  event_type: string;
  phase: "started" | "succeeded" | "failed";
  occurred_at: string;
  demo_role: string | null;
  snapshot_ids: string[];
  snapshot_versions: Array<{ snapshot_id: string; version?: number; snapshot_date?: string }>;
  analysis_run_id: string | null;
  report_id: string | null;
  import_report_id: string | null;
  previous_event_id: string | null;
  outcome_code: string | null;
  duration_ms: number | null;
  message_code: string | null;
  parameters: Record<string, unknown>;
};

type EventPage = { items: EventRow[]; page: number; limit: number; total: number };

const EVENT_LABELS: Record<string, string> = {
  "ui.role_changed": "Смена демонстрационной роли",
  "ui.snapshot_selected": "Выбор среза",
  "ui.filters_changed": "Изменение фильтров",
  "imports.preview": "Предпросмотр загрузки",
  "snapshots.confirm": "Подтверждение среза",
  "snapshots.revise": "Исправление среза",
  "coverage.run": "Анализ покрытия",
  "cards.generate": "Формирование карточек",
  "cards.opened": "Открытие карточки",
  "cards.feedback": "Отметка менеджера",
  "bundles.create": "Анализ ДМС + НС",
  "reports.create": "Создание отчёта",
  "exports.graph": "Экспорт графа",
  "ai.experiment": "Офлайн-эксперимент ИИ",
  "comparisons.create": "Сравнение срезов",
  "public.mode_selected": "Выбор публичного режима",
  "public.organization_opened": "Открытие публичной организации",
};

const PHASE_LABELS = { started: "Начато", succeeded: "Успешно", failed: "Ошибка" } as const;

async function loadEvents(page: number, eventType: string, demoRole: string, phase: string): Promise<EventPage> {
  const params = new URLSearchParams({ page: String(page), limit: "50" });
  if (eventType) params.set("event_type", eventType);
  if (demoRole) params.set("demo_role", demoRole);
  if (phase) params.set("phase", phase);
  const response = await fetch(`/api/v1/events?${params}`);
  if (!response.ok) throw new Error("Не удалось загрузить журнал событий");
  return response.json() as Promise<EventPage>;
}

export function JournalView() {
  const [result, setResult] = useState<EventPage>({ items: [], page: 1, limit: 50, total: 0 });
  const [eventType, setEventType] = useState("");
  const [demoRole, setDemoRole] = useState("");
  const [phase, setPhase] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<EventRow | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    void loadEvents(page, eventType, demoRole, phase)
      .then((response) => { if (active) { setResult(response); setError(""); } })
      .catch((reason: unknown) => { if (active) setError(reason instanceof Error ? reason.message : "Журнал недоступен"); });
    return () => { active = false; };
  }, [page, eventType, demoRole, phase]);

  async function openDetail(event: EventRow) {
    try {
      const response = await fetch(`/api/v1/events/${event.event_id}`);
      if (!response.ok) throw new Error("Не удалось открыть событие");
      setSelected(await response.json() as EventRow);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Детали события недоступны");
    }
  }

  const eventTypes = Object.keys(EVENT_LABELS).sort();
  const pageCount = Math.max(1, Math.ceil(result.total / result.limit));

  return (
    <section className="workspace-card journal-view" aria-labelledby="journal-title">
      <div className="section-heading">
        <div><p className="eyebrow">Только безопасные метаданные</p><h2 id="journal-title">Журнал событий</h2></div>
        <span className="field-hint">Сначала новые</span>
      </div>
      <div className="filter-grid journal-filters">
        <label className="field"><span>Тип события</span><select aria-label="Тип события" value={eventType} onChange={(event) => { setPage(1); setEventType(event.currentTarget.value); }}>
          <option value="">Все события</option>{eventTypes.map((type) => <option key={type} value={type}>{EVENT_LABELS[type] ?? type}</option>)}
        </select></label>
        <label className="field"><span>Демонстрационная роль</span><select aria-label="Демонстрационная роль" value={demoRole} onChange={(event) => { setPage(1); setDemoRole(event.currentTarget.value); }}>
          <option value="">Все роли</option><option value="analysis">Пользователь анализа</option><option value="administrator">Администратор</option>
        </select></label>
        <label className="field"><span>Результат</span><select aria-label="Результат" value={phase} onChange={(event) => { setPage(1); setPhase(event.currentTarget.value); }}>
          <option value="">Все результаты</option><option value="started">Начато</option><option value="succeeded">Успешно</option><option value="failed">Ошибка</option>
        </select></label>
      </div>
      {error && <p role="alert" className="notice notice-error">{error}</p>}
      {result.items.length ? (
        <ol className="journal-list">
          {result.items.map((item) => (
            <li key={item.event_id}>
              <button type="button" className="journal-row" onClick={() => void openDetail(item)}>
                <time dateTime={item.occurred_at}>{new Date(item.occurred_at).toLocaleString("ru-RU")}</time>
                <strong>{EVENT_LABELS[item.event_type] ?? item.event_type}</strong>
                <span>{PHASE_LABELS[item.phase]}</span>
                <span>{item.demo_role === "administrator" ? "Администратор" : item.demo_role === "analysis" ? "Пользователь анализа" : "Система"}</span>
                {item.outcome_code && <small>{item.outcome_code}</small>}
              </button>
            </li>
          ))}
        </ol>
      ) : !error ? <p className="empty-state">Событий по выбранным фильтрам нет.</p> : null}
      <nav className="journal-pagination" aria-label="Страницы журнала">
        <button type="button" className="button button-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>Назад</button>
        <span>Страница {page} из {pageCount} · событий {result.total}</span>
        <button type="button" className="button button-secondary" disabled={page >= pageCount} onClick={() => setPage(page + 1)}>Дальше</button>
      </nav>
      {selected && (
        <aside className="journal-detail" aria-label="Детали события">
          <div className="section-heading"><h3>{EVENT_LABELS[selected.event_type] ?? selected.event_type}</h3><button type="button" className="button button-secondary" onClick={() => setSelected(null)}>Закрыть</button></div>
          <dl>
            <div><dt>Событие</dt><dd>{selected.event_id}</dd></div>
            <div><dt>Операция</dt><dd>{selected.operation_id}</dd></div>
            <div><dt>Статус</dt><dd>{PHASE_LABELS[selected.phase]}</dd></div>
            {selected.outcome_code && <div><dt>Результат</dt><dd>{selected.outcome_code}</dd></div>}
            {selected.analysis_run_id && <div><dt>Запуск анализа</dt><dd>{selected.analysis_run_id}</dd></div>}
            {selected.report_id && <div><dt>Отчёт</dt><dd>{selected.report_id}</dd></div>}
            {selected.import_report_id && <div><dt>Импорт</dt><dd>{selected.import_report_id}</dd></div>}
            {selected.snapshot_versions.map((snapshot) => <div key={snapshot.snapshot_id}><dt>Срез</dt><dd>{snapshot.snapshot_date ?? snapshot.snapshot_id}{snapshot.version ? ` · версия ${snapshot.version}` : ""}</dd></div>)}
          </dl>
        </aside>
      )}
    </section>
  );
}
