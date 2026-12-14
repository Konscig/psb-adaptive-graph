import { expect, test } from "@playwright/test";

const organization = {
  organization_id: "public-org-1",
  data_mode: "public",
  inn: "3528139768",
  legal_name: "ООО АЛЬТЕРНАТИВА",
  ogrn: null,
  registry_status: "unknown",
  region: "unknown",
  bank_client_status: "unknown",
  dms_status: "unknown",
  ns_status: "unknown",
};

const detail = {
  ...organization,
  verified_facts: [],
  uncertain_material: [],
  gaps: ["bank_client_status", "dms_status", "ns_status"],
};

test("public mode shows local facts only and records safe selection/open metadata", async ({ page }) => {
  const interactions: Array<Record<string, unknown>> = [];
  const requests: string[] = [];
  page.on("request", (request) => requests.push(request.url()));
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/v1/public-organizations") {
      await route.fulfill({ json: { items: [organization], page: 1, limit: 50, total: 1 } });
    } else if (url.pathname === "/api/v1/public-organizations/public-org-1") {
      await route.fulfill({ json: detail });
    } else if (url.pathname === "/api/v1/events/interactions") {
      interactions.push(JSON.parse(route.request().postData() ?? "{}") as Record<string, unknown>);
      await route.fulfill({ status: 201, json: { event_id: "event-1" } });
    } else {
      await route.fulfill({ json: { items: [], page: 1, limit: 50, total: 0 } });
    }
  });

  await page.goto("/");
  await page.getByRole("navigation", { name: "Разделы проекта" }).getByRole("button", { name: "Публичные факты" }).click();
  await expect(page.getByRole("heading", { name: "Публичные факты об организациях" })).toBeVisible();
  await page.getByRole("button", { name: /ИНН 3528139768/ }).click();
  await expect(page.getByRole("heading", { name: "Подтверждённые факты" })).toBeVisible();
  await expect(page.getByText("Неизвестно").first()).toBeVisible();
  const publicContent = page.locator(".workspace-content");
  await expect(publicContent.getByRole("heading", { name: "Журнал событий" })).toHaveCount(0);
  await expect(publicContent.getByRole("button", { name: /экспорт|feedback|карточка/i })).toHaveCount(0);

  await expect.poll(() => interactions.length).toBe(2);
  expect(interactions).toEqual([
    { event_type: "public.mode_selected", demo_role: "analysis", data_mode: "public" },
    { event_type: "public.organization_opened", demo_role: "analysis", resource_id: "public-org-1", data_mode: "public" },
  ]);
  expect(requests.every((url) => new URL(url).origin === "http://127.0.0.1:4173")).toBe(true);
});
