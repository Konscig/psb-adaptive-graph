import { useState } from "react";
import { ImportWorkflow } from "./features/import/ImportWorkflow";
import { SnapshotRevisionPanel } from "./features/import/SnapshotRevisionPanel";
import { CoverageDashboard } from "./features/coverage/CoverageDashboard";
import { DemoRoleSwitcher, type DemoRole } from "./features/coverage/DemoRoleSwitcher";
import { JournalView } from "./features/journal/JournalView";
import { recordInteraction } from "./features/journal/interactionEvents";
import { ComparisonView } from "./features/comparisons/ComparisonView";

export default function App() {
  const [role, setRole] = useState<DemoRole>("analysis");
  const [showJournal, setShowJournal] = useState(false);

  function changeRole(nextRole: DemoRole) {
    setRole(nextRole);
    recordInteraction("ui.role_changed", { demoRole: nextRole });
  }

  return (
    <main className="app-shell">
      <header className="app-header">
        <p className="eyebrow">Локальная демонстрация · синтетический режим</p>
        <h1>Анализ наполненности ДМС</h1>
        <p className="lead">
          Подготовьте версию синтетического портфеля, проверьте её и сохраните
          пакет корректировок без изменения исходных данных.
        </p>
      </header>
      <div className="workspace-stack">
        <DemoRoleSwitcher role={role} onChange={changeRole} />
        <button type="button" className="button button-secondary journal-toggle" aria-expanded={showJournal} onClick={() => setShowJournal((current) => !current)}>
          Журнал событий
        </button>
        {showJournal && <JournalView />}
        <CoverageDashboard role={role} />
        <ComparisonView role={role} />
        {role === "administrator" && (
          <>
            <ImportWorkflow />
            <SnapshotRevisionPanel />
          </>
        )}
      </div>
    </main>
  );
}
