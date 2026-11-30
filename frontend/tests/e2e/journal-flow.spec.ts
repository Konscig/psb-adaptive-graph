import { expect, test } from "@playwright/test";

const events = [
  ["event-role", "ui.role_changed", "succeeded", "administrator", "ROLE_CHANGED"],
  ["event-filter", "ui.filters_changed", "succeeded", "analysis", "FILTERS_CHANGED"],
  ["event-import", "imports.preview", "succeeded", "administrator", "PREVIEW_CREATED"],
  ["event-analysis", "cards.generate", "succeeded", "analysis", "CARDS_CREATED"],
  ["event-feedback", "cards.feedback", "succeeded", "analysis", "FEEDBACK_SAVED"],
  ["event-export", "exports.graph", "succeeded", "analysis", "EXPORT_CREATED"],
].map(([event_id, event_type, phase, demo_role, outcome_code], index) => ({
  event_id,
  operation_id: `operation-${index}`,
  event_type,
  phase,
  occurred_at: `2026-11-30T12:0${index}:00Z`,
  demo_role,
  snapshot_ids: [],
  snapshot_versions: [],
  analysis_run_id: null,
  report_id: null,
  import_report_id: null,
  previous_event_id: null,
  outcome_code,
  duration_ms: 12,
  message_code: null,
  parameters: { data_mode: "synthetic" },
}));

test("journal shows role, filter, import, analysis, feedback, and export events", async ({ page }) => {
  await page.route("**/api/v1/events**", async (route) => {
    const url = new URL(route.request().url());
    const type = url.searchParams.get("event_type");
    const role = url.searchParams.get("demo_role");
    const items = events.filter((item) => (!type || item.event_type === type) && (!role || item.demo_role === role));
    await route.fulfill({ json: { items, page: 1, limit: 50, total: items.length } });
  });
  await page.route("**/api/v1/**", async (route) => {
    if (route.request().url().includes("/events")) return route.fallback();
    await route.fulfill({ json: { items: [], page: 1, limit: 50, total: 0 } });
  });

  await page.goto("/");
  await page.getByRole("button", { name: "Журнал событий" }).click();

  const journalRows = page.locator(".journal-row");
  for (const label of ["Смена демонстрационной роли", "Изменение фильтров", "Предпросмотр загрузки", "Формирование карточек", "Отметка менеджера", "Экспорт графа"]) {
    await expect(journalRows.filter({ hasText: label })).toHaveCount(1);
  }

  await page.getByLabel("Тип события").selectOption("ui.filters_changed");
  await expect(journalRows.filter({ hasText: "Изменение фильтров" })).toHaveCount(1);
  await expect(journalRows.filter({ hasText: "Предпросмотр загрузки" })).toHaveCount(0);

  await page.getByLabel("Тип события").selectOption("");
  await page.getByLabel("Демонстрационная роль").selectOption("administrator");
  await expect(journalRows.filter({ hasText: "Смена демонстрационной роли" })).toHaveCount(1);
  await expect(journalRows.filter({ hasText: "Экспорт графа" })).toHaveCount(0);
});
