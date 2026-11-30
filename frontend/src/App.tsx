import { ImportWorkflow } from "./features/import/ImportWorkflow";
import { SnapshotRevisionPanel } from "./features/import/SnapshotRevisionPanel";

export default function App() {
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
        <ImportWorkflow />
        <SnapshotRevisionPanel />
      </div>
    </main>
  );
}
