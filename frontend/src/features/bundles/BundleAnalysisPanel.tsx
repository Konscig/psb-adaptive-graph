import { useEffect, useState } from "react";
import { createBundleAnalysis, fetchBundleHistory, type BundleResult } from "../../api/bundles";
import type { DemoRole } from "../coverage/DemoRoleSwitcher";

function formatShare(value: number | null) {
  return value === null ? "Доля не рассчитывается: нет известных состояний" : `${(value * 100).toFixed(1).replace(".", ",")}%`;
}

function HistoryItem({ item }: { item: BundleResult }) {
  const date = item.snapshot_versions[0]?.snapshot_date ?? "срез";
  return (
    <li>
      <span>{date} · low_n {item.low_n}</span>
      <strong>{item.is_suppressed ? "Совместный агрегат скрыт" : `Совместных клиентов: ${item.displayed_joint_count}`}</strong>
    </li>
  );
}

export function BundleAnalysisPanel({
  snapshotId,
  filters,
  role,
  onRunCreated,
}: {
  snapshotId: string;
  filters: Record<string, unknown>;
  role: DemoRole;
  onRunCreated?: (result: BundleResult) => void;
}) {
  const [lowN, setLowN] = useState(5);
  const [result, setResult] = useState<BundleResult | null>(null);
  const [history, setHistory] = useState<BundleResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setResult(null);
    setLowN(5);
    if (!snapshotId) return;
    void fetchBundleHistory(snapshotId)
      .then((response) => setHistory(response.items))
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Не удалось загрузить историю"));
  }, [snapshotId, filters]);

  async function runAnalysis(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!Number.isInteger(lowN) || lowN < 1) return;
    setLoading(true);
    setError("");
    try {
      const response = await createBundleAnalysis(snapshotId, filters, lowN, role);
      setResult(response);
      setHistory((current) => [response, ...current.filter((item) => item.run_id !== response.run_id)]);
      onRunCreated?.(response);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось выполнить анализ ДМС + НС");
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="workspace-card bundle-analysis-panel" aria-labelledby="bundle-analysis-title">
      <div className="section-heading">
        <div><p className="eyebrow">Только синтетические данные · агрегат по выборке</p><h2 id="bundle-analysis-title">Связка ДМС + НС</h2></div>
        <span className="data-badge">SYNTHETIC</span>
      </div>
      <p className="field-hint">Это описательная встречаемость в текущей выборке, без клиентских карточек и персональных предложений.</p>
      <form className="bundle-controls" onSubmit={(event) => void runAnalysis(event)}>
        <label className="field" htmlFor="bundle-low-n"><span>Порог low_n (начальное значение — 5)</span><input id="bundle-low-n" type="number" min="1" step="1" value={lowN} onChange={(event) => setLowN(Number(event.currentTarget.value))} required /></label>
        <button className="button button-primary" type="submit" disabled={loading || !snapshotId || lowN < 1 || !Number.isInteger(lowN)}>{loading ? "Считаю…" : "Рассчитать агрегат"}</button>
      </form>
      {error && <p role="alert" className="notice notice-error">{error}</p>}
      {result && (
        <article className="bundle-result" aria-labelledby="bundle-result-title">
          <h3 id="bundle-result-title">Результат по {result.snapshot_versions[0]?.snapshot_date}, low_n {result.low_n}</h3>
          <dl className="card-facts-grid">
            <div><dt>Размер выборки</dt><dd>{result.total_count}</dd></div>
            <div><dt>Известное состояние ДМС</dt><dd>{result.dms_known_count} · неизвестно {result.unknown_counts.dms}</dd></div>
            <div><dt>Известное состояние НС</dt><dd>{result.ns_known_count} · неизвестно {result.unknown_counts.ns}</dd></div>
            {result.is_suppressed ? (
              <div className="bundle-suppressed"><dt>Совместное наличие ДМС + НС</dt><dd>Скрыто: ниже выбранного low_n</dd></div>
            ) : (
              <div><dt>Совместных клиентов</dt><dd>{result.displayed_joint_count}</dd></div>
            )}
            <div><dt>Доля среди известных по ДМС</dt><dd>{result.is_suppressed ? "Скрыта до достижения low_n" : formatShare(result.share_of_dms_group)}</dd></div>
            <div><dt>Доля среди известных по НС</dt><dd>{result.is_suppressed ? "Скрыта до достижения low_n" : formatShare(result.share_of_ns_group)}</dd></div>
          </dl>
          <p role="status" className="field-hint">{result.explanation}</p>
        </article>
      )}
      <section className="bundle-history" aria-labelledby="bundle-history-title">
        <h3 id="bundle-history-title">История расчётов</h3>
        {history.length ? <ul>{history.map((item) => <HistoryItem key={item.run_id} item={item} />)}</ul> : <p className="field-hint">Для выбранного среза расчётов пока нет.</p>}
      </section>
    </section>
  );
}
