import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { labApi, type LabCase, type LabData, type LabRun, type LabSuite, type LabSchedule, type LabScheduleUnit } from '../api/lab'
import type { LocalModel } from '../api/types'
import { useAppState } from '../state/AppState'

const active=(r:LabRun)=>['queued','running'].includes(r.status)||['queued','running'].includes(r.suggestion?.status)
const emptyCase=():LabCase=>({input:'',check:'exact',expected:''})
export function LabPage(){
  const {settings,backendOnline}=useAppState()
  const ru=settings?.language==='ru'
  const l=(r:string,e:string)=>ru?r:e
  const [data,setData]=useState<LabData>({suites:[],runs:[],profiles:[]})
  const [models,setModels]=useState<LocalModel[]>([])
  const [modelId,setModelId]=useState('')
  const [suiteId,setSuiteId]=useState('')
  const [runId,setRunId]=useState('')
  const [name,setName]=useState('')
  const [baseline,setBaseline]=useState('')
  const [cases,setCases]=useState<LabCase[]>([emptyCase()])
  const [candidate,setCandidate]=useState('')
  const [maxAttempts,setMaxAttempts]=useState(2)
  const [enableResearch,setEnableResearch]=useState(false)
  const [researchTopic,setResearchTopic]=useState('')
  const [schedule,setSchedule]=useState<LabSchedule|null>(null)
  const [interval,setIntervalValue]=useState(1)
  const [intervalUnit,setIntervalUnit]=useState<LabScheduleUnit>('hours')
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const suite=data.suites.find(x=>x.id===suiteId)
  const run=data.runs.find(x=>x.id===runId)
  const model=models.find(x=>x.id===modelId)
  const backend=model?.backend||'llama.cpp'
  const profile=data.profiles.find(p=>p.model_id===modelId&&p.backend===backend)
  const running=data.runs.some(active)
  async function refresh(){
    const [d,sc]=await Promise.all([labApi.list(),labApi.schedule()]);setData(d);setSchedule(sc)
    if(!suiteId&&d.suites.length)setSuiteId(d.suites[0].id)
    if(!runId&&d.runs.length)setRunId(d.runs[0].id)
  }
  useEffect(()=>{
    if(!backendOnline)return
    void Promise.all([labApi.list(),api.models(),labApi.schedule()]).then(([d,m,sc])=>{
      setData(d);setSchedule(sc);setIntervalValue(sc.interval);setIntervalUnit(sc.unit);setSuiteId(sc.suite_id||d.suites[0]?.id||'');setRunId(d.runs[0]?.id||'')
      const local=m.local.filter(m=>m.readable);setModels(local);setModelId(sc.model_id||local[0]?.id||'');setMaxAttempts(sc.max_attempts||2)
    }).catch(e=>setError(String(e)))
  },[backendOnline])
  useEffect(()=>{
    if(!backendOnline||(!running&&!schedule?.enabled))return
    const id=window.setInterval(()=>{if(!document.hidden)void refresh().catch(e=>setError(String(e)))},running?2000:15000)
    return()=>window.clearInterval(id)
  },[backendOnline,running,schedule?.enabled,suiteId,runId])
  async function action(fn:()=>Promise<unknown>){
    setBusy(true);setError('')
    try{await fn();await refresh()}catch(e){setError(e instanceof Error?e.message:String(e))}finally{setBusy(false)}
  }
  function changeCase(i:number,patch:Partial<LabCase>){setCases(prev=>prev.map((c,j)=>i===j?{...c,...patch}:c))}
  async function saveSuite(){
    if(!window.confirm(l('Создать фиксированный набор тестов? Оценка будет сравнивать ответы модели с указанными критериями.','Save fixed evaluation cases? Answers will be checked against the supplied criteria.')))return
    await action(async()=>{const saved:LabSuite=await labApi.create({name,baseline_prompt:baseline,cases,approved:true});setSuiteId(saved.id);setName('');setCases([emptyCase()]);setBaseline('')})
  }
  async function start(){
    if(!suite||!modelId||!candidate.trim())return
    if(!window.confirm(l('Запустить локальную проверку двух промптов? Это может занять несколько минут.','Run both prompts locally? This may take several minutes.')))return
    await action(async()=>{const r=await labApi.run({suite_id:suite.id,model_id:modelId,backend,candidate_prompt:candidate,approved:true});setRunId(r.id)})
  }
  async function experiment(){
    if(!suite||!modelId||enableResearch&&!researchTopic.trim())return
    const internet=enableResearch?(l(' В интернет будет передана только эта публичная тема: ',' Only this public topic will be sent to the internet: ')+researchTopic.trim()):''
    if(!window.confirm(l('Разрешить самостоятельный эксперимент, максимум '+maxAttempts+' гипотезы? Модель проверит исходный промпт, предложит варианты по результатам ошибок и сравнит их. Рабочий профиль не изменится.','Allow an autonomous experiment, up to '+maxAttempts+' hypotheses? The model will test and compare candidates. No profile will be changed.')+internet))return
    await action(async()=>{const r=await labApi.experiment({suite_id:suite.id,model_id:modelId,backend,approved:true,max_attempts:maxAttempts,...(enableResearch?{research_topic:researchTopic.trim(),research_approved:true}:{})});setRunId(r.id)})
  }
  const intervalLimits:Record<LabScheduleUnit,{min:number;max:number}>={minutes:{min:10,max:1051200},hours:{min:1,max:17520},days:{min:1,max:730},months:{min:1,max:24}}
  const bounds=intervalLimits[intervalUnit]
  const validInterval=Number.isInteger(interval)&&interval>=bounds.min&&interval<=bounds.max
  const fmt=(value:string|null|undefined)=>value?new Date(value).toLocaleString(ru?'ru-RU':'en-US'):'—'
  async function saveSchedule(){
    if(!suite||!modelId||!validInterval)return
    if(!window.confirm(l('Разрешить повторные локальные эксперименты по этому расписанию? Они запускаются только при работающей Studio; интернет и автоприменение отключены.','Allow recurring LOCAL experiments on this schedule? Studio must be running; web research and auto-apply are disabled.')))return
    await action(async()=>{setSchedule(await labApi.setSchedule({suite_id:suite.id,model_id:modelId,backend,max_attempts:maxAttempts,interval,unit:intervalUnit,approved:true}))})
  }
  async function pauseSchedule(){
    if(!window.confirm(l('Приостановить будущие запуски? Текущий эксперимент можно остановить отдельно.','Pause future launches? You can cancel any current experiment separately.')))return
    await action(async()=>{setSchedule(await labApi.pauseSchedule())})
  }
  return <section className="page lab-page">
    <header className="page-header"><div><h1>{l('Лаборатория','Laboratory')}</h1><p className="muted">{l('Проверяемые улучшения поведения локальной модели','Measurable improvements to local model behavior')}</p></div><button className="secondary" disabled={busy} onClick={()=>void action(refresh)}>{l('Обновить','Refresh')}</button></header>
    <div className="banner">{l('Модель не изменяет свои веса, код или разрешения. Эксперименты сравнивают два промпта на фиксированных заданиях; удачный профиль можно применить или откатить вручную.','The model never edits its weights, code or permissions. Experiments compare prompts against fixed cases; improved profiles require manual apply and can be rolled back.')}</div>
    {error&&<p className="error" role="alert">{error}</p>}
    <article className="card lab-section"><h2>1. {l('Набор проверок','Evaluation suite')}</h2>
      <label>{l('Существующий набор','Saved suite')}<select value={suiteId} onChange={e=>setSuiteId(e.target.value)}><option value="">{l('Выбрать','Select')}</option>{data.suites.map(s=><option key={s.id} value={s.id}>{s.name} ({s.cases.length})</option>)}</select></label>
      {suite&&<details><summary>{l('Критерии и исходный промпт','Cases and baseline prompt')}</summary><pre className="lab-pre">{suite.baseline_prompt}</pre>{suite.cases.map((c,i)=><div className="lab-case" key={i}><strong>{i+1}. {c.input}</strong><p>{c.check}: {c.expected}</p></div>)}</details>}
      <details className="lab-create"><summary>{l('Создать новый набор','Create a new suite')}</summary>
      <label>{l('Название','Name')}<input value={name} onChange={e=>setName(e.target.value)}/></label>
      <label>{l('Исходный системный промпт','Baseline system prompt')}<textarea rows={3} value={baseline} onChange={e=>setBaseline(e.target.value)} placeholder={l('Например: отвечай кратко.','For example: answer briefly.')}/></label>
      {cases.map((c,i)=><div className="lab-case" key={i}><label>{l('Тестовый запрос','Test input')} {i+1}<textarea rows={2} value={c.input} onChange={e=>changeCase(i,{input:e.target.value})}/></label><div className="lab-inline"><label>{l('Проверка','Check')}<select value={c.check} onChange={e=>changeCase(i,{check:e.target.value as LabCase['check']})}><option value="exact">{l('Точное совпадение','Exact')}</option><option value="contains">{l('Содержит','Contains')}</option><option value="excludes">{l('Не содержит','Excludes')}</option><option value="json">{l('JSON','JSON')}</option></select></label><label>{l('Ожидаемый результат','Expected')}<input value={c.expected} onChange={e=>changeCase(i,{expected:e.target.value})}/></label><button className="secondary" disabled={cases.length===1} onClick={()=>setCases(cs=>cs.filter((_,j)=>j!==i))}>×</button></div></div>)}
      <div className="toolbar wrap"><button className="secondary" disabled={cases.length>=6} onClick={()=>setCases(cs=>[...cs,emptyCase()])}>+ {l('Тест','Case')}</button><button disabled={busy||running||!name.trim()||!baseline.trim()||cases.some(c=>!c.input.trim()||!c.expected.trim())} onClick={()=>void saveSuite()}>{l('Сохранить набор','Save suite')}</button></div></details>
    </article>
    <article className="card lab-section"><h2>{l('Запросы из чата','Chat capability requests')}</h2>
      <p className="muted">{l('Модель самостоятельно обнаруживает пробел, запрашивает разрешение и сохраняет гипотезу. Исследование не устанавливает код и не переобучает модель. Результат нужно проверять независимыми тестами.','The model detects a gap and asks for approval to save a hypothesis. Research does not install code or retrain weights. Verify with independent tests.')}</p>
      {!(data.capability_proposals||[]).length&&<p className="muted">{l('Пока нет одобренных запросов.','No approved requests yet.')}</p>}
      {(data.capability_proposals||[]).map(p=><div key={p.id} className="lab-case"><strong>{p.gap}</strong><p>{p.hypothesis}</p><small>{p.created_at.slice(0,16)} · {p.research.status}</small>{p.research_topic&&<p>{p.research_topic}</p>}{p.research.sources?.map(x=><p key={x.url}><a href={x.url} target="_blank" rel="noreferrer">{x.title||x.url}</a></p>)}<button className="secondary" disabled={busy||running} onClick={()=>{setName(p.gap.slice(0,120));setBaseline('You are a helpful local assistant.');setCandidate(p.hypothesis);setCases([emptyCase(),emptyCase(),emptyCase()]);setModelId(p.model_id);setResearchTopic(p.research_topic);setEnableResearch(false)}}>{l('Подготовить контрольные случаи','Prepare evaluation cases')}</button><p className="muted">{l('Сначала зафиксируйте независимые ожидаемые ответы; только потом запускайте сравнение. Для нового инструмента требуется реализация и отдельное тестирование.','First fix independent expected answers, then compare. A genuinely new tool requires implementation and separate verification.')}</p></div>)}
    </article>
    <article className="card lab-section"><h2>2. {l('Эксперимент','Experiment')}</h2><label>{l('Локальная модель','Local model')}<select value={modelId} onChange={e=>setModelId(e.target.value)}><option value="">{l('Выбрать модель','Select model')}</option>{models.map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
      {profile&&<div className="lab-case"><strong>{l('Активный профиль','Active profile')}</strong><pre className="lab-pre">{profile.prompt}</pre><button className="secondary" disabled={busy||running} onClick={()=>{if(window.confirm(l('Откатить профиль?','Roll back profile?')))void action(()=>labApi.rollback(backend,modelId))}}>{l('Откатить','Roll back')}</button><p className="muted">{l('В чате его нужно включить явно. Для следующего улучшения задайте этот профиль как исходный промпт нового набора тестов.','Enable it explicitly in chat. For another iteration, create a suite with this prompt as its baseline.')}</p></div>}
      <label>{l('Промпт-кандидат','Candidate prompt')}<textarea rows={4} value={candidate} onChange={e=>setCandidate(e.target.value)} placeholder={l('Предложи улучшение исходного промпта','Propose an improved baseline prompt')}/></label>
      <div className="lab-inline"><label>{l('Максимум гипотез','Maximum hypotheses')}<select value={maxAttempts} onChange={e=>setMaxAttempts(Number(e.target.value))}><option value={1}>1</option><option value={2}>2</option><option value={3}>3</option></select></label></div>
      <label className="lab-option"><input type="checkbox" checked={enableResearch} onChange={e=>setEnableResearch(e.target.checked)}/> {l('Исследовать открытые источники (только разрешённая публичная тема)','Research public sources (only an explicitly approved public topic)')}</label>
      {enableResearch&&<label>{l('Публичная тема для поиска (без личных данных)','Public research topic (no private data)')}<input maxLength={220} value={researchTopic} onChange={e=>setResearchTopic(e.target.value)} placeholder={l('Например: официальная документация Python','Example: official Python documentation')}/><small>{l('Тесты и промпты остаются на ПК. Если интернет не разрешён, эксперимент продолжится локально.','Test cases and prompts stay on the PC. If internet is not allowed, evaluation continues locally.')}</small></label>}
      <div className="toolbar wrap"><button disabled={busy||running||!suite||!modelId||enableResearch&&!researchTopic.trim()} onClick={()=>void experiment()}>{l('Самостоятельный эксперимент','Autonomous experiment')}</button><button className="secondary" disabled={busy||running||!suite||!modelId||!candidate.trim()} onClick={()=>void start()}>{l('Сравнить на тестах','Compare on tests')}</button></div><p className="muted">{l('Самостоятельный эксперимент: до трёх гипотез, повторная проверка неудачных вариантов; остановка при подтверждённом улучшении. Исходные веса и профиль неизменны.','Autonomous experiment: up to three hypotheses, tested and revised until measurable improvement or the limit. Original weights and profile remain untouched.')}</p>
      {running&&<p className="muted">{l('Идёт локальная проверка.','Local evaluation in progress.')}</p>}
    </article>
    <article className="card lab-section"><h2>3. {l('Расписание экспериментов','Experiment schedule')}</h2>
      <p className="muted">{l('По умолчанию выключено. Без пробуждения ПК и бесконечных циклов: один локальный эксперимент за интервал, только при работающей Studio и свободных ресурсах. Интернет и автоприменение отключены.','Off by default. No computer waking or endless loops: at most one local experiment per interval, only when Studio is running and resources are free. No web research or auto-apply.')}</p>
      {schedule&&<div className="lab-case"><strong>{schedule.enabled?l('Включено','Enabled'):l('Приостановлено','Paused')}</strong><p>{l('Следующий запуск','Next due')}: {fmt(schedule.next_due)}</p>{schedule.enabled&&<p>{data.suites.find(x=>x.id===schedule.suite_id)?.name||schedule.suite_id} · {models.find(x=>x.id===schedule.model_id)?.name||schedule.model_id} · {schedule.max_attempts} {l('гипотезы','hypotheses')}</p>}<p>{l('Последняя проверка','Last check')}: {fmt(schedule.last_checked_at)} · {schedule.last_status||'—'}</p>{schedule.note&&<p className="muted">{schedule.note}</p>}{schedule.last_run_id&&<button className="secondary" onClick={()=>setRunId(schedule.last_run_id||'')}>{l('Открыть последнее испытание','Open last experiment')}</button>}</div>}
      <div className="lab-inline"><label>{l('Повторять каждые','Repeat every')}<input type="number" min={bounds.min} max={bounds.max} step={1} value={interval} onChange={e=>setIntervalValue(Number(e.target.value))}/></label>
      <label>{l('Единица времени','Time unit')}<select value={intervalUnit} onChange={e=>{const u=e.target.value as LabScheduleUnit;setIntervalUnit(u);setIntervalValue(u==='minutes'?10:1)}}><option value="minutes">{l('минуты','minutes')}</option><option value="hours">{l('часы','hours')}</option><option value="days">{l('дни','days')}</option><option value="months">{l('месяцы','months')}</option></select></label></div>
      {!validInterval&&<small className="error">{l('Допустимо','Allowed')}: {bounds.min}–{bounds.max}</small>}
      <small className="muted">{l('Используется выбранный выше набор тестов, модель и лимит гипотез. Минимальный интервал 10 минут.','Uses the selected suite, model and hypothesis limit above. Minimum interval is 10 minutes.')}</small>
      <div className="toolbar wrap"><button disabled={busy||!suite||!modelId||!validInterval} onClick={()=>void saveSchedule()}>{schedule?.enabled?l('Сохранить расписание','Save schedule'):l('Включить расписание','Enable schedule')}</button><button className="secondary" disabled={busy||!schedule?.enabled} onClick={()=>void pauseSchedule()}>{l('Приостановить','Pause schedule')}</button></div>
    </article>
    <article className="card lab-section"><h2>4. {l('Результаты и улучшения','Results & improvements')}</h2>
      <label>{l('История проверок','Run history')}<select value={runId} onChange={e=>setRunId(e.target.value)}><option value="">{l('Выбрать','Select')}</option>{data.runs.map(r=><option value={r.id} key={r.id}>{r.model_id} · {r.status} · {r.created_at.slice(0,16)}</option>)}</select></label>
      {run&&<><div className="lab-inline"><strong>{run.status}{run.phase?' · '+run.phase:''}</strong><progress value={run.progress} max={100}/><span>{run.completed_steps}/{run.total_steps}</span></div>{run.error&&<p className="error">{run.error}</p>}{run.note&&<p className="muted">{run.note}</p>}
      <div className="lab-scores"><div><small>{l('До','Baseline')}</small><b>{run.baseline_score??'—'}/{run.total_cases}</b></div><div><small>{l('После','Candidate')}</small><b>{run.candidate_score??'—'}/{run.total_cases}</b></div><div><small>{l('Вердикт','Verdict')}</small><b>{run.status!=='completed'?'—':run.eligible?l('Улучшение','Improved'):l('Не принято','Not eligible')}</b></div></div>
      {run.research&&<details className="lab-case"><summary>{l('Исследование','Research')}: {run.research.status} {run.research.source_strategy||''}</summary>{run.research.note&&<p>{run.research.note}</p>}{run.research.error&&<p>{run.research.error}</p>}{run.research.sources?.map(s=><div key={s.url}><strong>{s.title||s.url}</strong><p>{s.url}</p><small>{s.retrieved_at}</small><pre className="lab-pre">{s.text}</pre></div>)}</details>}
      {(run.attempts||[]).map(a=><details className="lab-case" key={a.number}><summary>{l('Гипотеза','Hypothesis')} {a.number} · {a.status} · {a.candidate_score??'—'}/{run.total_cases} · {a.eligible?l('Принята к рассмотрению','Eligible'):l('Не принята','Not eligible')}</summary>{a.reason&&<p>{a.reason}</p>}{a.holdout_passed!==null&&<p>{l('Контрольный тест','Holdout')}: {a.holdout_passed?'✓':'×'}</p>}<pre className="lab-pre">{a.candidate_prompt||'—'}</pre>{a.results?.map(v=><div key={v.case_index}><small>{l('Тест','Case')} {v.case_index+1}: {v.candidate?.passed?'✓':'×'}</small><pre className="lab-pre">{v.candidate?.output||'—'}</pre></div>)}</details>)}
      {(run.results||[]).map(r=><details key={r.case_index} className="lab-case"><summary>{r.baseline?.passed?'✓':'×'} → {r.candidate?.passed?'✓':'×'} · {r.input.slice(0,90)}</summary><p>{r.check}: {r.expected}</p><small>{l('До','Before')}</small><pre className="lab-pre">{r.baseline?.output||'—'}</pre><small>{l('После','After')}</small><pre className="lab-pre">{r.candidate?.output||'—'}</pre></details>)}
      <div className="toolbar wrap"><button className="secondary" disabled={busy||!active(run)} onClick={()=>void action(()=>labApi.cancel(run.id))}>{l('Остановить','Cancel')}</button><button className="secondary" disabled={busy||running||run.status!=='completed'||run.candidate_score===null} onClick={()=>{if(window.confirm(l('Попросить модель предложить следующий промпт по неудачным тестам?','Ask the model for another prompt based on failed cases?')))void action(()=>labApi.suggest(run.id))}}>{l('Предложить улучшение','Suggest improvement')}</button><button disabled={busy||running||!run.eligible} onClick={()=>{if(window.confirm(l('Сохранить проверенный кандидат как профиль? Он не будет включён в чат автоматически.','Save the evaluated candidate as a profile? It will not be enabled in chat automatically.')))void action(()=>labApi.apply(run.id))}}>{l('Применить профиль','Apply profile')}</button></div>
      {run.suggestion?.status!=='idle'&&<div className="lab-case"><strong>{l('Предложение модели','Model suggestion')}: {run.suggestion?.status}</strong>{run.suggestion?.error&&<p className="error">{run.suggestion.error}</p>}{run.suggestion?.prompt&&<><pre className="lab-pre">{run.suggestion.prompt}</pre><button className="secondary" onClick={()=>{setCandidate(run.suggestion.prompt||'');setSuiteId(run.suite_id);setModelId(run.model_id)}}>{l('Использовать в следующем тесте','Use in next evaluation')}</button></>}</div>}
      </>}
    </article>
  </section>
}
