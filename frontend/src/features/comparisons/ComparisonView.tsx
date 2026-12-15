import { useEffect, useMemo, useState } from "react";
import { createComparison, type ComparisonResult } from "../../api/comparisons";
import { fetchSnapshotFacets, type SnapshotFacets } from "../../api/coverage";
import { listSnapshots, type Snapshot } from "../../api/imports";
import type { DemoRole } from "../coverage/DemoRoleSwitcher";

const EMPTY_FACETS: SnapshotFacets = {
  region: [],
  regional_centers: [],
  segment: [],
  city: [],
  activity_type: [],
  context_products: [],
  products: [],
};

function describeState(state: string) {
  return ({
    present: "Есть",
    absent: "Не подключён",
    disconnected: "Отключён",
    unknown: "Статус не указан",
  } as Record<string, string>)[state] ?? state;
}

function snapshotLabel(snapshot: Snapshot) {
  return `${snapshot.snapshot_date} · версия ${snapshot.version}`;
}

export function ComparisonView({ role = "analysis" }: { role?: DemoRole }) {
  const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
  const [leftSnapshotId, setLeftSnapshotId] = useState("");
  const [rightSnapshotId, setRightSnapshotId] = useState("");
  const [leftFacets, setLeftFacets] = useState<SnapshotFacets>(EMPTY_FACETS);
  const [rightFacets, setRightFacets] = useState<SnapshotFacets>(EMPTY_FACETS);
  const [region, setRegion] = useState("");
  const [segment, setSegment] = useState("");
  const [matchUnknown, setMatchUnknown] = useState(false);
  const [result, setResult] = useState<ComparisonResult | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    void listSnapshots(false)
      .then((response) => {
        if (!active) return;
        const ordered = [...response.items].sort((a, b) =>
          b.snapshot_date.localeCompare(a.snapshot_date) || b.version - a.version,
        );
        setSnapshots(ordered);
        if (ordered.length >= 2) {
          setRightSnapshotId((current) => current || ordered[0].snapshot_id);
          setLeftSnapshotId((current) => current || ordered[1].snapshot_id);
        } else if (ordered.length === 1) {
          setRightSnapshotId((current) => current || ordered[0].snapshot_id);
        }
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить срезы");
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!leftSnapshotId || !rightSnapshotId) return;
    let active = true;
    void Promise.all([fetchSnapshotFacets(leftSnapshotId), fetchSnapshotFacets(rightSnapshotId)])
      .then(([left, right]) => {
        if (active) {
          setLeftFacets(left.facets);
          setRightFacets(right.facets);
        }
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить фильтры срезов");
      });
    return () => { active = false; };
  }, [leftSnapshotId, rightSnapshotId]);

  const leftSnapshot = snapshots.find((snapshot) => snapshot.snapshot_id === leftSnapshotId) ?? null;
  const rightSnapshot = snapshots.find((snapshot) => snapshot.snapshot_id === rightSnapshotId) ?? null;
  const regions = useMemo(() => [...new Set([
    ...(leftFacets.regional_centers.length ? leftFacets.regional_centers : leftFacets.region),
    ...(rightFacets.regional_centers.length ? rightFacets.regional_centers : rightFacets.region),
  ])].sort(), [leftFacets, rightFacets]);
  const segments = useMemo(() => [...new Set([...leftFacets.segment, ...rightFacets.segment])].sort(), [leftFacets, rightFacets]);

  async function runComparison() {
    if (!leftSnapshotId || !rightSnapshotId || leftSnapshotId === rightSnapshotId) return;
    setRunning(true);
    setError("");
    setResult(null);
    try {
      const filters = {
        match_unknown_attributes: matchUnknown,
        ...(region ? { regional_centers: [region] } : {}),
        ...(segment ? { segments: [segment] } : {}),
      };
      setResult(await createComparison({
        leftSnapshotId,
        rightSnapshotId,
        filters,
        demoRole: role,
      }));
    } catch (reason: unknown) {
      setError(reason instanceof Error ? reason.message : "Не удалось сравнить срезы");
    } finally {
      setRunning(false);
    }
  }

  const changes = result?.changes;

  return (
    <section className="workspace-card comparison-view" aria-labelledby="comparison-title">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Синтетические данные · {role === "administrator" ? "администратор" : "пользователь анализа"}</p>
          <h2 id="comparison-title">Сравнение срезов</h2>
        </div>
        <span className="data-badge">ОПИСАТЕЛЬНОЕ СРАВНЕНИЕ</span>
      </div>

      {loading ? <p className="field-hint" role="status">Загружаю сохранённые срезы…</p> : null}
      {!loading && snapshots.length < 2 ? (
        <p className="empty-state">Для сравнения нужны два сохранённых среза или две версии.</p>
      ) : null}

      {snapshots.length >= 2 && (
        <>
          <div className="comparison-controls">
            <label className="field" htmlFor="comparison-left-snapshot">
              <span>Исходный срез</span>
              <select id="comparison-left-snapshot" value={leftSnapshotId} onChange={(event) => { setLeftSnapshotId(event.currentTarget.value); setResult(null); }}>
                {snapshots.map((snapshot) => <option key={snapshot.snapshot_id} value={snapshot.snapshot_id}>{snapshotLabel(snapshot)}</option>)}
              </select>
            </label>
            <label className="field" htmlFor="comparison-right-snapshot">
              <span>Срез для сравнения</span>
              <select id="comparison-right-snapshot" value={rightSnapshotId} onChange={(event) => { setRightSnapshotId(event.currentTarget.value); setResult(null); }}>
                {snapshots.map((snapshot) => <option key={snapshot.snapshot_id} value={snapshot.snapshot_id}>{snapshotLabel(snapshot)}</option>)}
              </select>
            </label>
            <label className="field" htmlFor="comparison-region">
              <span>Регион</span>
              <select id="comparison-region" value={region} onChange={(event) => { setRegion(event.currentTarget.value); setResult(null); }}>
                <option value="">Все регионы</option>
                {regions.map((value) => <option key={value} value={value}>{value}</option>)}
              </select>
            </label>
            <label className="field" htmlFor="comparison-segment">
              <span>Сегмент</span>
              <select id="comparison-segment" value={segment} onChange={(event) => { setSegment(event.currentTarget.value); setResult(null); }}>
                <option value="">Все сегменты</option>
                {segments.map((value) => <option key={value} value={value}>{value}</option>)}
              </select>
            </label>
          </div>
          <div className="comparison-options">
            <label className="checkbox-row">
              <input type="checkbox" checked={matchUnknown} onChange={(event) => { setMatchUnknown(event.currentTarget.checked); setResult(null); }} />
              <span>Включать клиентов с неизвестными значениями фильтруемых атрибутов</span>
            </label>
            <button
              type="button"
              className="button button-primary"
              onClick={() => void runComparison()}
              disabled={running || !leftSnapshotId || !rightSnapshotId || leftSnapshotId === rightSnapshotId}
            >
              {running ? "Сравниваю…" : "Сравнить срезы"}
            </button>
            {leftSnapshot && rightSnapshot && leftSnapshotId === rightSnapshotId && (
              <span className="field-hint">Выберите разные даты или версии.</span>
            )}
          </div>
          {leftSnapshot && rightSnapshot && (
            <p className="field-hint comparison-selected">
              Сравниваются {snapshotLabel(leftSnapshot)} и {snapshotLabel(rightSnapshot)}.
            </p>
          )}
        </>
      )}

      {error && <p className="notice notice-error" role="alert">{error}</p>}
      {changes && result && (
        <div className="comparison-result" aria-live="polite">
          <p className="comparison-note">Изменения состава данных отделены от движения клиентов между фильтрами и от изменения состояния ДМС.</p>
          <div className="comparison-breakdown">
            <section>
              <h3>Появились в данных</h3>
              <strong>{changes.snapshot_membership.added_count}</strong>
              <ClientList values={changes.snapshot_membership.added_clients} empty="Новых клиентов нет." />
            </section>
            <section>
              <h3>Исчезли из данных</h3>
              <strong>{changes.snapshot_membership.removed_count}</strong>
              <ClientList values={changes.snapshot_membership.removed_clients} empty="Удалённых клиентов нет." />
            </section>
            <section>
              <h3>Вошли в фильтр</h3>
              <strong>{changes.filter_membership.entered_count}</strong>
              <ClientList values={changes.filter_membership.entered_clients} empty="Вошедших клиентов нет." />
            </section>
            <section>
              <h3>Вышли из фильтра</h3>
              <strong>{changes.filter_membership.exited_count}</strong>
              <ClientList values={changes.filter_membership.exited_clients} empty="Вышедших клиентов нет." />
            </section>
          </div>
          <section className="comparison-state-changes">
            <h3>Состояние ДМС у клиентов, попавших в оба фильтра</h3>
            <p>Изменилось: {changes.dms_state.changed_count} · неизвестно → известно: {changes.dms_state.unknown_to_known_count} · известно → неизвестно: {changes.dms_state.known_to_unknown_count}</p>
            {changes.dms_state.changed_clients.length === 0 ? (
              <p className="empty-state">Изменений состояния ДМС нет.</p>
            ) : (
              <ul>
                {changes.dms_state.changed_clients.map((item) => (
                  <li key={item.source_client_id}>
                    <strong>{item.source_client_id}</strong>: {describeState(item.from_state)} → {describeState(item.to_state)}
                  </li>
                ))}
              </ul>
            )}
          </section>
          <dl className="comparison-metadata">
            <div><dt>Фильтры</dt><dd>{JSON.stringify(result.applied_filters)}</dd></div>
            <div><dt>Хеш фильтров</dt><dd>{result.filters_hash}</dd></div>
            <div><dt>Запуск</dt><dd>{result.run_id}</dd></div>
          </dl>
        </div>
      )}
    </section>
  );
}

function ClientList({ values, empty }: { values: string[]; empty: string }) {
  return values.length === 0 ? <p className="empty-state">{empty}</p> : <ul>{values.map((value) => <li key={value}>{value}</li>)}</ul>;
}
