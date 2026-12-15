import { useEffect, useMemo, useState } from "react";
import {
  fetchSnapshotHistory,
  rollbackSnapshot,
  type Snapshot,
  type SnapshotHistoryNode,
} from "../../api/imports";
import type { DemoRole } from "../coverage/DemoRoleSwitcher";

function formatTimestamp(value: string | null) {
  return value ? new Date(value).toLocaleString("ru-RU") : "не указано";
}

function roleLabel(role: string | null) {
  if (role === "administrator") return "Администратор";
  if (role === "analysis") return "Пользователь анализа";
  return role ?? "не указана";
}

function DiffPopover({ node }: { node: SnapshotHistoryNode }) {
  const { loaded, loaded_field_counts, changed, deleted } = node.diff;
  const hasChanges = loaded.length > 0 || changed.length > 0 || deleted.length > 0;
  return (
    <div className="git-diff-popover" role="tooltip">
      <div className="git-diff-head">
        <span>ID транзакции: <code>{node.transaction_id}</code></span>
        <span>{node.parent_version ? `Родитель: v${node.parent_version}` : "Первичная транзакция"}</span>
      </div>
      {!hasChanges && <p className="git-diff-empty">Отличий от родительской версии нет.</p>}
      {loaded.length > 0 && (
        <section className="git-diff-section is-loaded">
          <h4>Подгружено <span>{node.stats.loaded_clients} компаний</span></h4>
          {loaded_field_counts.length > 0 && (
            <div className="git-diff-chips">
              {loaded_field_counts.map((item) => <span key={item.label}>{item.label} ×{item.count}</span>)}
            </div>
          )}
          <ul className="git-diff-client-list">
            {loaded.map((item) => (
              <li key={item.source_client_id}>
                <strong>{item.client_name}</strong> <small>{item.source_client_id}</small>
                <span>{item.fields.join(", ") || "без заполненных полей"}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {changed.length > 0 && (
        <section className="git-diff-section is-changed">
          <h4>Изменено <span>{changed.length}</span></h4>
          <ul className="git-diff-change-list">
            {changed.map((item, index) => (
              <li key={`${item.source_client_id}-${item.field}-${index}`}>
                <strong>{item.client_name}</strong> <small>{item.source_client_id}</small>
                <span className="git-diff-field">{item.label}:</span>{" "}
                <del>{item.old_value ?? "—"}</del>{" → "}
                <ins>{item.new_value ?? "—"}</ins>
              </li>
            ))}
          </ul>
        </section>
      )}
      {deleted.length > 0 && (
        <section className="git-diff-section is-deleted">
          <h4>Удалено <span>{deleted.length}</span></h4>
          <ul className="git-diff-change-list">
            {deleted.map((item, index) => (
              <li key={`${item.source_client_id}-${item.field}-${index}`}>
                <strong>{item.client_name}</strong> <small>{item.source_client_id}</small>
                <span className="git-diff-field">{item.label}:</span> <del>{item.old_value}</del>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function HistoryBranch({
  node,
  childrenMap,
  selectedSnapshotId,
  role,
  onOpenSnapshot,
  onRequestRollback,
}: {
  node: SnapshotHistoryNode;
  childrenMap: Map<string, SnapshotHistoryNode[]>;
  selectedSnapshotId: string | null;
  role: DemoRole;
  onOpenSnapshot: (snapshotId: string) => void;
  onRequestRollback: (node: SnapshotHistoryNode) => void;
}) {
  const children = childrenMap.get(node.snapshot_id) ?? [];
  const isSelected = node.snapshot_id === selectedSnapshotId;
  return (
    <li className="git-branch">
      <div className={`git-node tx-${node.transaction_type}${isSelected ? " is-selected" : ""}`} tabIndex={0}>
        <div className="git-node-card">
          <div className="git-node-head">
            <span className="git-version">v{node.version}</span>
            <span className={`git-kind kind-${node.transaction_type}`}>{node.transaction_label}</span>
            {node.is_head && <span className="git-head-badge">HEAD</span>}
            {isSelected && <span className="git-selected-badge">Выбранный срез</span>}
            <code className="git-tx-id" title={node.transaction_id}>tx-{node.transaction_id.slice(0, 8)}</code>
            <time>{formatTimestamp(node.confirmed_at)}</time>
          </div>
          <div className="git-node-meta">
            <span>{node.snapshot_date} · {node.profile_count} компаний</span>
            {node.source_filename && <span>Файл: {node.source_filename}</span>}
            {node.rollback_target_version != null && <span>Возврат к версии v{node.rollback_target_version}</span>}
            <span>Роль: {roleLabel(node.confirmed_by_demo_role)}</span>
          </div>
          <div className="git-node-stats">
            {node.stats.loaded_clients > 0 && <span className="git-stat is-loaded">+{node.stats.loaded_clients} загружено</span>}
            {node.stats.changed_fields > 0 && <span className="git-stat is-changed">~{node.stats.changed_fields} изменено</span>}
            {node.stats.deleted_fields > 0 && <span className="git-stat is-deleted">−{node.stats.deleted_fields} удалено</span>}
            {node.stats.loaded_clients === 0 && node.stats.changed_fields === 0 && node.stats.deleted_fields === 0 && (
              <span className="git-stat is-neutral">без изменений</span>
            )}
          </div>
          <div className="git-node-actions">
            <button type="button" className="button button-quiet git-open-btn" onClick={() => onOpenSnapshot(node.snapshot_id)}>
              Открыть в портфеле
            </button>
            {role === "administrator" && !node.is_head && (
              <button type="button" className="button button-secondary git-rollback-btn" onClick={() => onRequestRollback(node)}>
                Откатить к v{node.version}
              </button>
            )}
          </div>
        </div>
        <DiffPopover node={node} />
      </div>
      {children.length > 0 && (
        <ul className="git-tree-children">
          {children.map((child) => (
            <HistoryBranch
              key={child.snapshot_id}
              node={child}
              childrenMap={childrenMap}
              selectedSnapshotId={selectedSnapshotId}
              role={role}
              onOpenSnapshot={onOpenSnapshot}
              onRequestRollback={onRequestRollback}
            />
          ))}
        </ul>
      )}
    </li>
  );
}

export function VersionHistoryTree({
  role,
  selectedSnapshotId,
  refreshKey = 0,
  onSnapshotCreated,
  onOpenSnapshot,
}: {
  role: DemoRole;
  selectedSnapshotId: string | null;
  refreshKey?: number;
  onSnapshotCreated?: (snapshot: Snapshot) => void;
  onOpenSnapshot?: (snapshotId: string) => void;
}) {
  const [items, setItems] = useState<SnapshotHistoryNode[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [rollbackTarget, setRollbackTarget] = useState<SnapshotHistoryNode | null>(null);
  const [rollbackBusy, setRollbackBusy] = useState(false);
  const [rollbackError, setRollbackError] = useState("");
  const [localRefresh, setLocalRefresh] = useState(0);

  async function loadHistory() {
    setLoading(true);
    setError("");
    try {
      const response = await fetchSnapshotHistory();
      setItems(response.items);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось загрузить историю транзакций");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadHistory();
  }, [refreshKey, localRefresh]);

  const groups = useMemo(() => {
    const byDate = new Map<string, SnapshotHistoryNode[]>();
    items.forEach((item) => {
      if (!byDate.has(item.snapshot_date)) byDate.set(item.snapshot_date, []);
      byDate.get(item.snapshot_date)!.push(item);
    });
    return [...byDate.entries()]
      .sort(([left], [right]) => right.localeCompare(left))
      .map(([date, nodes]) => {
        const ids = new Set(nodes.map((node) => node.snapshot_id));
        const byId = new Map(nodes.map((node) => [node.snapshot_id, node]));
        const childrenMap = new Map<string, SnapshotHistoryNode[]>();
        const roots: SnapshotHistoryNode[] = [];
        for (const node of nodes) {
          if (node.parent_snapshot_id && ids.has(node.parent_snapshot_id)) {
            const siblings = childrenMap.get(node.parent_snapshot_id) ?? [];
            siblings.push(node);
            childrenMap.set(node.parent_snapshot_id, siblings);
          } else {
            roots.push(node);
          }
        }
        const sortNodes = (list: SnapshotHistoryNode[]) => list.sort((left, right) => right.version - left.version);
        sortNodes(roots);
        childrenMap.forEach(sortNodes);
        const head = nodes.find((node) => node.is_head) ?? [...nodes].sort((left, right) => right.version - left.version)[0];
        return { date, nodes, roots, childrenMap, byId, head };
      });
  }, [items]);

  function requestRollback(node: SnapshotHistoryNode) {
    setRollbackError("");
    setRollbackTarget(node);
  }

  async function confirmRollback() {
    if (!rollbackTarget) return;
    const group = groups.find((entry) => entry.date === rollbackTarget.snapshot_date);
    const head = group?.head;
    if (!head) return;
    setRollbackBusy(true);
    setRollbackError("");
    try {
      const created = await rollbackSnapshot({
        targetSnapshotId: rollbackTarget.snapshot_id,
        expectedHeadVersion: head.version,
      });
      setMessage(`Откат выполнен: создана версия v${created.version} от ${created.snapshot_date}. Предыдущая версия v${head.version} сохранена в истории.`);
      setRollbackTarget(null);
      onSnapshotCreated?.(created);
      setLocalRefresh((value) => value + 1);
    } catch (reason) {
      setRollbackError(reason instanceof Error ? reason.message : "Не удалось выполнить откат");
    } finally {
      setRollbackBusy(false);
    }
  }

  const rollbackHead = rollbackTarget
    ? groups.find((entry) => entry.date === rollbackTarget.snapshot_date)?.head
    : null;

  return (
    <section className="workspace-card version-history-card" aria-labelledby="snapshot-history-title">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Git-flow · транзакции базы данных</p>
          <h2 id="snapshot-history-title">История версий и транзакций</h2>
        </div>
        <button className="button button-quiet" type="button" onClick={() => setLocalRefresh((value) => value + 1)} disabled={loading}>
          Обновить историю
        </button>
      </div>
      <p className="field-hint">
        Каждый импорт, изменение данных из карточки, delta-обновление и откат — отдельная транзакция с ID.
        Наведите курсор на транзакцию, чтобы увидеть, какие данные подгружены, изменены или удалены.
      </p>
      <p className={`history-role-note${role === "administrator" ? " is-admin" : ""}`}>
        {role === "administrator"
          ? "Вы администратор: можно открыть любой срез и откатить текущую ветку к выбранной версии (откат создаёт новую транзакцию и сохраняет историю)."
          : "Просмотр истории доступен всем ролям в режиме чтения. Изменение данных и откат версий доступны только администратору."}
      </p>
      {error && <p role="alert" className="notice notice-error">{error}</p>}
      {message && <p role="status" className="notice notice-success">{message}</p>}
      {loading && items.length === 0 ? <p className="field-hint">Загружаю дерево транзакций…</p> : null}
      {!loading && groups.length === 0 ? <p className="empty-state">Транзакций пока нет.</p> : null}

      {groups.map((group) => (
        <section key={group.date} className="git-date-group" aria-label={`Срез от ${group.date}`}>
          <header className="git-date-head">
            <div>
              <span className="eyebrow">Срез данных</span>
              <h3>{group.date}</h3>
            </div>
            <div className="git-date-meta">
              <span>{group.nodes.length} транзакций</span>
              {group.head && <span>Текущая версия: v{group.head.version} · tx-{group.head.transaction_id.slice(0, 8)}</span>}
            </div>
          </header>
          <ul className="git-tree">
            {group.roots.map((root) => (
              <HistoryBranch
                key={root.snapshot_id}
                node={root}
                childrenMap={group.childrenMap}
                selectedSnapshotId={selectedSnapshotId}
                role={role}
                onOpenSnapshot={(snapshotId) => onOpenSnapshot?.(snapshotId)}
                onRequestRollback={requestRollback}
              />
            ))}
          </ul>
        </section>
      ))}

      {rollbackTarget && rollbackHead && (
        <div className="git-modal-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget && !rollbackBusy) setRollbackTarget(null); }}>
          <section className="git-modal" role="dialog" aria-modal="true" aria-labelledby="git-rollback-title">
            <header>
              <div>
                <p className="eyebrow">Транзакция отката</p>
                <h3 id="git-rollback-title">Откатить {rollbackTarget.snapshot_date} к версии v{rollbackTarget.version}?</h3>
              </div>
              <button type="button" className="git-modal-close" onClick={() => setRollbackTarget(null)} disabled={rollbackBusy} aria-label="Закрыть окно отката">×</button>
            </header>
            <p>
              Будет создана новая версия <strong>v{rollbackHead.version + 1}</strong> с данными из
              <strong> v{rollbackTarget.version}</strong> (tx-{rollbackTarget.transaction_id.slice(0, 8)}).
              Текущая версия v{rollbackHead.version} и вся предыдущая история сохранятся.
            </p>
            <div className="git-modal-diff-summary">
              <span>Будет восстановлено/изменено полей: {rollbackTarget.diff.changed.length + rollbackTarget.diff.deleted.length + rollbackTarget.diff.loaded.length}</span>
            </div>
            {rollbackError && <p role="alert" className="notice notice-error">{rollbackError}</p>}
            <footer>
              <button type="button" className="button button-secondary" onClick={() => setRollbackTarget(null)} disabled={rollbackBusy}>Отмена</button>
              <button type="button" className="button button-primary" onClick={() => void confirmRollback()} disabled={rollbackBusy}>
                {rollbackBusy ? "Откатываю…" : `Откатить к v${rollbackTarget.version}`}
              </button>
            </footer>
          </section>
        </div>
      )}
    </section>
  );
}
