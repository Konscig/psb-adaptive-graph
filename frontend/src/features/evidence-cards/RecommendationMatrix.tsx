import type { RecommendationMatrix as RecommendationMatrixData } from "../../api/cards";

const SIGNAL_LABELS = {
  profile: "Профиль",
  manager_note: "Заметка КМ",
} as const;

export function RecommendationMatrix({ matrix }: { matrix?: RecommendationMatrixData }) {
  if (!matrix?.families.length) return null;
  const parameters = matrix.parameters.filter((item) => item.signals.length > 0);

  return (
    <details className="recommendation-matrix">
      <summary>Экспертная матрица значимости параметров</summary>
      <p className="recommendation-matrix-note">
        {matrix.scale}. Это справочные веса, а не оценка компании или подтверждённая потребность.
        Отметки показывают, где параметр упомянут; отсутствие отметки не означает, что фактора нет у компании.
      </p>
      <div className="recommendation-matrix-scroll" role="region" aria-label="Экспертная матрица значимости" tabIndex={0}>
        {parameters.length ? (
          <table className="recommendation-matrix-table">
            <thead>
              <tr>
                <th scope="col">Параметр</th>
                {matrix.families.map((family) => (
                  <th scope="col" key={family.code} title={family.description}>{family.label}</th>
                ))}
                <th scope="col">Сигнал в данных</th>
              </tr>
            </thead>
            <tbody>
              {parameters.map((item) => (
                <tr key={item.parameter}>
                  <th scope="row">{item.parameter}</th>
                  {matrix.families.map((family) => {
                    const score = item.scores[family.code];
                    const unavailable = score === null || score === undefined;
                    return (
                      <td
                        className={`recommendation-matrix-score ${unavailable ? "score-unavailable" : `score-${score}`}`}
                        key={family.code}
                        title={unavailable ? "Для этого продукта в экспертной матрице нет весов." : undefined}
                      >
                        {unavailable ? "н/д" : score === 0 ? "—" : score}
                      </td>
                    );
                  })}
                  <td className="recommendation-matrix-signals">
                    {item.signals.map((signal) => SIGNAL_LABELS[signal]).join(" · ")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="field-hint recommendation-matrix-empty">В профиле и заметках этой компании нет указанных параметров из матрицы.</p>
        )}
      </div>
      <p className="recommendation-matrix-families">
        {matrix.families.map((family) => `${family.label} — ${family.description}`).join(" · ")}
      </p>
    </details>
  );
}
