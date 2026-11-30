# Модель данных: MVP анализа наполненности ДМС

Модель строится на PostgreSQL и следует сущностям из [ER-диаграммы](../../artifacts/er-diagram.md), уточнениям [spec.md](./spec.md) и принципам прослеживаемости из [конституции](../../.specify/memory/constitution.md). Это логическая модель для планирования; физические типы и миграции создаются на этапе реализации.

## Режимы данных и ограничения целостности

- Synthetic и public — независимые режимы.
- Synthetic-таблицы хранят только вымышленных клиентов с идентификаторами DEMO-*.
- Public-таблицы хранят реальные юридические лица и факты из разрешённых источников. У них нет внешнего ключа на synthetic клиента, продуктовый статус или карточку.
- Карточки, покрытия, сравнения срезов и анализ ДМС + НС запускаются только на synthetic snapshot.
- Публичный режим возвращает подтверждённые факты и пробелы; пользовательские операции изменения, экспорта и анализа там отсутствуют.
- Отсутствие строки состояния или факта означает unknown/gap, не подтверждённое отсутствие.
- После подтверждения snapshot неизменяем. Исправления создают новую версию и сохраняют исходную.
- Источник, точный фрагмент, дата факта/период, дата получения, статус привязки и хеш сохраняются вместе с утверждением, которое они подтверждают.

## Сущности

### DataPackageVersion — манифест пакета данных

Реестр согласованного набора seed-данных для воспроизводимой демонстрации.

Поля:
- package_id: технический UUID.
- package_version: строковая версия пакета.
- prepared_at: время подготовки в UTC.
- synthetic_manifest_hash и public_manifest_hash: SHA-256 отдельных манифестов.
- generator_version и seed: для воспроизводимости synthetic набора.
- source_registry: источники public seed, их URL и отметки проверки условий использования.
- package_status: prepared, validated или loaded.
- validation_report_hash: ссылка на проверочный отчёт без копии исходного материала.

Пакет содержит два манифеста, но не соединяет данные двух режимов.

### DataSource и SourceObservation — источник и его конкретное получение

DataSource:
- source_id, source_name, source_kind, data_mode (synthetic или public), canonical_locator, usage_note.
- data_mode после создания неизменяем.

SourceObservation:
- observation_id, source_id, locator, observed_at, as_of_date (если известна), content_sha256, observation_note.
- Для публичных данных observed_at — фактическая дата ручного получения; as_of_date указывает дату или отчётный период, к которому относится информация.
- Для synthetic файла фиксируются хеш полученного файла и его имя, но само загруженное содержимое не сохраняется после нормализации.

Отношение: один DataSource имеет много SourceObservation; одно доказательство указывает на конкретное наблюдение.

### SyntheticClient и ClientSnapshotProfile

SyntheticClient:
- client_id, source_client_id.
- source_client_id уникален и начинается с DEMO-; ИНН не служит ключом сопоставления.

ClientSnapshotProfile:
- profile_id, snapshot_id, client_id.
- inn и kpp как строки, name, city, regional_center, segment, activity_type, employee_count, is_holding, is_active.
- Атрибуты могут быть неизвестны и храниться как NULL; profile уникален для пары snapshot_id + client_id.
- Профиль хранит значения на дату snapshot и не перезаписывает значения другого snapshot.

Отношение: один SyntheticClient имеет профили в разных snapshots; в каждом snapshot не более одного профиля этого клиента.

### DataSnapshot — неизменяемый синтетический срез

Поля:
- snapshot_id, snapshot_date, version, parent_snapshot_id.
- created_at, confirmed_by_demo_role, source_kind, source_filename, content_sha256.
- package_id при загрузке из demo package.
- import_report_id и подтверждённые changeset metadata.
- version уникальна в пределах даты; начальная версия равна 1.
- parent_snapshot_id задан у версии, созданной исправлением; повторная загрузка самостоятельного файла может образовать новую версию той же даты без parent.
- Каждый успешно подтверждённый файл создаёт ровно один snapshot и относится к одной дате.
- Удаление и обновление snapshot запрещены; исправление — новая версия.

Отношение: snapshot включает профили, состояния продуктов, наблюдения synthetic и результаты импорта; дочерние версии образуют цепочку.

### Product, DZO и ClientProductState

Product:
- product_id, stable code, product_kind (nbs или bank), name, subtype, optional dzo_id.
- Для MVP каталог НБС ограничен ДМС и НС; банковские продукты отображаются только как контекст.
- Названия, использованные в историческом результате, сохраняются как снимок отображаемой подписи.

ClientProductState:
- state_id, profile_id, product_id, is_present, connected_at, disconnected_at, source_observation_id.
- Одна запись на profile + product.
- true = подтверждённое наличие; false = явно заданное отсутствие в полном synthetic snapshot; NULL или отсутствие записи = unknown.
- disconnected выводится как false с заполненной disconnected_at; агрегаты покрытия относят его к группе absent, а экран показывает отдельно.
- Дата отключения не может быть раньше даты подключения.

ProductSnapshotState:
- snapshot_id, product_id, source_status.
- Состояние каталога продукта на дату среза отделено от клиентского подключения.

### EvidenceItem и PublicEvidenceItem

EvidenceItem — утверждение из synthetic набора или заметки:
- evidence_id, profile_id, source_observation_id, evidence_kind, exact_excerpt, locator, as_of_date, observed_at.
- link_status, link_basis, excerpt_sha256.
- Не используется для клиента при статусе привязки, отличном от verified.
- Факты, заметки и системные event log не смешиваются.

PublicOrganization:
- organization_id, inn, legal_name, optional ogrn, registry_status, region.
- Уникальность определяется ИНН юридического лица; совпадение по названию не обеспечивает verified связь.

PublicEvidenceItem:
- public_evidence_id, organization_id, source_observation_id, fact_kind, fact_value, exact_excerpt, locator, as_of_date/reporting_period, observed_at.
- link_status ∈ {verified, uncertain}, link_basis, source_sha256, excerpt_sha256, usage_note.
- verified означает, что организация подтверждена по ИНН/официальному идентификатору. uncertain остаётся отдельным непроверенным материалом и не входит в подтверждённый блок фактов.
- Сущность не имеет поля client_id, наличия ДМС/НС, банковского продукта или рекомендации.

ProductContextItem:
- context_id, product_id, source_observation_id, exact_excerpt, locator, observed_at, excerpt_sha256.
- Для ДМС хранит публичное описание продукта как отдельный контекст, а не как факт о конкретной организации.

### ImportPreview и ImportReport

ImportPreview:
- preview_id, expires_at, detected_columns, proposed_mapping, suggested_snapshot_date, counts, issue_summary.
- Временный результат проверки доступен до 30 минут; исходный временный файл удаляется после подтверждения или истечения срока.
- Ошибка блокирующего уровня запрещает фиксацию snapshot.

ImportReport:
- import_report_id, preview_id, optional snapshot_id, counts, accepted_warnings, issues, completed_at.
- Ошибки и предупреждения связываются с событиями журнала через ID отчёта; журнал не копирует значения из строк или заметок.
- Для неудачного preview сохраняется краткий отчёт до истечения срока; для принятого snapshot — вместе с его историей.

### AnalysisRun — воспроизводимый запуск

Поля:
- run_id, run_kind ∈ {coverage, card, comparison, bundle, report, ai_evaluation}.
- input_snapshot_ids и input_versions, created_at, completed_at, status, demo_role.
- filters_json — канонический JSON; filters_hash — SHA-256 канонического представления.
- rules_version, code_version, package_id, result_hash, error_code.
- low_n — nullable, задан только для bundle; целое значение не меньше 1, начальное UI-значение 5.
- Для AI evaluation отдельно фиксируются model/runtime/prompt versions и parameters; для рабочего результата AI указывается ссылка на исходный фрагмент.
- Одинаковые входные версии, filters, rules_version и параметры дают воспроизводимое содержимое результата.

AnalysisRun не является прогнозом покупки. Card и bundle run сохраняют вычисленные описательные данные и ссылки на доказательства.

### EvidenceCard, CardEvidence и CardFeedback

EvidenceCard:
- card_id, run_id, client_id, snapshot_id, card_status, created_at, card_logic_version.
- card_status — один из предписанных spec вариантов: consider, caution, insufficient_data.
- card_payload содержит профиль, подтверждённые факты, противоречия, пробелы и вопросы для проверки. UI объясняет, что статус относится к полноте/характеру оснований и не является оценкой пригодности или вероятности покупки.
- Snapshot, фильтры и логика запуска связаны через AnalysisRun.

CardEvidence:
- card_id, evidence_id, evidence_role (supports, contradicts, context), display_order.
- Поддерживающее утверждение обязательно имеет verified evidence и точную ссылку на фрагмент. Uncertain evidence не прикрепляется как подтверждение.

CardFeedback:
- feedback_id, card_id, client_id, choice (accepted, postponed, irrelevant), reason, demo_role, created_at.
- Обязательная причина; feedback не меняет факты, карточку, генератор или модель.
- Отметка хранится как отдельное событие взаимодействия и доступна по конкретной карточке/клиенту.

### BundleAnalysis — агрегат пары ДМС + НС

Хранится как результат AnalysisRun с run_kind=bundle:
- product_pair: только стабильные коды ДМС и НС.
- joint_count, dms_known_count, ns_known_count, total_count, unknown counts.
- share_of_dms_group и share_of_ns_group со своими знаменателями.
- low_n, is_suppressed и explanation.
- При joint_count ниже low_n показывается причина подавления; при достижении порога выводится только агрегат наблюдаемой совместной встречаемости. Он не меняет EvidenceCard и не становится персональной рекомендацией.

### ComparisonResult и ReportArtifact

ComparisonResult:
- run_id, left_snapshot_id, right_snapshot_id, filters, filters_hash.
- Количество объектов/состояний, появившихся/исчезнувших, изменивших состояние, вошедших/вышедших из фильтра.
- Snapshot mismatch и unknown → known переходы представлены отдельными категориями.

ReportArtifact:
- report_id, run_id, selected_fields, format, generated_at, content_sha256, storage_path, status.
- Указатели на точные snapshot версии, filters hash и запуск, из которых сделан отчёт.
- Сохранённый отчёт можно открыть из истории. Публичные организации не являются допустимым источником отчёта или экспорта.
- Отдельные краткоживущие ExportArtifact могут быть удалены после отдачи клиенту; постоянный отчётный артефакт хранится до ручной очистки demo volume.

### SystemEvent — общий журнал действий и событий

Поля:
- event_id, operation_id/correlation_id, event_type, phase (started, succeeded, failed), occurred_at UTC.
- demo_role, snapshot_ids/versions, analysis_run_id, report_id/import_report_id при применимости.
- parameters_json в безопасной нормализованной форме: filters_hash, low_n, формат экспорта, идентификаторы ресурса и выбранное значение режима.
- outcome_code, duration_ms, message_code, previous_event_id при парном start/end.
- Содержимое файлов, заметок, публичных и synthetic фактов, фрагментов, токенов и секретов не журналируется.
- События append-only в рамках обычного API; удаление доступно только через отдельную ручную очистку demo-данных.

### AIExperiment

- experiment_id, hypothesis_id, baseline_version, model_id/model_hash, runtime_version, prompt_version, generation_parameters.
- synthetic_eval_dataset_version/hash, seed, metric definitions, acceptance criterion, run time and result.
- report_path/hash, decision (accepted, rejected, inconclusive), reason.
- Никаких public данных, данных Банка или обратной связи менеджера. Технические артефакты эксперимента лежат отдельно от permanent business facts.

## Связи

- DataPackageVersion 1:N DataSnapshot; 1:1 synthetic/public manifests по хешам.
- DataSnapshot 1:N ClientSnapshotProfile; DataSnapshot 1:N ProductSnapshotState.
- SyntheticClient 1:N ClientSnapshotProfile; ClientSnapshotProfile 1:N ClientProductState и EvidenceItem.
- DataSource 1:N SourceObservation; SourceObservation 1:N EvidenceItem, PublicEvidenceItem и ProductContextItem в соответствии с data_mode.
- PublicOrganization 1:N PublicEvidenceItem; синтетический клиент не имеет связи с PublicOrganization.
- AnalysisRun 1:N EvidenceCard, 1:1 BundleAnalysis или ComparisonResult согласно run_kind.
- EvidenceCard M:N EvidenceItem через CardEvidence; EvidenceCard 1:N CardFeedback.
- AnalysisRun 1:N ReportArtifact; любой значимый workflow создаёт связанные SystemEvent.
- AIExperiment 1:N независимые eval runs/отчёты; карточки могут ссылаться на включённый результат только при успешном gate.

## Проверяемые ограничения

1. Запрет пересечения режимов обеспечивается схемой FK и раздельными загрузчиками, а не только UI.
2. Уникальные ограничения: source_client_id; snapshot_date + version; snapshot_id + client_id; profile_id + product_id; product code.
3. Для public fact ссылка ведёт к public source; для synthetic fact — к synthetic source. Несовпадение data_mode блокируется.
4. Только verified evidence может обосновывать персональную карточку или verified блок публичной организации.
5. State NULL и отсутствующая запись нормализуются к unknown; они никогда не сводятся к false.
6. low_n сохраняется вместе с bundle run и журналируемым событием создания результата.
7. Снимок результатов отчёта имеет hash и ссылки на входные версии.
8. Journal — метаданные, а не копия бизнес-данных; импортный отчёт даёт подробность через отдельную ссылку.
