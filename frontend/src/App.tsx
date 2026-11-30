import { useState } from "react";
import { ImportWorkflow } from "./features/import/ImportWorkflow";
import { SnapshotRevisionPanel } from "./features/import/SnapshotRevisionPanel";
import { CoverageDashboard } from "./features/coverage/CoverageDashboard";
import { DemoRoleSwitcher, type DemoRole } from "./features/coverage/DemoRoleSwitcher";

export default function App() {
  const [role, setRole] = useState<DemoRole>("analysis");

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
        <DemoRoleSwitcher role={role} onChange={setRole} />
        <CoverageDashboard role={role} />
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
