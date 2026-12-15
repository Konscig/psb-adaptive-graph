import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { AIResult } from "../../../src/features/evidence-cards/AIResult";

describe("AIResult", () => {
  it("keeps experimental extraction distinct from verified facts", () => {
    render(<AIResult result={{
      kind: "employee_count",
      value: 125,
      model_version: "qwen3:4b@sha256:abc",
      exact_excerpt: "125 сотрудников",
      evidence_status: "ai_unverified",
    }} />);

    expect(screen.getByRole("region", { name: "Экспериментальный результат ИИ" })).toBeInTheDocument();
    expect(screen.getByText(/не проверенный факт/)).toBeInTheDocument();
    expect(screen.getByText("125 сотрудников")).toBeInTheDocument();
    expect(screen.getByText(/qwen3:4b@sha256:abc/)).toBeInTheDocument();
    expect(screen.getByText(/не является рекомендацией/)).toBeInTheDocument();
  });

  it("shows nothing unless the API provides an approved gated result", () => {
    const { container } = render(<AIResult result={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
