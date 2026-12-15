export type DemoRole = "administrator" | "analysis";

export function DemoRoleSwitcher({
  role,
  onChange,
}: {
  role: DemoRole;
  onChange: (role: DemoRole) => void;
}) {
  return (
    <fieldset className="demo-role-switcher">
      <legend>Демонстрационная роль</legend>
      <div role="group" aria-label="Выбор демонстрационной роли">
        <button type="button" aria-pressed={role === "analysis"} onClick={() => onChange("analysis")}>
          Пользователь анализа
        </button>
        <button type="button" aria-pressed={role === "administrator"} onClick={() => onChange("administrator")}>
          Администратор
        </button>
      </div>
      <p>Переключатель меняет только интерфейс и не защищает API.</p>
    </fieldset>
  );
}
