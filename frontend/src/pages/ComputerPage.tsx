import { useEffect, useState } from 'react'
import { api, apiBase } from '../api/client'
import { useAppState } from '../state/AppState'

const MODES = ['disabled', 'observer', 'assisted', 'application_scoped', 'autonomous', 'custom'] as const

export function ComputerPage() {
  const { t, backendOnline, settings } = useAppState()
  const [status, setStatus] = useState<Record<string, unknown> | null>(null)
  const [mode, setMode] = useState('disabled')
  const [error, setError] = useState<string | null>(null)
  const [hasShot, setHasShot] = useState(false)
  const [observe, setObserve] = useState<Record<string, unknown> | null>(null)
  const [launchPath, setLaunchPath] = useState('C:\\Windows\\System32\\notepad.exe')
  const [typed, setTyped] = useState('ASNAM computer use test')

  async function refresh() {
    const next = await api.computerStatus()
    setStatus(next)
    setMode(String(next.mode || 'disabled'))
  }

  useEffect(() => {
    if (!backendOnline) {
      return
    }
    void refresh().catch((err: unknown) => {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    })
  }, [backendOnline])

  useEffect(() => {
    if (!backendOnline || settings?.preview_quality === 'off' || mode === 'disabled') {
      return
    }
    const interval = settings?.preview_quality === 'economy' ? 2500 : settings?.preview_quality === 'high' ? 700 : 1400
    const timer = window.setInterval(() => {
      void api
        .computerPreview()
        .then(() => setHasShot(true))
        .catch(() => undefined)
      void refresh().catch(() => undefined)
    }, interval)
    return () => window.clearInterval(timer)
  }, [backendOnline, settings?.preview_quality, mode])

  async function saveMode(nextMode: string) {
    try {
      await api.updateComputerPolicy({ mode: nextMode })
      await refresh()
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    }
  }

  async function allowAndObserve() {
    try {
      await api.updateAgentPermissions({
        levels: { computer_observe: 'allow_project', computer_control: 'allow_project', external_apps: 'allow_project' },
      })
      if (mode === 'disabled') {
        await api.updateComputerPolicy({ mode: 'application_scoped', allowed_apps: ['notepad.exe', 'C:\\Windows\\System32\\notepad.exe'] })
      }
      const permissions = await api.agentPermissions()
      const payload = await api.computerObserve({ approved: permissions.levels?.computer_observe === 'ask' })
      setObserve(payload)
      await refresh()
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    }
  }

  const history = (status?.history as Array<{ at: string; action: string }> | undefined) ?? []
  const cursor = (status?.cursor ?? {}) as { x?: number; y?: number }
  const foreground = (observe?.foreground ?? {}) as { title?: string; process?: string }

  return (
    <section className="page">
      <header className="page-header">
        <h1>{t.computer.title}</h1>
        <p>{t.computer.intro}</p>
      </header>
      {error ? <div className="banner error">{error}</div> : null}
      <div className={`banner ${status?.active ? 'error' : ''}`}>
        {status?.active ? t.computer.active : t.computer.idle}
        {status?.suspended ? ` · ${t.computer.suspended}` : ''}
        {status?.emergency ? ` · ${t.computer.emergency}` : ''}
      </div>
      <div className="grid two">
        <article className="card form-card">
          <label>
            {t.computer.mode}
            <select value={mode} onChange={(event) => void saveMode(event.target.value)}>
              {MODES.map((item) => (
                <option key={item} value={item}>
                  {item}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t.computer.launch}
            <input value={launchPath} onChange={(event) => setLaunchPath(event.target.value)} />
          </label>
          <label>
            {t.computer.typeText}
            <input value={typed} onChange={(event) => setTyped(event.target.value)} />
          </label>
          <div className="toolbar wrap">
            <button type="button" onClick={() => void allowAndObserve()}>
              {t.computer.observe}
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() =>
                void api
                  .computerLaunch({ path: launchPath, approved: true })
                  .then(() => refresh())
                  .catch((err: unknown) => setError(err instanceof Error ? err.message : t.errors.loadFailed))
              }
            >
              {t.computer.launch}
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() =>
                void api
                  .computerType({ text: typed, approved: true })
                  .then(() => refresh())
                  .catch((err: unknown) => setError(err instanceof Error ? err.message : t.errors.loadFailed))
              }
            >
              {t.computer.typeText}
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() =>
                void api
                  .computerScreenshot({ approved: true })
                  .then(() => {
                    setHasShot(true)
                    return refresh()
                  })
                  .catch((err: unknown) => {
                    setError(err instanceof Error ? err.message : t.errors.loadFailed)
                  })
              }
            >
              {t.computer.screenshot}
            </button>
            <button type="button" className="secondary" onClick={() => void api.computerPause().then(() => refresh())}>
              {t.computer.pause}
            </button>
            <button type="button" className="secondary" onClick={() => void api.computerResume().then(() => refresh())}>
              {t.computer.resume}
            </button>
            <button type="button" className="secondary" onClick={() => void api.computerStop().then(() => refresh())}>
              {t.computer.stop}
            </button>
          </div>
          <p className="muted">{t.computer.hotkey}</p>
        </article>
        <article className="card">
          <h2>{t.computer.preview}</h2>
          <p>
            {t.computer.window}: {foreground.title || t.computer.noWindow}
          </p>
          <p className="muted">
            {t.computer.cursor}: {cursor.x ?? '—'}, {cursor.y ?? '—'}
          </p>
          {hasShot ? <img className="image-preview" src={`${apiBase()}/api/preview/computer/image?ts=${Date.now()}`} alt="" /> : null}
          <h2>{t.computer.history}</h2>
          <pre className="log-view">{history.map((item) => `${item.at} ${item.action}`).join('\n') || t.computer.noHistory}</pre>
        </article>
      </div>
    </section>
  )
}
