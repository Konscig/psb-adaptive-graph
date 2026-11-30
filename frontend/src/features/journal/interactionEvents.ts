import type { DemoRole } from "../coverage/DemoRoleSwitcher";

type InteractionType =
  | "ui.role_changed"
  | "ui.snapshot_selected"
  | "ui.filters_changed"
  | "cards.opened"
  | "ui.mode_selected"
  | "public.mode_selected"
  | "public.organization_opened";

type Interaction = {
  demoRole: DemoRole;
  snapshotId?: string;
  snapshotVersion?: number;
  filtersHash?: string;
  resourceId?: string;
  dataMode?: "synthetic" | "public";
};

/** Send safe UI metadata only. Values entered into search and filters are never sent. */
export function recordInteraction(eventType: InteractionType, interaction: Interaction): void {
  const body = {
    event_type: eventType,
    demo_role: interaction.demoRole,
    ...(interaction.snapshotId ? { snapshot_id: interaction.snapshotId } : {}),
    ...(interaction.snapshotVersion ? { snapshot_version: interaction.snapshotVersion } : {}),
    ...(interaction.filtersHash ? { filters_hash: interaction.filtersHash } : {}),
    ...(interaction.resourceId ? { resource_id: interaction.resourceId } : {}),
    data_mode: interaction.dataMode ?? "synthetic",
  };
  void fetch("/api/v1/events/interactions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    keepalive: true,
  }).catch(() => undefined);
}
