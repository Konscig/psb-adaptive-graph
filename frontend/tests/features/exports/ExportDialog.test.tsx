import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { ExportDialog } from "../../../src/features/exports/ExportDialog";

describe("ExportDialog", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(JSON.stringify({ items: [], page: 1, limit: 20, total: 0 }), { status: 200 }))));
    vi.stubGlobal("URL", { ...URL, createObjectURL: vi.fn(() => "blob:export"), revokeObjectURL: vi.fn() });
  });

  it("lets a user choose graph format and fields before exporting the current snapshot", async () => {
    render(<ExportDialog snapshotId="snap-1" filters={{}} filtersHash={"a".repeat(64)} groupBy="region" role="analysis" />);

    expect(screen.getByLabelText("SVG")).toBeChecked();
    expect(screen.getByLabelText("Группа")).toBeChecked();
    fireEvent.click(screen.getByLabelText("Неизвестно"));
    expect(screen.getByLabelText("Неизвестно")).not.toBeChecked();
    expect(screen.getByText(/срез snap-1/i)).toBeInTheDocument();
  });
});
