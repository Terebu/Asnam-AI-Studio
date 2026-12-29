import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { StudioTask, TaskCenterPayload } from '../api/types'
import { formatBytes } from '../lib/format'
import { useAppState } from '../state/AppState'

function TaskList({
  title,
  items,
  empty,
  onCancel,
  onPause,
  onResume,
  onSelect,
}: {
  title: string
  items: StudioTask[]
  empty: string
  onCancel: (task: StudioTask) => void
  onPause: (task: StudioTask) => void
  onResume: (task: StudioTask) => void
  onSelect: (task: StudioTask) => void
}) {
  return (
    <article className="card">
      <h2>{title}</h2>
      {items.length === 0 ? <p className="muted">{empty}</p> : null}
      <div className="task-list">
        {items.map((task) => (
          <div key={`${task.kind}-${task.id}`} className="task-item">
            <button type="button" className="conversation" onClick={() => onSelect(task)}>
              <strong>{task.title}</strong>
              <span>
                {task.kind} · {task.status} · {task.progress}%
              </span>
              <span>{task.message}</span>
            </button>
            <div className="toolbar">
              {task.supports_pause && task.active ? (
                <button type="button" className="secondary" onClick={() => onPause(task)}>
                  Pause
                </button>
              ) : null}
              {task.supports_resume && (task.status === 'paused' || task.status === 'interrupted') ? (
                <button type="button" className="secondary" onClick={() => onResume(task)}>
                  Resume
                </button>
              ) : null}
              {task.active || task.status === 'paused' ? (
                <button type="button" className="secondary" onClick={() => onCancel(task)}>
                  Cancel
                </button>
              ) : null}
            </div>
          </div>
        ))}
      </div>
    </article>
  )
}

export function TasksPage() {
  const { t, backendOnline } = useAppState()
  const [payload, setPayload] = useState<TaskCenterPayload | null>(null)
  const [selected, setSelected] = useState<StudioTask | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function refresh() {
    const next = await api.tasks()
    setPayload(next)
    if (selected) {
      const match = next.tasks.find((item) => item.id === selected.id && item.kind === selected.kind)
      if (match && match.id < 1_000_000) {
        setSelected(await api.task(match.id))
      } else if (match) {
        setSelected(match)
      }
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
    }, 1500)
    return () => window.clearInterval(timer)
  }, [backendOnline, selected?.id])

  async function run(action: () => Promise<unknown>) {
    try {
      await action()
      await refresh()
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    }
  }

  const resources = payload?.resources ?? {}

  return (
    <section className="page">
      <header className="page-header">
        <h1>{t.tasks.title}</h1>
        <p>{t.tasks.intro}</p>
      </header>
      {error ? <div className="banner error">{error}</div> : null}
      <article className="card">
        <h2>{t.tasks.resources}</h2>
        <p className="muted">{payload?.gpu_slot}</p>
        <dl className="metric-grid">
          <div>
            <dt>CPU</dt>
            <dd>{typeof resources.cpu_percent === 'number' ? `${resources.cpu_percent}%` : '—'}</dd>
          </div>
          <div>
            <dt>RAM</dt>
            <dd>
              {typeof resources.memory_available_bytes === 'number'
                ? formatBytes(resources.memory_available_bytes)
                : '—'}
            </dd>
          </div>
          <div>
            <dt>VRAM free</dt>
            <dd>
              {typeof resources.vram_free_bytes === 'number' ? formatBytes(resources.vram_free_bytes) : '—'}
            </dd>
          </div>
          <div>
            <dt>GPU slot</dt>
            <dd>{String(resources.gpu_holder ?? 'idle')}</dd>
          </div>
        </dl>
      </article>
      <div className="grid two">
        <TaskList
          title={t.tasks.active}
          items={payload?.groups.active ?? []}
          empty={t.tasks.emptyActive}
          onCancel={(task) => void run(() => (task.agent_task_id ? api.stopAgentTask(task.agent_task_id) : api.cancelTask(task.id)))}
          onPause={(task) => void run(() => (task.agent_task_id ? api.pauseAgentTask(task.agent_task_id) : api.pauseTask(task.id)))}
          onResume={(task) => void run(() => (task.agent_task_id ? api.resumeAgentTask(task.agent_task_id) : api.resumeTask(task.id)))}
          onSelect={setSelected}
        />
        <TaskList
          title={t.tasks.queued}
          items={[...(payload?.groups.queued ?? []), ...(payload?.groups.paused ?? [])]}
          empty={t.tasks.emptyQueued}
          onCancel={(task) => void run(() => (task.agent_task_id ? api.stopAgentTask(task.agent_task_id) : api.cancelTask(task.id)))}
          onPause={(task) => void run(() => (task.agent_task_id ? api.pauseAgentTask(task.agent_task_id) : api.pauseTask(task.id)))}
          onResume={(task) => void run(() => (task.agent_task_id ? api.resumeAgentTask(task.agent_task_id) : api.resumeTask(task.id)))}
          onSelect={setSelected}
        />
        <TaskList
          title={t.tasks.completed}
          items={payload?.groups.completed ?? []}
          empty={t.tasks.emptyCompleted}
          onCancel={(task) => void run(() => api.cancelTask(task.id))}
          onPause={(task) => void run(() => api.pauseTask(task.id))}
          onResume={(task) => void run(() => api.resumeTask(task.id))}
          onSelect={setSelected}
        />
        <TaskList
          title={t.tasks.failed}
          items={payload?.groups.failed ?? []}
          empty={t.tasks.emptyFailed}
          onCancel={(task) => void run(() => api.cancelTask(task.id))}
          onPause={(task) => void run(() => api.pauseTask(task.id))}
          onResume={(task) => void run(() => api.resumeTask(task.id))}
          onSelect={setSelected}
        />
      </div>
      {selected ? (
        <article className="card">
          <h2>{selected.title}</h2>
          <p>
            {selected.kind} · {selected.status} · {selected.progress}%
          </p>
          <p>{selected.message}</p>
          {selected.error ? <p className="error-text">{selected.error}</p> : null}
          {selected.partial_text ? <pre className="log-view">{selected.partial_text}</pre> : null}
          <h3>{t.tasks.logs}</h3>
          <pre className="log-view">
            {(selected.logs ?? []).map((item) => `${item.created_at ?? ''} ${item.level} ${item.message}`).join('\n') ||
              t.tasks.noLogs}
          </pre>
        </article>
      ) : null}
    </section>
  )
}
