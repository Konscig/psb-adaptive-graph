export type AIResultValue = {
  kind: string;
  value: string | number;
  model_version: string;
  exact_excerpt: string;
  evidence_status: "ai_unverified";
};

export function AIResult({ result }: { result: AIResultValue | null | undefined }) {
  if (!result) return null;

  return (
    <section className="ai-result" aria-label="Экспериментальный результат ИИ">
      <p className="eyebrow">Результат ИИ · не проверенный факт</p>
      <h4>{result.kind}: {result.value}</h4>
      <blockquote>{result.exact_excerpt}</blockquote>
      <p className="field-hint">
        Модель {result.model_version}. Цитата из синтетической заметки; проверьте вручную.
        Результат отделён от проверенных фактов и не является рекомендацией.
      </p>
    </section>
  );
}
