import { useState } from "react";
import { CoverageDashboard, type DashboardSection } from "./features/coverage/CoverageDashboard";
import { DemoRoleSwitcher, type DemoRole } from "./features/coverage/DemoRoleSwitcher";

const NAV_ITEMS: Array<{ id: DashboardSection; label: string; icon: string; adminOnly?: boolean }> = [
  { id: "overview", label: "Портфель", icon: "◫" },
  { id: "graph", label: "Граф компаний", icon: "◎" },
  { id: "cards", label: "Карточки компаний", icon: "▤" },
  { id: "history", label: "История версий", icon: "◷" },
  { id: "export", label: "Экспорт", icon: "⇩" },
  { id: "import", label: "Загрузить срез", icon: "+", adminOnly: true },
];

const SECTION_TITLES: Record<DashboardSection, string> = {
  overview: "Портфель продуктов",
  graph: "Граф компаний",
  cards: "Карточки компаний",
  history: "История версий",
  export: "Экспорт данных",
  import: "Загрузить срез",
};

export default function App() {
  const [role, setRole] = useState<DemoRole>("analysis");
  const [section, setSection] = useState<DashboardSection>("overview");
  const visibleItems = NAV_ITEMS.filter((item) => !item.adminOnly || role === "administrator");

  return (
    <main className="app-shell workspace-shell">
      <aside className="workspace-sidebar">
        <div className="workspace-brand" aria-label="PSB Adaptive Graph">
          <span className="workspace-brand-mark">P</span>
          <span><strong>PSB</strong><small>Adaptive Graph</small></span>
        </div>
        <div className="workspace-sidebar-caption">Рабочее пространство</div>
        <nav className="workspace-nav" aria-label="Разделы проекта">
          {visibleItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`workspace-nav-item${section === item.id ? " is-active" : ""}`}
              aria-current={section === item.id ? "page" : undefined}
              onClick={() => setSection(item.id)}
            >
              <span className="workspace-nav-icon" aria-hidden="true">{item.icon}</span>
              <span>{item.label}</span>
            </button>
          ))}
        </nav>
        <div className="workspace-sidebar-footer">
          <DemoRoleSwitcher role={role} onChange={setRole} />
          <p>Локальный прототип · данные синтетические</p>
        </div>
      </aside>
      <div className="workspace-main-column">
        <header className="app-header workspace-topbar">
          <div>
            <p className="eyebrow">ПСБ · демо-стенд</p>
            <h1>{SECTION_TITLES[section]}</h1>
            <p className="workspace-topbar-context">Один срез компаний · выбранные банковские и небанковские продукты</p>
          </div>
          <span className="data-badge">СИНТЕТИЧЕСКИЕ ДАННЫЕ</span>
        </header>
        <div className={`workspace-content${section === "cards" ? " workspace-content--cards" : ""}`}>
          <CoverageDashboard role={role} section={section} onNavigate={(nextSection) => setSection(nextSection)} />
        </div>
      </div>
    </main>
  );
}
