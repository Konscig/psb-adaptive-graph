import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { BundleAnalysisPanel } from "../../../src/features/bundles/BundleAnalysisPanel";

const suppressed = {
  run_id: "run-1",
  run_status: "succeeded",
  snapshot_id: "snap-1",
  snapshot_versions: [{ snapshot_id: "snap-1", snapshot_date: "2026-06-30", version: 1 }],
  applied_filters: {},
  filters_hash: "a".repeat(64),
  result_hash: "b".repeat(64),
  product_pair: ["NBS-DMS", "NBS-NS"],
  joint_count: 4,
  displayed_joint_count: null,
  dms_known_count: 11,
  ns_known_count: 11,
  total_count: 12,
  unknown_counts: { dms: 1, ns: 1 },
  share_of_dms_group: 4 / 11,
  share_of_ns_group: 4 / 11,
  low_n: 5,
  is_suppressed: true,
  reason: "LOW_SAMPLE_SIZE",
  explanation: "Совместный агрегат скрыт.",
  data_mode: "synthetic",
};

describe("BundleAnalysisPanel", () => {
  beforeEach(() => {
    vi.stubGlobal("fetch", vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (init?.method === "POST") return Promise.resolve(new Response(JSON.stringify(suppressed), { status: 201 }));
      return Promise.resolve(new Response(JSON.stringify({ items: [], page: 1, limit: 20, total: 0 }), { status: 200 }));
    }));
  });

  it("defaults low_n to 5 and hides the joint aggregate below the selected threshold", async () => {
    render(<BundleAnalysisPanel snapshotId="snap-1" filters={{}} role="analysis" />);

    expect(screen.getByLabelText(/Порог low_n/)).toHaveValue(5);
    fireEvent.click(screen.getByRole("button", { name: "Рассчитать агрегат" }));

    expect(await screen.findByText("Скрыто: ниже выбранного low_n")).toBeInTheDocument();
    expect(screen.queryByText("4")).not.toBeInTheDocument();
    expect(screen.getAllByText(/неизвестно 1/)).toHaveLength(2);
  });
});
