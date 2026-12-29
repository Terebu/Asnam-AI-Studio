import { useEffect, useState } from 'react'
import { api, apiBase } from '../api/client'
import { useAppState } from '../state/AppState'

export function ResearchPage() {
  const { t, backendOnline } = useAppState()
  const [query, setQuery] = useState('RenPy official documentation')
  const [url, setUrl] = useState('https://www.renpy.org/doc/html/')
  const [status, setStatus] = useState<Record<string, unknown> | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function refresh() {
    setStatus(await api.researchStatus())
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
    }, 2000)
    return () => window.clearInterval(timer)
  }, [backendOnline])

  async function run(kind: 'search' | 'open' | 'save' | 'close') {
    setBusy(true)
    try {
      const permissions = await api.agentPermissions()
      if (kind !== 'close' && kind !== 'save' && permissions.levels?.internet === 'deny') {
        throw new Error(t.research.needPermission)
      }
      const approved = permissions.levels?.internet === 'ask'
      if (kind === 'search') {
        await api.researchSearch({ query, approved, headed: true })
      } else if (kind === 'open') {
        await api.researchOpen({ url, approved, headed: true })
      } else if (kind === 'save') {
        const last = (status?.last_state ?? {}) as Record<string, string>
        await api.researchSave({
          query,
          source_url: last.url || url,
          title: last.title || query,
          excerpt: last.excerpt || '',
        })
      } else {
        await api.researchClose()
      }
      await refresh()
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    } finally {
      setBusy(false)
    }
  }

  const last = (status?.last_state ?? {}) as Record<string, unknown>
  const logs = (status?.logs as Array<{ at: string; message: string }> | undefined) ?? []
  const notes = (status?.notes as Array<{ id: number; title: string; source_url: string; retrieved_at: string }> | undefined) ?? []
  const visited = (status?.visited as Array<{ url: string; title: string }> | undefined) ?? []

  return (
    <section className="page">
      <header className="page-header">
        <h1>{t.research.title}</h1>
        <p>{t.research.intro}</p>
      </header>
      {error ? <div className="banner error">{error}</div> : null}
      <div className="grid two">
        <article className="card form-card">
          <label>
            {t.research.query}
            <input value={query} onChange={(event) => setQuery(event.target.value)} />
          </label>
          <label>
            {t.research.url}
            <input value={url} onChange={(event) => setUrl(event.target.value)} />
          </label>
          <div className="toolbar wrap">
            <button
              type="button"
              className="secondary"
              onClick={() =>
                void api
                  .updateAgentPermissions({ levels: { internet: 'allow_project' } })
                  .then(() => setError(null))
                  .catch((err: unknown) => setError(err instanceof Error ? err.message : t.errors.loadFailed))
              }
            >
              {t.research.allow}
            </button>
            <button type="button" disabled={busy} onClick={() => void run('search')}>
              {t.research.search}
            </button>
            <button type="button" className="secondary" disabled={busy} onClick={() => void run('open')}>
              {t.research.open}
            </button>
            <button type="button" className="secondary" disabled={busy} onClick={() => void run('save')}>
              {t.research.save}
            </button>
            <button type="button" className="secondary" disabled={busy} onClick={() => void run('close')}>
              {t.research.close}
            </button>
          </div>
          <p className="muted">{t.research.untrusted}</p>
        </article>
        <article className="card">
          <h2>{t.research.browser}</h2>
          <p>{String(last.title || t.research.empty)}</p>
          <p className="muted">{String(status?.query || last.url || '')}</p>
          <p className="muted">{String(last.url || '')}</p>
          {last.screenshot ? (
            <img className="image-preview" src={`${apiBase()}/api/research/screenshot?ts=${Date.now()}`} alt={t.research.browser} />
          ) : null}
          {status?.download_progress && Object.keys(status.download_progress as object).length > 0 ? (
            <p className="muted">
              {t.research.download}: {String((status.download_progress as Record<string, unknown>).status || '')}{' '}
              {String((status.download_progress as Record<string, unknown>).bytes || '')}{' '}
              {String((status.download_progress as Record<string, unknown>).path || '')}
            </p>
          ) : null}
          <pre className="log-view">{String(last.excerpt || '')}</pre>
        </article>
      </div>
      <div className="grid two">
        <article className="card">
          <h2>{t.research.logs}</h2>
          <pre className="log-view">{logs.map((item) => `${item.at} ${item.message}`).join('\n') || t.research.noLogs}</pre>
        </article>
        <article className="card">
          <h2>{t.research.notes}</h2>
          <ul className="plain-list">
            {notes.map((note) => (
              <li key={note.id}>
                {note.title || note.source_url} · {note.retrieved_at}
              </li>
            ))}
          </ul>
          <h2>{t.research.visited}</h2>
          <ul className="plain-list">
            {visited.map((item, index) => (
              <li key={`${item.url}-${index}`}>{item.title || item.url}</li>
            ))}
          </ul>
        </article>
      </div>
    </section>
  )
}
