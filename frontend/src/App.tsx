export default function App() {
  return (
    <main className="app-shell">
      <header className="app-header">
        <p className="eyebrow">Локальная демонстрация</p>
        <h1>Анализ наполненности ДМС</h1>
        <p className="lead">
          Рабочее пространство будет показывать покрытие и основания только на
          синтетических данных.
        </p>
      </header>
      <section className="setup-card" aria-labelledby="setup-title">
        <span className="status-dot" aria-hidden="true" />
        <div>
          <h2 id="setup-title">Приложение подготовлено</h2>
          <p>После загрузки пакета здесь появятся срезы и результаты анализа.</p>
        </div>
        <span className="data-badge">СИНТЕТИЧЕСКИЕ ДАННЫЕ</span>
      </section>
    </main>
  );
}
