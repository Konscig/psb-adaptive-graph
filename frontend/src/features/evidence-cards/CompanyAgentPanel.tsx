import { useEffect, useRef, useState } from "react";
import { analyzeCard, chatWithAgent, fetchAgentRun, fetchAgentRuns, type AgentAnswer, type AgentRunDetail, type AgentRunSummary, type ProductState } from "../../api/cards";

type Message = { role: "user" | "assistant"; content: string; result?: AgentAnswer };

const STATE_TEXT: Record<ProductState, string> = {
  present: "Подключён", absent: "Не подключён", disconnected: "Отключён",
  unknown: "Статус не указан", not_observed: "Нет записи о подключении",
};
const TOOL_TEXT: Record<string, string> = {
  get_company_profile: "Профиль и источники компании",
  get_product_catalog_and_states: "Каталог и состояния продуктов",
  compare_similar_companies: "Сравнение с похожими компаниями",
  search_public_product: "Поиск описания продукта",
};

const readable = (text: string) => text.replace(/(?:не|not)[_ -]observed/gi, "не подтверждён в срезе");

function TraceView({ result }: { result: Pick<AgentAnswer, "trace"> }) {
  return <ol className="agent-trace-list">
    {result.trace.map((step) => <li key={step.index}>
      <strong>{step.tool ? TOOL_TEXT[step.tool] ?? step.tool : `Шаг ${step.node}`}</strong>
      <span>{step.initiator === "model" ? "Выбран моделью" : step.initiator === "policy" ? "Обязательная проверка" : "Шаг графа"} · {step.status} · {step.duration_ms} мс</span>
      {step.arguments.product_code != null && <small>Продукт: {String(step.arguments.product_code)}</small>}
      {step.output_summary && <small>{step.output_summary}</small>}
      {step.sources.map((url) => <a key={url} href={url} target="_blank" rel="noreferrer">Открыть источник</a>)}
    </li>)}
  </ol>;
}

function Skeleton() {
  return <div className="agent-skeleton" aria-busy="true" aria-label="Агент проверяет данные и готовит краткую сводку">
    <span className="skeleton-line wide" /><span className="skeleton-line" /><span className="skeleton-line short" />
    <div className="skeleton-cards"><span /><span /><span /></div>
    <p>Проверяю профиль, каталог и основания для разговора…</p>
  </div>;
}

export function CompanyAgentPanel({ cardId, initial }: { cardId: string; initial?: AgentAnswer }) {
  const [analysis, setAnalysis] = useState<AgentAnswer | undefined>();
  const [loading, setLoading] = useState(false);
  const [chatLoading, setChatLoading] = useState(false);
  const [error, setError] = useState("");
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [runs, setRuns] = useState<AgentRunSummary[]>([]);
  const [openedRun, setOpenedRun] = useState<AgentRunDetail | null>(null);
  const initialRef = useRef(initial);
  initialRef.current = initial;
  const openRunSeq = useRef(0);
  const initialVersion = initial?.agent_version;
  const initialRunId = initial?.run_id;
  const initialStatus = initial?.status;

  useEffect(() => {
    let active = true;
    const currentInitial = initialRef.current;
    const saved = currentInitial?.agent_version === "9" && currentInitial.status === "succeeded" ? currentInitial : undefined;
    setAnalysis(saved); setMessages([]); setOpenedRun(null); setError("");
    void fetchAgentRuns(cardId).then((value) => { if (active) setRuns(value.items); }).catch(() => { if (active) setRuns([]); });
    if (!saved) {
      setLoading(true);
      void analyzeCard(cardId).then((value) => { if (active) { setAnalysis(value); void fetchAgentRuns(cardId).then((list) => { if (active) setRuns(list.items); }); } })
        .catch((reason) => { if (active) setError(reason instanceof Error ? reason.message : "Анализ недоступен"); })
        .finally(() => { if (active) setLoading(false); });
    } else setLoading(false);
    return () => { active = false; };
  }, [cardId, initialVersion, initialRunId, initialStatus]);

  async function retry() {
    setLoading(true); setError("");
    try { setAnalysis(await analyzeCard(cardId, true)); setRuns((await fetchAgentRuns(cardId)).items); }
    catch (reason) { setError(reason instanceof Error ? reason.message : "Анализ недоступен"); }
    finally { setLoading(false); }
  }

  async function ask() {
    const text = question.trim();
    if (text.length < 2) return;
    setChatLoading(true); setError("");
    try {
      const history = messages.slice(-6).map(({ role, content }) => ({ role, content }));
      const result = await chatWithAgent(cardId, text, history);
      setMessages((items) => [...items, { role: "user" as const, content: text }, { role: "assistant" as const, content: result.summary, result }].slice(-10));
      setQuestion("");
      setRuns((await fetchAgentRuns(cardId)).items);
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Агент не ответил"); }
    finally { setChatLoading(false); }
  }

  async function openRun(runId: string) {
    const requestId = ++openRunSeq.current;
    if (openedRun?.run_id === runId) { setOpenedRun(null); return; }
    try {
      const run = await fetchAgentRun(cardId, runId);
      if (requestId === openRunSeq.current) setOpenedRun(run);
    } catch (reason) {
      if (requestId === openRunSeq.current) {
        setError(reason instanceof Error ? reason.message : "Не удалось открыть трассу");
      }
    }
  }

  return <section className="company-agent-panel" aria-labelledby="company-agent-title">
    <div className="section-heading"><div><p className="eyebrow">По всем продуктам банка</p><h4 id="company-agent-title">Вывод для разговора</h4></div>
      {analysis && <span className="agent-model-label">ИИ-агент · {analysis.status === "partial" ? "неполный ответ" : "готово"}</span>}</div>
    {loading && <Skeleton />}
    {!loading && analysis && <div className="agent-structured">
      <div className="agent-summary"><span>Коротко</span><p>{analysis.summary}</p></div>
      <div className="agent-columns">
        <section><h5>Что обсудить</h5>{analysis.proposals.length ? <div className="agent-proposals">{analysis.proposals.map((item) =>
          <article key={item.product_code}><div><strong>{item.product_name}</strong><small>{STATE_TEXT[item.client_state]}</small></div><p>{readable(item.reason)}</p><small>Уточнить: {readable(item.question)}</small></article>)}</div>
          : <p className="field-hint">Пока нет предложения, которое прошло проверку данных. Это не означает отсутствия потребности.</p>}</section>
        <section><h5>Что подтверждено</h5>{analysis.confirmed_facts.length ? <ul>{analysis.confirmed_facts.map((fact, index) => <li key={index}><strong>{fact.label}</strong><span>{fact.value}</span></li>)}</ul> : <p className="field-hint">Связанных подтверждённых фактов нет.</p>}
          <h5>Что уточнить</h5>{analysis.uncertainties.length ? <ul>{analysis.uncertainties.map((item, index) => <li key={index}>{item}</li>)}</ul> : <p className="field-hint">Дополнительных вопросов агент не указал.</p>}</section>
      </div>
      <details className="agent-evidence"><summary>Источники и шаги проверки</summary>
        <p className="field-hint">{analysis.public_search_status === "cached" ? "Публичные ссылки проверены ранее; актуальность условий проверьте на сайте." : analysis.public_search_status === "unavailable" ? "Публичный поиск из сервера недоступен." : analysis.public_search_status === "not_used" ? "Публичный поиск не использовался." : "Публичный поиск выполнен."}</p>
        {analysis.sources.length > 0 && <ul>{analysis.sources.map((source) => <li key={source.source_id}>{source.url ? <a href={source.url} target="_blank" rel="noreferrer">{source.name}</a> : <strong>{source.name}</strong>}{source.locator ? ` · ${source.locator}` : ""}</li>)}</ul>}
        <TraceView result={analysis} />
        <a href="/docs" target="_blank" rel="noreferrer">Контракты инструментов в Swagger</a>
      </details>
    </div>}
    {!loading && (error || analysis?.status === "partial") && <div className="agent-retry"><p role="alert">{error || (analysis?.model?.includes("недоступен") ? "GigaChat временно недоступен — показаны проверенные данные среза и обоснованные темы для обсуждения. Можно повторить анализ позже." : "Модель вернула неполный ответ; факты из среза сохранены.")}</p><button className="button button-secondary" type="button" onClick={() => void retry()}>Повторить анализ</button></div>}
    <div className="agent-chat"><div className="agent-chat-heading"><h5>Спросить о компании или продукте</h5><small>Ответы и вызовы инструментов сохраняются в истории карточки.</small></div>
      {messages.map((item, index) => <div className={`agent-chat-message ${item.role}`} key={index}><strong>{item.role === "user" ? "Вопрос" : "Ответ"}</strong><p>{item.content}</p>{item.result && <details><summary>Как получен ответ</summary><TraceView result={item.result} /></details>}</div>)}
      {chatLoading && <Skeleton />}
      <label className="visually-hidden" htmlFor={`agent-question-${cardId}`}>Вопрос агенту</label>
      <textarea id={`agent-question-${cardId}`} value={question} onChange={(event) => setQuestion(event.currentTarget.value)} maxLength={2000} placeholder="Например: какие банковские и небанковские продукты уже есть у компании и что уточнить?" />
      <button type="button" className="button button-primary" disabled={chatLoading || question.trim().length < 2} onClick={() => void ask()}>Спросить</button>
    </div>
    {runs.length > 0 && <details className="agent-history"><summary>История ответов и вызовов ({runs.length})</summary>
      <ul>{runs.map((run) => <li key={run.run_id}><button type="button" onClick={() => run.run_id && void openRun(run.run_id)}>{run.question || "Сводка компании"} · {run.status === "failed" ? "ошибка" : `${run.trace_count} шагов`}</button>{openedRun && openedRun.run_id === run.run_id && <><p>{openedRun.summary}</p><TraceView result={openedRun} /></>}</li>)}</ul>
    </details>}
  </section>;
}
