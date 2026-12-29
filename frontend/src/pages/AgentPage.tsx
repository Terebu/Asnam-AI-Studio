import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { api } from '../api/client'
import type { AgentPermissions, AgentTask, GovernorStatus, LocalModel } from '../api/types'
import { formatBytes } from '../lib/format'
import { useAppState } from '../state/AppState'

export function AgentPage() {
  const { t, backendOnline, settings } = useAppState()
  const location = useLocation()
  const ru = settings?.language === 'ru'
  const fromChat = location.state as { goal?: string; modelId?: string; fromChat?: boolean } | null
  const [permissions, setPermissions] = useState<AgentPermissions | null>(null)
  const [governor, setGovernor] = useState<GovernorStatus | null>(null)
  const [tasks, setTasks] = useState<AgentTask[]>([])
  const [selected, setSelected] = useState<AgentTask | null>(null)
  const [models, setModels] = useState<LocalModel[]>([])
  const [workspace, setWorkspace] = useState('')
  const [goal, setGoal] = useState(fromChat?.goal ?? '')
  const [acceptance, setAcceptance] = useState('[]')
  const [targetFile,setTargetFile]=useState('')
  const [requiredText,setRequiredText]=useState('')
  const [customCriteria,setCustomCriteria]=useState(false)
  const [modelId, setModelId] = useState(fromChat?.modelId || '')
  const [planner, setPlanner] = useState<'llm' | 'scripted'>('llm')
  const [mode, setMode] = useState('adaptive')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [modeDirty, setModeDirty] = useState(false)

  async function refresh() {
    const [nextPermissions, nextGovernor, nextTasks, modelPayload] = await Promise.all([
      api.agentPermissions(),
      api.governor(),
      api.agentTasks(),
      api.models(),
    ])
    setPermissions(nextPermissions)
    if (!workspace && nextPermissions.roots[0]) setWorkspace(nextPermissions.roots[0])
    setGovernor(nextGovernor)
    setTasks(nextTasks)
    setModels(modelPayload.local)
    if (!modeDirty) {
      setMode(nextGovernor.policy.mode)
    }
    if (!modelId && modelPayload.local[0]) {
      setModelId(modelPayload.local[0].id)
    }
    if (selected) {
      setSelected(await api.agentTask(selected.id))
    }
  }

  useEffect(() => {
    if (!backendOnline) {
      return
    }
    void refresh().catch((err: unknown) => {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    })
    const timer = window.setInterval(() => {
      void refresh().catch(() => undefined)
    }, 7000)
    return () => window.clearInterval(timer)
  }, [backendOnline, modeDirty])

  async function saveWorkspace() {
    if (!workspace.trim() || !window.confirm(ru?`Разрешить агенту доступ к папке ${workspace}?`:`Allow agent access to ${workspace}?`)) return
    setBusy(true)
    try {
      setPermissions(await api.updateAgentPermissions({ roots: [...new Set([...(permissions?.roots ?? []),workspace])] }))
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    } finally {
      setBusy(false)
    }
  }

  async function saveMode() {
    setBusy(true)
    try {
      const payload = await api.updateGovernor({ mode })
      setGovernor(payload.status)
      setModeDirty(false)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    } finally {
      setBusy(false)
    }
  }

  async function createAndRun() {
    setBusy(true)
    try {
      if (!workspace.trim() || !goal.trim() || !modelId) throw new Error(ru?'Выбери рабочую папку, модель и цель.':'Choose workspace, model and goal.')
      const parsed = customCriteria ? JSON.parse(acceptance) as Array<Record<string, unknown>> : targetFile.trim() ? [requiredText.trim()?{type:'file_contains',path:targetFile.trim(),text:requiredText}:{type:'file_exists',path:targetFile.trim()}] : []
      if (!Array.isArray(parsed)||!parsed.length) throw new Error(ru?'Укажи критерий успеха, который можно проверить.':'Add a verifiable acceptance criterion.')
      const task = await api.createAgentTask({
        title: goal.slice(0, 80),
        goal,
        workspace,
        planner,
        model_id: modelId,
        backend: 'llama.cpp',
        acceptance: parsed,
        budget: { max_iterations: 10, max_seconds: 600, max_identical_actions: 3 },
      })
      await api.runAgentTask(task.id)
      setSelected(await api.agentTask(task.id))
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    } finally {
      setBusy(false)
    }
  }

  async function control(kind: 'pause' | 'resume' | 'stop') {
    if (!selected) {
      return
    }
    setBusy(true)
    try {
      if (kind === 'pause') {
        await api.pauseAgentTask(selected.id)
      } else if (kind === 'resume') {
        await api.resumeAgentTask(selected.id)
      } else {
        await api.stopAgentTask(selected.id)
      }
      setSelected(await api.agentTask(selected.id))
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    } finally {
      setBusy(false)
    }
  }

  const snap = governor?.snapshot
  const gpu = snap?.gpus[0]

  return (
    <section className="page">
      <header className="page-header">
        <h1>Persistence Mode</h1>
        <p>{t.agent.intro}</p>
      </header>
      {error ? <div className="banner error">{error}</div> : null}

      <div className="grid two">
        <article className="card form-card">
          <h2>{t.agent.permissions}</h2>
          <label>
            {t.agent.workspace}
            <input value={workspace} onChange={(event) => setWorkspace(event.target.value)} />
          </label>
          <p className="muted">
            {permissions?.roots.length
              ? `${t.agent.roots}: ${permissions.roots.join(', ')}`
              : t.agent.noRoots}
          </p>
          <button type="button" disabled={busy} onClick={() => void saveWorkspace()}>
            {t.agent.savePermissions}
          </button>
        </article>
        <article className="card form-card">
          <h2>{t.agent.governor}</h2>
          <label>
            {t.agent.mode}
            <select
              value={mode}
              onChange={(event) => {
                setMode(event.target.value)
                setModeDirty(true)
              }}
            >
              <option value="passive">{t.agent.passive}</option>
              <option value="adaptive">{t.agent.adaptive}</option>
              <option value="performance">{t.agent.performance}</option>
              <option value="dominance">{t.agent.dominance}</option>
              <option value="custom">{t.agent.custom}</option>
            </select>
          </label>
          <p className="muted">{t.agent.dominanceNote}</p>
          <button type="button" disabled={busy} onClick={() => void saveMode()}>
            {t.agent.saveMode}
          </button>
          {snap ? (
            <dl className="specs">
              <div>
                <dt>RAM</dt>
                <dd>
                  {formatBytes(snap.memory_available_bytes)} free / {formatBytes(snap.memory_total_bytes)}
                </dd>
              </div>
              <div>
                <dt>GPU</dt>
                <dd>
                  {gpu
                    ? `${formatBytes(gpu.vram_free_bytes)} free · ${gpu.temperature_c ?? '—'} °C`
                    : '—'}
                </dd>
              </div>
              <div>
                <dt>{t.agent.pressure}</dt>
                <dd>{governor?.pressure}</dd>
              </div>
            </dl>
          ) : null}
        </article>
      </div>

      <article className="card form-card">
        <h2>{t.agent.newTask}</h2>
        <label>
          {t.agent.goal}
          <textarea rows={3} value={goal} onChange={(event) => setGoal(event.target.value)} />
        </label>
        <p className="muted">{ru?'Агент проверяет критерии, сохраняет состояние и может продолжить позже.':'The agent verifies acceptance checks, saves its state and can resume later.'}</p>
        <label>{ru?'Файл, который должен быть создан (относительно рабочей папки)':'Expected output file (relative to workspace)'}<input value={targetFile} onChange={e=>setTargetFile(e.target.value)} placeholder="result.txt"/></label>
        <label>{ru?'Ожидаемый текст внутри (необязательно)':'Expected text inside (optional)'}<input value={requiredText} onChange={e=>setRequiredText(e.target.value)}/></label>
        <button type="button" className="secondary" onClick={()=>setCustomCriteria(!customCriteria)}>{ru?'Расширенные критерии (JSON)':'Advanced checks (JSON)'}</button>
        {customCriteria && <label>{t.agent.acceptance}<textarea rows={3} value={acceptance} onChange={(event) => setAcceptance(event.target.value)} /></label>}
        <label>
          {t.agent.planner}
          <select value={planner} onChange={(event) => setPlanner(event.target.value as 'llm' | 'scripted')}>
            <option value="llm">{t.agent.llmPlanner}</option>
            <option value="scripted">{t.agent.scriptedPlanner}</option>
          </select>
        </label>
        <label>
          {t.chat.model}
          <select value={modelId} onChange={(event) => setModelId(event.target.value)}>
            <option value="">{t.chat.selectModel}</option>
            {models.map((model) => (
              <option key={model.id} value={model.id}>
                {model.name}
              </option>
            ))}
          </select>
        </label>
        <div className="toolbar">
          <button type="button" disabled={busy} onClick={() => void createAndRun()}>
            {t.agent.run}
          </button>
          <button type="button" className="secondary" disabled={!selected || busy} onClick={() => void control('pause')}>
            {t.agent.pause}
          </button>
          <button type="button" className="secondary" disabled={!selected || busy} onClick={() => void control('resume')}>
            {t.agent.resume}
          </button>
          <button type="button" className="secondary" disabled={!selected || busy} onClick={() => void control('stop')}>
            {t.agent.stop}
          </button>
        </div>
      </article>

      <div className="grid two">
        <article className="card">
          <h2>{t.agent.tasks}</h2>
          <div className="conversation-list">
            {tasks.map((task) => (
              <button
                key={task.id}
                type="button"
                className={selected?.id === task.id ? 'conversation active' : 'conversation'}
                onClick={() => {
                  void api.agentTask(task.id).then(setSelected)
                }}
              >
                <strong>{task.title}</strong>
                <span>
                  {task.status} · #{task.id}
                </span>
              </button>
            ))}
          </div>
        </article>
        <article className="card">
          <h2>{t.agent.logs}</h2>
          {selected ? (
            <>
              <p>
                {t.agent.objective}: {selected.goal}
              </p>
              <p>
                {selected.status} · {t.agent.iteration} {selected.iteration}
              </p>
              <p className="muted">
                {t.agent.progress}: {(selected.logs ?? []).slice(-1)[0]?.message || selected.status}
              </p>
              <p className="muted">
                {t.agent.retries}: {selected.iteration}
              </p>
              <p className="muted">
                {t.agent.verification}: {JSON.stringify(selected.acceptance)}
              </p>
              <p className="muted">
                {t.agent.progress}:{' '}
                {((selected.checkpoint?.observations as Array<{ action?: { action?: string } }> | undefined) ?? [])
                  .map((item) => item.action?.action)
                  .filter(Boolean)
                  .join(' → ') || selected.status}
              </p>
              <ul className="plain-list">
                {(selected.logs ?? [])
                  .filter((item) => item.kind === 'tool' || item.kind === 'verification')
                  .slice(-8)
                  .map((item, index) => (
                    <li key={`${item.created_at}-${index}`}>{item.message}</li>
                  ))}
              </ul>
              {selected.last_error ? <p className="error-text">{selected.last_error}</p> : null}
              <pre className="log-view">
                {(selected.logs ?? [])
                  .map((item) => `${item.created_at ?? ''} [${item.kind}] ${item.message}`)
                  .join('\n') || t.agent.noLogs}
              </pre>
            </>
          ) : (
            <p className="muted">{t.agent.noTask}</p>
          )}
        </article>
      </div>
    </section>
  )
}
