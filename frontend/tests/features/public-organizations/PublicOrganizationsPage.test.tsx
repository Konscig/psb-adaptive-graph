import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { PublicOrganizationsPage } from "../../../src/features/public-organizations/PublicOrganizationsPage";

const organization = {
  organization_id: "public-org-1",
  data_mode: "public" as const,
  inn: "3528139768",
  legal_name: "ООО АЛЬТЕРНАТИВА",
  ogrn: null,
  registry_status: "unknown",
  region: "unknown",
  bank_client_status: "unknown" as const,
  dms_status: "unknown" as const,
  ns_status: "unknown" as const,
};

const detail = {
  ...organization,
  verified_facts: [{
    public_evidence_id: "fact-verified",
    fact_kind: "average_employee_count",
    fact_value: { value: 1, unit: "person" },
    link_status: "verified" as const,
    link_basis: "Точный ИНН",
    exact_excerpt: "<СведССЧР КолРаб=\"1\"/>",
    locator: "XML row 1",
    as_of_date: "2025-12-31",
    reporting_period: "2025",
    observed_at: "2026-11-30T00:00:00Z",
    source_sha256: "a".repeat(64),
    excerpt_sha256: "b".repeat(64),
    usage_note: "Открытые данные",
    source: {
      source_name: "ФНС России",
      canonical_url: "https://www.nalog.gov.ru/opendata/",
      download_url: null,
      usage_note: "Указать источник",
      checked_usage_terms: { checked_on: "2026-11-30", url: "https://www.nalog.gov.ru/terms", summary: "Повторное использование с указанием источника." },
      source_sha256: "a".repeat(64),
    },
  }],
  uncertain_material: [{
    public_evidence_id: "fact-uncertain",
    fact_kind: "possible_name_match",
    fact_value: { candidate_name: "ООО АЛЬТЕРНАТИВА" },
    link_status: "uncertain" as const,
    link_basis: "Одинаковое название, другой ИНН",
    exact_excerpt: "<СведНП НаимОрг=\"ООО АЛЬТЕРНАТИВА\"/>",
    locator: "XML row 2",
    as_of_date: "2025-12-31",
    reporting_period: "2025",
    observed_at: "2026-11-30T00:00:00Z",
    source_sha256: "a".repeat(64),
    excerpt_sha256: "c".repeat(64),
    usage_note: "Не подтверждено",
    source: {
      source_name: "ФНС России",
      canonical_url: "https://www.nalog.gov.ru/opendata/",
      download_url: null,
      usage_note: "Указать источник",
      checked_usage_terms: null,
      source_sha256: "a".repeat(64),
    },
  }],
  gaps: ["bank_client_status", "dms_status", "ns_status"],
};

describe("PublicOrganizationsPage", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL) => {
      const url = String(input);
      const payload = url.endsWith("/api/v1/public-organizations")
        ? { items: [organization], page: 1, limit: 50, total: 1 }
        : url.endsWith("/public-org-1")
          ? detail
          : {};
      return Promise.resolve(new Response(JSON.stringify(payload), { status: 200 }));
    }));
  });

  it("separates verified and uncertain evidence and keeps product statuses unknown", async () => {
    render(<PublicOrganizationsPage demoRole="analysis" />);
    fireEvent.click(await screen.findByRole("button", { name: /ИНН 3528139768/ }));

    expect(await screen.findByText("Среднесписочная численность")).toBeInTheDocument();
    expect(screen.getByText("Неоднозначные сведения")).toBeInTheDocument();
    expect(screen.getByText("Одинаковое название, другой ИНН")).toBeInTheDocument();
    expect(screen.getAllByText("Неизвестно").length).toBeGreaterThanOrEqual(3);
    expect(screen.getByText("<СведССЧР КолРаб=\"1\"/>")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /экспорт|карточка|отправить/i })).not.toBeInTheDocument();

    const uncertainSection = screen.getByRole("heading", { name: "Неоднозначные сведения" }).parentElement;
    expect(uncertainSection).not.toBeNull();
    expect(within(uncertainSection as HTMLElement).getByText("НЕ ПОДТВЕРЖДЕНО")).toBeInTheDocument();
  });

  it("records only safe public mode and organization identifiers", async () => {
    const fetchMock = vi.mocked(fetch);
    render(<PublicOrganizationsPage demoRole="analysis" />);
    fireEvent.click(await screen.findByRole("button", { name: /ИНН 3528139768/ }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    const [url, request] = fetchMock.mock.calls[2];
    expect(String(url)).toBe("/api/v1/events/interactions");
    expect(JSON.parse(String((request as RequestInit).body))).toEqual({
      event_type: "public.organization_opened",
      demo_role: "analysis",
      resource_id: "public-org-1",
      data_mode: "public",
    });
  });
});
