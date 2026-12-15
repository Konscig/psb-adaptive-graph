export type PublicOrganization = {
  organization_id: string;
  data_mode: "public";
  inn: string;
  legal_name: string;
  ogrn: string | null;
  registry_status: string;
  region: string;
  bank_client_status: "unknown";
  dms_status: "unknown";
  ns_status: "unknown";
};

export type PublicFact = {
  public_evidence_id: string;
  fact_kind: string;
  fact_value: Record<string, unknown>;
  link_status: "verified" | "uncertain";
  link_basis: string | null;
  exact_excerpt: string;
  locator: string | null;
  as_of_date: string | null;
  reporting_period: string | null;
  observed_at: string | null;
  source_sha256: string;
  excerpt_sha256: string;
  usage_note: string | null;
  source: {
    source_name: string;
    canonical_url: string | null;
    download_url: string | null;
    usage_note: string | null;
    checked_usage_terms: { checked_on: string; url: string; summary: string } | null;
    source_sha256: string | null;
  };
};

export type PublicOrganizationDetail = PublicOrganization & {
  verified_facts: PublicFact[];
  uncertain_material: PublicFact[];
  gaps: string[];
};

export type PublicOrganizationPage = {
  items: PublicOrganization[];
  page: number;
  limit: number;
  total: number;
};

export async function loadPublicOrganizations(): Promise<PublicOrganizationPage> {
  const response = await fetch("/api/v1/public-organizations");
  if (!response.ok) throw new Error("Не удалось загрузить локальный список организаций");
  return response.json() as Promise<PublicOrganizationPage>;
}

export async function loadPublicOrganization(organizationId: string): Promise<PublicOrganizationDetail> {
  const response = await fetch(`/api/v1/public-organizations/${encodeURIComponent(organizationId)}`);
  if (!response.ok) throw new Error("Не удалось открыть публичные сведения об организации");
  return response.json() as Promise<PublicOrganizationDetail>;
}
