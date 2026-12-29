import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, apiBase } from '../api/client'
import type { EngineStatus, LocalModel } from '../api/types'
import { formatBytes } from '../lib/format'
import { useAppState } from '../state/AppState'

type ModelKind = 'llm' | 'image'
type ImageModel = { id: string; filename: string; size_bytes: number; format: string }
type Choice = {
  id: string; label: string; kind: ModelKind; size_bytes: number
  files: { filename: string; size_bytes: number }[]
}
type Catalog = { plan_id: string; repo: string; revision: string; license: string | null; choices: Choice[] }
type Download = {
  id: string; repo: string; label: string; kind: ModelKind; status: string
  total_bytes: number; downloaded_bytes: number; destination: string
  current_file: string; error: string | null; notes: string[]
}
type Manager = {
  image: ImageModel[]; recommended: { repo: string; kind: ModelKind; suggestion: string }[]
  destinations: Record<ModelKind, string>; free_bytes: number; downloads: Download[]
}
const activeStates = new Set(['queued', 'downloading', 'verifying', 'cancelling'])

async function modelApi<T>(path: string, payload?: object): Promise<T> {
  const response = await fetch(apiBase() + '/api/models/' + path, payload === undefined ? undefined : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
  })
  if (!response.ok) {
    const data = await response.json().catch(() => null) as { detail?: string } | null
    throw new Error(typeof data?.detail === 'string' ? data.detail : String(response.status) + ' ' + response.statusText)
  }
  return response.json() as Promise<T>
}

export function ModelsPage() {
  const { t, backendOnline, settings } = useAppState()
  const ru = settings?.language === 'ru'
  const tr = (en: string, russian: string) => ru ? russian : en
  const [modelsDir, setModelsDir] = useState('')
  const [local, setLocal] = useState<LocalModel[]>([])
  const [optional, setOptional] = useState<LocalModel[]>([])
  const [engine, setEngine] = useState<EngineStatus | null>(null)
  const [loadedId, setLoadedId] = useState<string | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [manager, setManager] = useState<Manager | null>(null)
  const [downloads, setDownloads] = useState<Download[]>([])
  const [repo, setRepo] = useState('')
  const [catalog, setCatalog] = useState<Catalog | null>(null)
  const [selectedId, setSelectedId] = useState('')
  const [fileSearch, setFileSearch] = useState('')
  const [consent, setConsent] = useState(false)
  const [looking, setLooking] = useState(false)
  const [starting, setStarting] = useState(false)
  const [managerError, setManagerError] = useState<string | null>(null)
  const [loadingInventory, setLoadingInventory] = useState(true)
  const finishedSeen = useRef(new Set<string>())
  const selected = catalog?.choices.find((item) => item.id === selectedId)
  const anyActive = downloads.some((item) => activeStates.has(item.status))

  async function refresh() {
    setLoadingInventory(true)
    try {
      const [payload, info] = await Promise.all([
        api.models(), modelApi<Manager>('manager'),
      ])
      setModelsDir(payload.models_dir)
      setLocal(payload.local)
      setOptional(payload.optional)
      setEngine(payload.engine)
      setLoadedId(payload.loaded_model_id)
      setManager(info)
      setDownloads(info.downloads)
      info.downloads.filter(item => item.status === 'completed').forEach(item => finishedSeen.current.add(item.id))
    } finally {
      setLoadingInventory(false)
    }
  }

  useEffect(() => {
    if (!backendOnline) return
    void refresh().catch((err: unknown) => setError(err instanceof Error ? err.message : t.errors.loadFailed))
  }, [backendOnline])

  useEffect(() => {
    if (!backendOnline) return
    let disposed = false
    const poll = async () => {
      try {
        const jobs = await modelApi<Download[]>('huggingface/downloads')
        if (disposed) return
        setDownloads(jobs)
        const completed = jobs.some(item => item.status === 'completed' && !finishedSeen.current.has(item.id))
        jobs.filter(item => item.status === 'completed').forEach(item => finishedSeen.current.add(item.id))
        if (completed) void refresh().catch(() => undefined)
      } catch {
        // Retain last visible progress during a temporary backend outage.
      }
    }
    void poll()
    const timer = window.setInterval(() => void poll(), 1500)
    return () => { disposed = true; window.clearInterval(timer) }
  }, [backendOnline])

  async function loadModel(model: LocalModel) {
    setBusyId(model.id)
    setError(null)
    try {
      await api.loadModel({
        model_id: model.id,
        backend: model.backend === 'ollama' || model.backend === 'lmstudio' ? model.backend : 'llama.cpp',
      })
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    } finally {
      setBusyId(null)
    }
  }

  async function unload() {
    setBusyId('unload')
    setError(null)
    try {
      await api.unloadModel()
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    } finally {
      setBusyId(null)
    }
  }

  async function inspect() {
    if (!repo.trim()) return
    setLooking(true)
    setManagerError(null)
    setCatalog(null)
    setSelectedId('')
    setConsent(false)
    setFileSearch('')
    try {
      const result = await modelApi<Catalog>('huggingface/inspect', { repo: repo.trim(), approved: true })
      setCatalog(result)
    } catch (err) {
      setManagerError(err instanceof Error ? err.message : t.errors.loadFailed)
    } finally {
      setLooking(false)
    }
  }

  async function startDownload() {
    if (!catalog || !selected || !consent || anyActive) return
    setStarting(true)
    setManagerError(null)
    try {
      const job = await modelApi<Download>('huggingface/download', {
        plan_id: catalog.plan_id, choice_id: selected.id, approved: true,
      })
      setDownloads(current => [job, ...current.filter(item => item.id !== job.id)])
      setConsent(false)
    } catch (err) {
      setManagerError(err instanceof Error ? err.message : t.errors.loadFailed)
    } finally {
      setStarting(false)
    }
  }

  async function cancelDownload(job: Download) {
    try {
      const response = await modelApi<Download>('huggingface/downloads/' + job.id + '/cancel', {})
      setDownloads(current => current.map(item => item.id === job.id ? response : item))
    } catch (err) {
      setManagerError(err instanceof Error ? err.message : t.errors.loadFailed)
    }
  }

  function stateName(status: string) {
    const labels: Record<string, [string, string]> = {
      queued: ['Queued', 'В очереди'], downloading: ['Downloading', 'Скачивание'],
      verifying: ['Checking hash and file format', 'Проверка хеша и формата'],
      completed: ['Installed', 'Установлено'], cancelling: ['Cancelling', 'Отмена'],
      cancelled: ['Cancelled', 'Отменено'], failed: ['Failed', 'Ошибка'],
    }
    return labels[status] ? tr(...labels[status]) : status
  }

  return (
    <section className="page">
      <header className="page-header">
        <h1>{tr('Models', 'Модели')}</h1>
        <p>{tr('Install and manage local language and image models. No cloud inference.', 'Установка и управление локальными языковыми и графическими моделями. Облачный ИИ не используется.')}</p>
      </header>
      {error ? <div className="banner error" role="alert">{error}</div> : null}
      {!backendOnline ? <div className="banner" role="status">{t.status.backendOffline}</div> : null}
      <article className="card">
        <h2>{tr('Installed language models', 'Установленные языковые модели')}</h2>
        <p className="muted">{modelsDir || '—'} · llama.cpp: {engine?.available ? t.models.engineFound : t.models.engineMissing}</p>
        <p>{tr('Active model', 'Активная модель')}: {local.find(item => item.id === loadedId)?.name ?? loadedId ?? t.models.noneLoaded}</p>
        <div className="toolbar">
          <button type="button" className="secondary" disabled={!backendOnline || loadingInventory} onClick={() => void refresh().catch(err => setError(String(err)))}>
            {loadingInventory ? t.status.connecting : t.models.refresh}
          </button>
          <button type="button" className="secondary" onClick={() => void unload()} disabled={!loadedId || busyId !== null}>
            {t.models.unload}
          </button>
        </div>
        {local.length === 0 && !loadingInventory ? <p className="muted">{t.models.empty}</p> : null}
        <div className="model-list">
          {local.map((model) => (
            <div key={model.id} className="model-item">
              <div>
                <strong>{model.name}</strong>
                <p className="muted">{model.filename} · {model.architecture} · {model.quantization ?? 'GGUF'} · {formatBytes(model.size_bytes)}</p>
                {!model.readable ? <p className="error-text">{model.error}</p> : null}
              </div>
              <button type="button" onClick={() => void loadModel(model)} disabled={!model.readable || busyId !== null || loadedId === model.id}>
                {loadedId === model.id ? t.models.loadedAction : t.models.load}
              </button>
            </div>
          ))}
        </div>
        {optional.length > 0 ? <><h3>{t.models.optional}</h3>
          <div className="model-list">{optional.map(model => (
            <div key={model.id} className="model-item"><div><strong>{model.name}</strong><p className="muted">{model.backend}</p></div>
              <button type="button" onClick={() => void loadModel(model)} disabled={busyId !== null}>{t.models.select}</button>
            </div>
          ))}</div></> : null}
      </article>
      <article className="card">
        <h2>{tr('Installed image checkpoints', 'Установленные графические модели')}</h2>
        <p className="muted">{manager?.destinations.image ?? '—'}</p>
        <div className="model-list">
          {manager?.image.map(model => <div className="model-item" key={model.id}><div>
            <strong>{model.filename}</strong><p className="muted">{formatBytes(model.size_bytes)} · {model.format}</p>
          </div></div>)}
        </div>
        {manager && manager.image.length === 0 ? <p className="muted">{tr('No image checkpoints installed.', 'Графические модели пока не установлены.')}</p> : null}
        <Link to="/image">{tr('Open image generation →', 'Открыть генерацию изображений →')}</Link>
      </article>
      <article className="card form-card">
        <h2>{tr('Get models from Hugging Face', 'Скачать модели с Hugging Face')}</h2>
        <p>{tr('Choose a public repository and inspect its verified model filenames and sizes. Files are downloaded locally; model code is never downloaded or run.', 'Выберите публичный репозиторий и посмотрите доступные файлы и размеры. Веса скачиваются локально; код моделей не скачивается и не запускается.')}</p>
        {manager ? <p className="muted">{tr('Free space', 'Свободно на диске')}: {formatBytes(manager.free_bytes)} · GGUF: {manager.destinations.llm}</p> : null}
        <p className="muted">{tr('For a 6 GB GPU and 16 GB RAM, choose a Q4 3B–7B GGUF or SD 1.5 checkpoint; actual compatibility depends on the model.', 'Для ВК 6 ГБ и ОЗУ 16 ГБ предпочтительны GGUF Q4 3B–7B или SD 1.5; совместимость зависит от модели.')}</p>
        {managerError ? <div className="banner error" role="alert">{managerError}</div> : null}
        <p className="muted">{tr('Internet, Downloads, and Model download must be enabled as Ask or Allow in ', 'Интернет, скачивание файлов и моделей должны быть разрешены или работать с запросом подтверждения в ')}
          <Link to="/permissions">{tr('Permissions', 'Разрешениях')}</Link>.
        </p>
        <label>{tr('Repository ID or Hugging Face model page URL', 'ID репозитория или ссылка на модель')}
          <input value={repo} disabled={looking} onChange={(event) => {
            setRepo(event.target.value); setCatalog(null); setSelectedId(''); setConsent(false)
          }} placeholder="Qwen/Qwen2.5-7B-Instruct-GGUF" />
        </label>
        {manager && <div className="toolbar wrap">{manager.recommended.map(item =>
          <button key={item.repo} type="button" className="secondary" disabled={looking}
            onClick={() => { setRepo(item.repo); setCatalog(null); setSelectedId(''); setConsent(false) }}>
            {item.repo.split('/').pop()} · {item.suggestion}
          </button>)}</div>}
        <button type="button" onClick={() => void inspect()} disabled={!backendOnline || looking || !repo.trim()}>
          {looking ? tr('Fetching catalog…', 'Загрузка списка…') : tr('Connect and inspect files', 'Подключиться и посмотреть файлы')}
        </button>
        {catalog && <>
          <p>{catalog.repo} · {tr('License', 'Лицензия')}: {catalog.license ?? tr('Not specified', 'Не указана')}
            {' · '}{tr('Revision', 'Версия')}: {catalog.revision.slice(0, 10)}</p>
          <p className="muted">{tr('Only public GGUF files and single-file Stable Diffusion Safetensors checkpoints with known size and SHA-256 are offered. Check the model license before downloading.', 'Показываются только публичные GGUF и цельные Stable Diffusion Safetensors с известным размером и SHA-256. Перед скачиванием ознакомьтесь с лицензией.')}</p>
          {catalog.choices.length === 0 ? <p className="banner">{tr('No compatible verifiable weights found in this repository.', 'Подходящие проверяемые веса не найдены.')}</p> : <>
            <label>{tr('Filter filenames (e.g. Q4_K_M)', 'Фильтр файлов (например, Q4_K_M)')}
              <input value={fileSearch} onChange={(event) => setFileSearch(event.target.value)} />
            </label>
            <label>{tr('Select a model', 'Выберите модель')}
              <select value={selectedId} onChange={(event) => { setSelectedId(event.target.value); setConsent(false) }}>
                <option value="">{tr('Choose a file or shard group…', 'Выберите файл или группу частей…')}</option>
                {catalog.choices.filter(item => item.id === selectedId || item.label.toLowerCase().includes(fileSearch.toLowerCase())).map(item =>
                  <option value={item.id} key={item.id}>{item.label} · {formatBytes(item.size_bytes)} · {item.kind === 'llm' ? 'GGUF' : 'SD'}</option>)}
              </select>
            </label>
            {selected && <div>
              <strong>{selected.label} · {formatBytes(selected.size_bytes)}</strong>
              <p>{tr('Destination', 'Папка')}: {manager?.destinations[selected.kind]} · {selected.files.length} {tr('file(s)', 'файл(ов)')}</p>
              <label>
                <span><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />
                  {' '}{tr('I approve this exact download and its size. I will review the model license and understand that weights remain untrusted.', 'Разрешаю скачать выбранные файлы этого размера. Проверю лицензию; веса остаются непроверенным содержимым.')}</span>
              </label>
              <button type="button" disabled={!consent || anyActive || starting || !backendOnline} onClick={() => void startDownload()}>
                {starting ? tr('Starting…', 'Запуск…') : anyActive ? tr('Another model is downloading', 'Уже идёт скачивание') : tr('Download and install', 'Скачать и установить')}
              </button>
            </div>}
          </>}
        </>}
      </article>
      {downloads.length > 0 && <article className="card">
        <h2>{tr('Downloads', 'Скачивания')}</h2>
        <div className="model-list">
          {downloads.map(job => <div key={job.id} className="model-item" style={{ alignItems: 'start' }}>
            <div style={{ minWidth: 0, flex: 1 }}>
              <strong>{job.label}</strong>
              <p className="muted">{stateName(job.status)} · {formatBytes(job.downloaded_bytes)} / {formatBytes(job.total_bytes)}</p>
              <progress aria-label={stateName(job.status)} value={job.downloaded_bytes} max={Math.max(1, job.total_bytes)} style={{ width: '100%', accentColor: '#cba55d' }} />
              {job.current_file && <p className="muted">{job.current_file}</p>}
              {job.status === 'completed' && <p style={{ overflowWrap: 'anywhere' }}>{job.destination}</p>}
              {job.error && <p className="error-text" role="alert">{job.error}</p>}
              {job.notes.map(note => <p key={note} className="muted">{note}</p>)}
            </div>
            {activeStates.has(job.status) && <button type="button" className="secondary" disabled={job.status === 'cancelling'} onClick={() => void cancelDownload(job)}>{tr('Cancel', 'Отменить')}</button>}
          </div>)}
        </div>
        <p className="muted">{tr('A cancelled or failed transfer is not installed. If the app is closed, restart the download after reopening it.', 'Отменённая или неудачная загрузка не устанавливается. После закрытия приложения повторите скачивание.')}</p>
      </article>}
    </section>
  )
}

