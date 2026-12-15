import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { VersionHistoryTree } from "../../../src/features/history/VersionHistoryTree";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const root = {
  snapshot_id: "11111111-1111-1111-1111-111111111111",
  transaction_id: "11111111-1111-1111-1111-111111111111",
  snapshot_date: "2026-12-01",
  version: 1,
  parent_snapshot_id: null,
  parent_version: null,
  source_kind: "confirmed_upload",
  transaction_type: "confirmed_upload",
  transaction_label: "Импорт файла",
  source_filename: "portfolio.csv",
  confirmed_by_demo_role: "administrator",
  confirmed_at: "2026-12-01T10:00:00+00:00",
  is_head: false,
  is_root: true,
  profile_count: 2,
  stats: { loaded_clients: 2, changed_fields: 0, deleted_fields: 0, profiles: 2 },
  diff: {
    loaded: [{ source_client_id: "DEMO-001", client_name: "ООО Первый", fields: ["Название организации", "ИНН"] }],
    loaded_field_counts: [{ label: "Название организации", count: 2 }, { label: "ИНН", count: 2 }],
    changed: [],
    deleted: [],
  },
  rollback_target_snapshot_id: null,
  rollback_target_version: null,
};

const child = {
  ...root,
  snapshot_id: "22222222-2222-2222-2222-222222222222",
  transaction_id: "22222222-2222-2222-2222-222222222222",
  version: 2,
  parent_snapshot_id: root.snapshot_id,
  parent_version: 1,
  source_kind: "correction_batch",
  transaction_type: "card_edit",
  transaction_label: "Изменение из карточки",
  is_head: true,
  is_root: false,
  stats: { loaded_clients: 0, changed_fields: 1, deleted_fields: 1, profiles: 2 },
  diff: {
    loaded: [],
    loaded_field_counts: [],
    changed: [{ source_client_id: "DEMO-001", client_name: "ООО Первый", field: "region", label: "Региональный центр", old_value: "Северный", new_value: "Приволжский" }],
    deleted: [{ source_client_id: "DEMO-001", client_name: "ООО Первый", field: "note", label: "Заметка менеджера", old_value: "Старая заметка" }],
  },
};

function stubHistory(extra?: (url: string, init?: RequestInit) => Response | undefined) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const custom = extra?.(url, init);
    if (custom) return custom;
    if (url === "/api/v1/snapshots/history") return Response.json({ items: [child, root], total: 2 });
    return Response.json({});
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

it("renders transaction tree with hover details and read-only access for analysis role", async () => {
  stubHistory();
  render(<VersionHistoryTree role="analysis" selectedSnapshotId={child.snapshot_id} />);
  await screen.findByText("tx-22222222");
  expect(screen.getByText("tx-11111111")).toBeInTheDocument();
  expect(screen.getByText("Изменение из карточки")).toBeInTheDocument();
  expect(screen.getByText("Подгружено")).toBeInTheDocument();
  expect(screen.getByText("Изменено")).toBeInTheDocument();
  expect(screen.getByText("Удалено")).toBeInTheDocument();
  expect(screen.getByText("Северный")).toBeInTheDocument();
  expect(screen.getByText("Приволжский")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Откатить к v/ })).not.toBeInTheDocument();
  expect(screen.getByText(/Просмотр истории доступен всем ролям/)).toBeInTheDocument();
});

it("lets administrator roll back to an older version", async () => {
  const fetchMock = stubHistory((url, init) => {
    if (url.includes("/rollback") && init?.method === "POST") {
      return Response.json({ snapshot_id: "33333333-3333-3333-3333-333333333333", snapshot_date: "2026-12-01", version: 3 });
    }
    return undefined;
  });
  const onCreated = vi.fn();
  render(<VersionHistoryTree role="administrator" selectedSnapshotId={child.snapshot_id} onSnapshotCreated={onCreated} />);
  await screen.findByText("tx-22222222");
  const rollbackButton = screen.getByRole("button", { name: "Откатить к v1" });
  fireEvent.click(rollbackButton);
  const dialog = screen.getByRole("dialog");
  expect(dialog).toBeInTheDocument();
  expect(screen.getByText(/Будет создана новая версия/i)).toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "Откатить к v1", exact: true }));
  await waitFor(() => expect(onCreated).toHaveBeenCalled());
  const rollbackCall = fetchMock.mock.calls.find(([url]) => String(url).includes("/rollback"));
  expect(rollbackCall).toBeTruthy();
  const body = JSON.parse(String(rollbackCall?.[1]?.body));
  expect(body).toEqual({ expected_head_version: 2, demo_role: "administrator" });
});
