import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { AgentPermissions, PermissionLevel } from '../api/types'
import { useAppState } from '../state/AppState'

const KEYS = [
  'filesystem',
  'terminal',
  'internet',
  'downloads',
  'image_generate',
  'image_edit',
  'model_download',
  'training',
  'external_apps',
  'external_upload',
  'execute_downloaded',
  'computer_observe',
  'computer_control',
  'microphone',
] as const

export function PermissionsPage() {
  const { t, backendOnline } = useAppState()
  const [permissions, setPermissions] = useState<AgentPermissions | null>(null)
  const [levels, setLevels] = useState<Record<string, PermissionLevel>>({})
  const [workspace, setWorkspace] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)

  async function refresh() {
    const next = await api.agentPermissions()
    setPermissions(next)
    setLevels(next.levels ?? {})
    if (next.roots[0]) {
      setWorkspace(next.roots[0])
    }
  }

  useEffect(() => {
    if (!backendOnline) {
      return
    }
    void refresh().catch((err: unknown) => {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    })
  }, [backendOnline])

  async function save() {
    setBusy(true)
    try {
      const next = await api.updateAgentPermissions({ roots: workspace.trim() ? [workspace.trim()] : [], levels })
      setPermissions(next)
      setLevels(next.levels ?? {})
      setSaved(true)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="page">
      <header className="page-header">
        <h1>{t.permissions.title}</h1>
        <p>{t.permissions.intro}</p>
      </header>
      {error ? <div className="banner error">{error}</div> : null}
      {saved ? <div className="banner ok">{t.permissions.saved}</div> : null}
      <article className="card form-card">
        <label>
          {t.agent.workspace}
          <input value={workspace} onChange={(event) => setWorkspace(event.target.value)} />
        </label>
        <p className="muted">
          {permissions?.roots.length ? `${t.agent.roots}: ${permissions.roots.join(', ')}` : t.agent.noRoots}
        </p>
      </article>
      <article className="card">
        <h2>{t.permissions.controls}</h2>
        <p className="muted">{t.permissions.explicit}</p>
        <div className="permission-list">
          {KEYS.map((key) => (
            <label key={key} className="permission-row">
              <span>{t.permissions.keys[key]}</span>
              <select
                value={levels[key] ?? 'deny'}
                onChange={(event) =>
                  setLevels((current) => ({ ...current, [key]: event.target.value as PermissionLevel }))
                }
              >
                <option value="deny">{t.permissions.deny}</option>
                <option value="ask">{t.permissions.ask}</option>
                <option value="allow_project">{t.permissions.allow}</option>
              </select>
            </label>
          ))}
        </div>
        <button type="button" disabled={busy} onClick={() => void save()}>
          {t.permissions.save}
        </button>
      </article>
    </section>
  )
}
