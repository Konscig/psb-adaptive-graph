import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ExportDialog } from "../../../src/features/exports/ExportDialog";

describe("ExportDialog", () => {
  afterEach(cleanup);

  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(JSON.stringify({ items: [], page: 1, limit: 20, total: 0 }), { status: 200 }))));
    vi.stubGlobal("URL", { ...URL, createObjectURL: vi.fn(() => "blob:export"), revokeObjectURL: vi.fn() });
  });

  it("offers filter based report formats and a separate graph export", async () => {
    render(<ExportDialog snapshotId="snap-1" filters={{}} filtersHash={"a".repeat(64)} groupBy="region" role="analysis" />);

    expect(screen.getByRole("button", { name: /Excel.*Книга с фильтруемыми таблицами/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("Без дополнительных фильтров")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Экспертная матрица значимости/)).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: /PPTX.*Презентация с выводами и графиками/ }));
    expect(screen.getByRole("button", { name: /PPTX.*Презентация с выводами и графиками/ })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: /Excel.*Книга с фильтруемыми таблицами/ }));
    expect(screen.getByRole("button", { name: /Excel.*Книга с фильтруемыми таблицами/ })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /Скачать отчёт Excel/ })).toBeEnabled();
    expect(screen.getByLabelText(/^Пересечения продуктов/)).toBeDisabled();
    fireEvent.click(screen.getByText("Скачать только граф"));
    expect(screen.getByLabelText("Формат графа")).toHaveValue("png");
    expect(screen.getByText(/срез snap-1/i)).toBeInTheDocument();
  });

  it("offers a detailed preset when multiple products are selected", () => {
    render(<ExportDialog snapshotId="snap-1" filters={{ product_codes: ["NBS-DMS", "NBS-NS"] }} filtersHash={"a".repeat(64)} groupBy="region" role="analysis" />);

    fireEvent.click(screen.getByRole("button", { name: "Обзор + таблицы" }));

    expect(screen.getByLabelText(/^Матрица статусов/)).toBeChecked();
    expect(screen.getByLabelText(/^Пересечения продуктов/)).toBeChecked();
  });
});
