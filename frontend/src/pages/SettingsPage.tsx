import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { AgentPermissions, AppSettings, LanguageCode, ThemeName } from '../api/types'
import { useAppState } from '../state/AppState'

export function SettingsPage() {
  const { t, settings, saveSettings } = useAppState()
  const [draft, setDraft] = useState<AppSettings | null>(settings)
  const [permissions, setPermissions] = useState<AgentPermissions | null>(null)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    setDraft(settings)
  }, [settings])

  useEffect(() => {
    void api.agentPermissions().then(setPermissions).catch(() => undefined)
  }, [])

  if (!draft) {
    return <section className="page">{t.status.connecting}</section>
  }

  async function onSave() {
    if (!draft) {
      return
    }
    try {
      await saveSettings({
        theme: draft.theme,
        language: draft.language,
        ui_scale: draft.ui_scale,
        ui_mode: draft.ui_mode,
        preview_quality: draft.preview_quality,
        speak_replies: draft.speak_replies,
        auto_unload_models: draft.auto_unload_models,
        prefer_gpu: draft.prefer_gpu,
        minimize_to_tray: draft.minimize_to_tray,
        close_to_tray: draft.close_to_tray,
        models_dir: draft.models_dir,
      })
      try {
        const { invoke } = await import('@tauri-apps/api/core')
        await invoke('set_tray_behavior', {
          minimizeToTray: draft.minimize_to_tray,
          closeToTray: draft.close_to_tray,
        })
      } catch {
        // Browser development mode has no tray.
      }
      setSaved(true)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    }
  }

  return (
    <section className="page">
      <header className="page-header">
        <h1>{t.settings.title}</h1>
      </header>
      <article className="card form-card">
        <label>
          {t.settings.mode}
          <select value={draft.ui_mode} onChange={(event) => setDraft({ ...draft, ui_mode: event.target.value as 'simple' | 'advanced' })}>
            <option value="simple">{t.mode.simple}</option>
            <option value="advanced">{t.mode.advanced}</option>
          </select>
        </label>
        <label>
          {t.settings.theme}
          <select value={draft.theme} onChange={(event) => setDraft({ ...draft, theme: event.target.value as ThemeName })}>
            <option value="dark">{t.settings.dark}</option>
            <option value="light">{t.settings.light}</option>
          </select>
        </label>
        <label>
          {t.settings.language}
          <select value={draft.language} onChange={(event) => setDraft({ ...draft, language: event.target.value as LanguageCode })}>
            <option value="en">{t.settings.english}</option>
            <option value="ru">{t.settings.russian}</option>
          </select>
        </label>
        <label>
          {t.settings.scale}: {draft.ui_scale.toFixed(2)}
          <input type="range" min="0.8" max="1.6" step="0.05" value={draft.ui_scale} onChange={(event) => setDraft({ ...draft, ui_scale: Number(event.target.value) })} />
        </label>
        <label>
          {t.settings.preview}
          <select
            value={draft.preview_quality}
            onChange={(event) => setDraft({ ...draft, preview_quality: event.target.value as AppSettings['preview_quality'] })}
          >
            <option value="off">{t.settings.previewOff}</option>
            <option value="economy">{t.settings.previewEconomy}</option>
            <option value="balanced">{t.settings.previewBalanced}</option>
            <option value="high">{t.settings.previewHigh}</option>
          </select>
        </label>
        <label>
          {t.settings.modelsDir}
          <input value={draft.models_dir} onChange={(event) => setDraft({ ...draft, models_dir: event.target.value })} />
        </label>
        <label className="checkbox">
          <input type="checkbox" checked={draft.speak_replies} onChange={(event) => setDraft({ ...draft, speak_replies: event.target.checked })} />
          {t.settings.speakReplies}
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={permissions?.levels?.internet === 'allow_project'}
            onChange={(event) =>
              void api.updateAgentPermissions({ levels: { internet: event.target.checked ? 'allow_project' : 'deny' } }).then(setPermissions)
            }
          />
          {t.settings.allowInternet}
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={permissions?.levels?.image_generate === 'allow_project'}
            onChange={(event) =>
              void api
                .updateAgentPermissions({ levels: { image_generate: event.target.checked ? 'allow_project' : 'deny' } })
                .then(setPermissions)
            }
          />
          {t.settings.allowImages}
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={permissions?.levels?.computer_observe === 'allow_project'}
            onChange={(event) =>
              void api
                .updateAgentPermissions({ levels: { computer_observe: event.target.checked ? 'allow_project' : 'deny' } })
                .then(setPermissions)
            }
          />
          {t.settings.allowComputer}
        </label>
        <label className="checkbox">
          <input type="checkbox" checked={draft.auto_unload_models} onChange={(event) => setDraft({ ...draft, auto_unload_models: event.target.checked })} />
          {t.settings.autoUnload}
        </label>
        {draft.ui_mode === 'advanced' ? (
          <>
            <label className="checkbox">
              <input type="checkbox" checked={draft.prefer_gpu} onChange={(event) => setDraft({ ...draft, prefer_gpu: event.target.checked })} />
              {t.settings.preferGpu}
            </label>
            <label className="checkbox">
              <input type="checkbox" checked={draft.minimize_to_tray} onChange={(event) => setDraft({ ...draft, minimize_to_tray: event.target.checked })} />
              {t.settings.minimizeToTray}
            </label>
            <label className="checkbox">
              <input type="checkbox" checked={draft.close_to_tray} onChange={(event) => setDraft({ ...draft, close_to_tray: event.target.checked })} />
              {t.settings.closeToTray}
            </label>
          </>
        ) : null}
        <button type="button" onClick={() => void onSave()}>
          {t.settings.save}
        </button>
        {saved ? <p className="ok">{t.settings.saved}</p> : null}
        {error ? <p className="error-text">{error}</p> : null}
      </article>
    </section>
  )
}
