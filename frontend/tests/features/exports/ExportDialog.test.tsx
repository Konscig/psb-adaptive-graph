import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { ExportDialog } from "../../../src/features/exports/ExportDialog";

describe("ExportDialog", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(JSON.stringify({ items: [], page: 1, limit: 20, total: 0 }), { status: 200 }))));
    vi.stubGlobal("URL", { ...URL, createObjectURL: vi.fn(() => "blob:export"), revokeObjectURL: vi.fn() });
  });

  it("offers filter based report formats and a separate graph export", async () => {
    render(<ExportDialog snapshotId="snap-1" filters={{}} filtersHash={"a".repeat(64)} groupBy="region" role="analysis" />);

    expect(screen.getByRole("button", { name: /Excel.*Сводка и полная таблица/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("Без дополнительных фильтров")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /PPTX.*Слайд для презентации/ }));
    expect(screen.getByRole("button", { name: /PPTX.*Слайд для презентации/ })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: /Excel.*Сводка и полная таблица/ }));
    expect(screen.getByRole("button", { name: /Excel.*Сводка и полная таблица/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /Скачать отчёт Excel/ })).toBeEnabled();
    fireEvent.click(screen.getByText("Скачать только граф"));
    expect(screen.getByLabelText("Формат графа")).toHaveValue("png");
    expect(screen.getByText(/срез snap-1/i)).toBeInTheDocument();
  });
});
