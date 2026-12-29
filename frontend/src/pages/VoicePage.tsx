import { useEffect, useState } from 'react'
import { api, apiBase } from '../api/client'
import { useAppState } from '../state/AppState'

export function VoicePage() {
  const { t, backendOnline, settings } = useAppState()
  const [status, setStatus] = useState<Record<string, unknown> | null>(null)
  const [text, setText] = useState('ASNAM AI Studio speaks locally.')
  const [language, setLanguage] = useState('auto')
  const [format, setFormat] = useState<'wav' | 'ogg'>('wav')
  const [rate, setRate] = useState(0)
  const [nativeMode, setNativeMode] = useState(true)
  const [characterMode, setCharacterMode] = useState(false)
  const [characterName, setCharacterName] = useState('')
  const [profilesSaved, setProfilesSaved] = useState(false)
  const [result, setResult] = useState<Record<string, unknown> | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!backendOnline) {
      return
    }
    void api.voiceStatus().then(setStatus).catch((err: unknown) => {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    })
    void api
      .voiceProfiles()
      .then((payload) => {
        setNativeMode(payload.native_language_mode !== false)
        setCharacterMode(Boolean(payload.character_voice_mode))
      })
      .catch(() => undefined)
  }, [backendOnline, t.errors.loadFailed])

  async function speak(narrate = false) {
    try {
      const payload = {
        text,
        language: nativeMode ? language : language === 'auto' ? 'en' : language,
        format,
        rate,
      }
      setResult(narrate ? await api.voiceNarrate(payload) : await api.voiceSynthesize(payload))
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    }
  }

  async function saveProfiles() {
    try {
      await api.updateVoiceProfiles({
        native_language_mode: nativeMode,
        character_voice_mode: characterMode,
        default_language: language,
      })
      setProfilesSaved(true)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    }
  }

  const engines = (status?.engines as Array<{ id: string; available: boolean; license?: string }> | undefined) ?? []
  const piperModels = ((status?.engines as Array<{ id: string; models?: string[] }> | undefined) ?? []).find((item) => item.id === 'piper')
    ?.models ?? []
  const hasJapanese = piperModels.some((item) => /(?:^|[\\/])ja[_-]/i.test(item))

  return (
    <section className="page">
      <header className="page-header">
        <h1>{t.voice.title}</h1>
        <p>{t.voice.intro}</p>
      </header>
      {error ? <div className="banner error">{error}</div> : null}
      <div className="grid two">
        <article className="card form-card">
          <label>
            {t.voice.text}
            <textarea value={text} onChange={(event) => setText(event.target.value)} rows={5} />
          </label>
          <label>
            {t.voice.language}
            <select value={language} onChange={(event) => setLanguage(event.target.value)}>
              <option value="auto">{t.voice.auto}</option>
              <option value="en">English</option>
              <option value="ru">Русский</option>
              <option value="ja">日本語</option>
            </select>
          </label>
          <label>
            {t.voice.format}
            <select value={format} onChange={(event) => setFormat(event.target.value as 'wav' | 'ogg')}>
              <option value="wav">WAV</option>
              <option value="ogg">OGG</option>
            </select>
          </label>
          <label className="checkbox">
            <input type="checkbox" checked={nativeMode} onChange={(event) => setNativeMode(event.target.checked)} />
            {t.voice.nativeMode}
          </label>
          {settings?.ui_mode === 'advanced' ? (
            <>
              <label>
                {t.voice.rate}: {rate}
                <input type="range" min="-10" max="10" value={rate} onChange={(event) => setRate(Number(event.target.value))} />
              </label>
              <label className="checkbox">
                <input type="checkbox" checked={characterMode} onChange={(event) => setCharacterMode(event.target.checked)} />
                {t.voice.characterMode}
              </label>
              {characterMode ? (
                <label>
                  {t.voice.characterName}
                  <input value={characterName} onChange={(event) => setCharacterName(event.target.value)} />
                </label>
              ) : null}
            </>
          ) : null}
          <div className="toolbar wrap">
            <button type="button" onClick={() => void speak(false)}>
              {t.voice.speak}
            </button>
            <button type="button" className="secondary" onClick={() => void speak(true)}>
              {t.voice.narrate}
            </button>
            <button type="button" className="secondary" onClick={() => void saveProfiles()}>
              {t.voice.saveProfiles}
            </button>
          </div>
          {profilesSaved ? <p className="ok">{t.voice.profilesSaved}</p> : null}
          {!hasJapanese ? <p className="muted">{t.voice.japaneseMissing}</p> : null}
          {result ? (
            <>
              <p className="muted">{String(result.path || '')}</p>
              <audio controls src={`${apiBase()}/api/voice/audio?path=${encodeURIComponent(String(result.path || ''))}`} />
              <a className="secondary-link" href={`${apiBase()}/api/voice/audio?path=${encodeURIComponent(String(result.path || ''))}`} download>
                {t.voice.export}
              </a>
            </>
          ) : null}
        </article>
        <article className="card">
          <h2>{t.voice.engines}</h2>
          <ul className="plain-list">
            {engines.map((engine) => (
              <li key={engine.id}>
                {engine.id}: {engine.available ? t.voice.ready : t.voice.missing}
                {settings?.ui_mode === 'advanced' && engine.license ? ` · ${engine.license}` : ''}
              </li>
            ))}
          </ul>
          <p className="muted">{t.voice.fallback}</p>
        </article>
      </div>
    </section>
  )
}
