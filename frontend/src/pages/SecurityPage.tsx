import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { useAppState } from '../state/AppState'

export function SecurityPage() {
  const { t, backendOnline } = useAppState()
  const [status, setStatus] = useState<Record<string, unknown> | null>(null)
  const [storage, setStorage] = useState<Record<string, unknown> | null>(null)
  const [audit, setAudit] = useState<Record<string, unknown> | null>(null)
  const [plugins, setPlugins] = useState<Record<string, unknown> | null>(null)
  const [scanPath, setScanPath] = useState('')
  const [error, setError] = useState<string | null>(null)

  async function refresh() {
    const [nextStatus, nextStorage, nextPlugins] = await Promise.all([
      api.securityStatus(),
      api.storageStatus(),
      api.plugins(),
    ])
    setStatus(nextStatus)
    setStorage(nextStorage)
    setPlugins(nextPlugins)
  }

  useEffect(() => {
    if (!backendOnline) {
      return
    }
    void refresh().catch((err: unknown) => {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    })
  }, [backendOnline])

  async function scan() {
    try {
      setAudit(await api.scanFile(scanPath))
      await refresh()
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    }
  }

  async function runAudit(kind: string) {
    try {
      const permissions = await api.agentPermissions()
      const workspace = permissions.roots[0]
      if (!workspace) throw new Error('Select an authorized workspace in Permissions first.')
      setAudit(await api.runAudit({ kind, workspace }))
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    }
  }

  const events = (status?.audit as Array<{ id: number; severity: string; message: string }> | undefined) ?? []

  return (
    <section className="page">
      <header className="page-header">
        <h1>{t.security.title}</h1>
        <p>{t.security.intro}</p>
      </header>
      {error ? <div className="banner error">{error}</div> : null}
      <div className="grid two">
        <article className="card form-card">
          <h2>{t.security.scan}</h2>
          <label>
            {t.security.path}
            <input value={scanPath} onChange={(event) => setScanPath(event.target.value)} />
          </label>
          <button type="button" onClick={() => void scan()}>
            {t.security.scan}
          </button>
          <p className="muted">{t.security.neverExecute}</p>
          <div className="toolbar">
            {['minimal', 'standard', 'maximum', 'custom'].map((profile) => (
              <button key={profile} type="button" className="secondary" onClick={() => void api.updateSecurityProfile(profile).then(() => refresh())}>
                {profile}
              </button>
            ))}
          </div>
        </article>
        <article className="card">
          <h2>{t.security.storage}</h2>
          <pre className="log-view">{storage ? JSON.stringify(storage, null, 2) : '—'}</pre>
          <button type="button" className="secondary" onClick={() => void api.storageCleanup().then(() => refresh())}>
            {t.security.cleanup}
          </button>
        </article>
      </div>
      <article className="card">
        <h2>{t.security.auditor}</h2>
        <div className="toolbar">
          {['security', 'research', 'performance', 'visual'].map((kind) => (
            <button key={kind} type="button" className="secondary" onClick={() => void runAudit(kind)}>
              {kind}
            </button>
          ))}
        </div>
        {audit ? <pre className="log-view">{JSON.stringify(audit, null, 2)}</pre> : null}
      </article>
      <div className="grid two">
        <article className="card">
          <h2>{t.security.auditLog}</h2>
          <pre className="log-view">{events.map((item) => `[${item.severity}] ${item.message}`).join('\n') || t.security.noEvents}</pre>
        </article>
        <article className="card">
          <h2>{t.security.plugins}</h2>
          <pre className="log-view">{plugins ? JSON.stringify(plugins, null, 2) : '—'}</pre>
        </article>
      </div>
    </section>
  )
}
