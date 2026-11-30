import { useState } from "react";
import { ImportWorkflow } from "./features/import/ImportWorkflow";
import { SnapshotRevisionPanel } from "./features/import/SnapshotRevisionPanel";
import { CoverageDashboard } from "./features/coverage/CoverageDashboard";
import { DemoRoleSwitcher, type DemoRole } from "./features/coverage/DemoRoleSwitcher";
import { JournalView } from "./features/journal/JournalView";
import { recordInteraction } from "./features/journal/interactionEvents";
import { ComparisonView } from "./features/comparisons/ComparisonView";
import { PublicOrganizationsPage } from "./features/public-organizations/PublicOrganizationsPage";

type DemoMode = "synthetic" | "public";

export default function App() {
  const [role, setRole] = useState<DemoRole>("analysis");
  const [mode, setMode] = useState<DemoMode>("synthetic");
  const [showJournal, setShowJournal] = useState(false);

  function changeMode(nextMode: DemoMode) {
    setMode(nextMode);
    setShowJournal(false);
    recordInteraction(nextMode === "public" ? "public.mode_selected" : "ui.mode_selected", {
      demoRole: role,
      dataMode: nextMode,
    });
  }

  function changeRole(nextRole: DemoRole) {
    setRole(nextRole);
    recordInteraction("ui.role_changed", { demoRole: nextRole });
  }

  return (
    <main className="app-shell">
      <header className="app-header">
        <p className="eyebrow">Локальная демонстрация · {mode === "public" ? "публичные факты" : "синтетический режим"}</p>
        <h1>Анализ наполненности ДМС</h1>
        <p className="lead">
          {mode === "public"
            ? "Просматривайте заранее подготовленные публичные сведения с источниками и пробелами."
            : "Подготовьте версию синтетического портфеля, проверьте её и сохраните пакет корректировок без изменения исходных данных."}
        </p>
      </header>
      <div className="workspace-stack">
        <nav className="mode-switcher" aria-label="Выбор режима данных">
          <button type="button" aria-pressed={mode === "synthetic"} onClick={() => changeMode("synthetic")}>Синтетический портфель</button>
          <button type="button" aria-pressed={mode === "public"} onClick={() => changeMode("public")}>Публичные факты</button>
        </nav>
        {mode === "public" ? (
          <PublicOrganizationsPage demoRole={role} />
        ) : (
          <>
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
          </>
        )}
      </div>
    </main>
  );
}
