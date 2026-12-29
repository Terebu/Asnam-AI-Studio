import { useEffect, useState } from 'react'
import { api, apiBase } from '../api/client'
import type { AssetRecord, ImageStatus } from '../api/types'
import { useAppState } from '../state/AppState'

export function ImagePage() {
  const { t, backendOnline, settings } = useAppState()
  const advanced = settings?.ui_mode === 'advanced'
  const [status, setStatus] = useState<ImageStatus | null>(null)
  const [assets, setAssets] = useState<AssetRecord[]>([])
  const [prompt, setPrompt] = useState('a small ceramic teapot on a wooden table, studio lighting')
  const [negative, setNegative] = useState('blurry, low quality')
  const [kind, setKind] = useState('txt2img')
  const [width, setWidth] = useState(512)
  const [height, setHeight] = useState(512)
  const [steps, setSteps] = useState(12)
  const [seed, setSeed] = useState(1)
  const [cfg, setCfg] = useState(7)
  const [sampler, setSampler] = useState('euler')
  const [initImage, setInitImage] = useState('')
  const [maskImage, setMaskImage] = useState('')
  const [preview, setPreview] = useState<string | null>(null)
  const [inspection, setInspection] = useState<string>('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [livePreview, setLivePreview] = useState<Record<string, unknown> | null>(null)
  const [galleryOpen, setGalleryOpen] = useState<string | null>(null)
  const [compare, setCompare] = useState<string[]>([])

  async function refresh() {
    const [nextStatus, nextAssets] = await Promise.all([api.imageStatus(), api.assets()])
    setStatus(nextStatus)
    setAssets(nextAssets)
  }

  useEffect(() => {
    if (!backendOnline) {
      return
    }
    void refresh().catch((err: unknown) => {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    })
  }, [backendOnline])

  async function generate() {
    setBusy(true)
    setError(null)
    const timer = window.setInterval(() => {
      void api.previewChannel('image').then(setLivePreview).catch(() => undefined)
    }, settings?.preview_quality === 'economy' ? 2500 : settings?.preview_quality === 'high' ? 600 : 1200)
    try {
      const permissions = await api.agentPermissions()
      if (permissions.levels?.image_generate === 'deny' && kind === 'txt2img') {
        throw new Error(t.image.needPermission)
      }
      if (permissions.levels?.image_edit === 'deny' && kind !== 'txt2img') {
        throw new Error(t.image.needPermission)
      }
      const result = await api.generateImage({
        kind,
        prompt,
        negative_prompt: negative,
        width,
        height,
        steps,
        seed,
        cfg,
        sampler,
        init_image: initImage || null,
        mask_image: maskImage || null,
        approved: permissions.levels?.image_generate === 'ask' || permissions.levels?.image_edit === 'ask',
      })
      setPreview(`${apiBase()}/api/image/file?path=${encodeURIComponent(result.path)}`)
      setInspection(JSON.stringify(result.inspection, null, 2))
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    } finally {
      window.clearInterval(timer)
      setBusy(false)
    }
  }

  const checkpoints = status?.models.checkpoint ?? []

  return (
    <section className="page">
      <header className="page-header">
        <h1>{t.image.title}</h1>
        <p>{t.image.intro}</p>
      </header>
      {error ? <div className="banner error">{error}</div> : null}
      <div className="grid two">
        <article className="card form-card">
          <h2>{t.image.generate}</h2>
          {advanced ? (
            <label>
              {t.image.kind}
              <select value={kind} onChange={(event) => setKind(event.target.value)}>
                <option value="txt2img">txt2img</option>
                <option value="img2img">img2img</option>
                <option value="inpaint">inpaint</option>
                <option value="lora">LoRA</option>
                <option value="controlnet">ControlNet</option>
              </select>
            </label>
          ) : null}
          <label>
            {t.image.prompt}
            <textarea rows={3} value={prompt} onChange={(event) => setPrompt(event.target.value)} />
          </label>
          <label>
            {t.image.negative}
            <textarea rows={2} value={negative} onChange={(event) => setNegative(event.target.value)} />
          </label>
          {advanced ? (
          <div className="param-grid">
            <label>
              {t.image.width}
              <input type="number" value={width} onChange={(event) => setWidth(Number(event.target.value))} />
            </label>
            <label>
              {t.image.height}
              <input type="number" value={height} onChange={(event) => setHeight(Number(event.target.value))} />
            </label>
            <label>
              {t.image.steps}
              <input type="number" value={steps} onChange={(event) => setSteps(Number(event.target.value))} />
            </label>
            <label>
              {t.image.seed}
              <input type="number" value={seed} onChange={(event) => setSeed(Number(event.target.value))} />
            </label>
            <label>
              CFG
              <input type="number" value={cfg} onChange={(event) => setCfg(Number(event.target.value))} />
            </label>
            <label>
              {t.image.sampler}
              <input value={sampler} onChange={(event) => setSampler(event.target.value)} />
            </label>
          </div>
          ) : null}
          {kind === 'img2img' || kind === 'inpaint' ? (
            <label>
              {t.image.initImage}
              <input value={initImage} onChange={(event) => setInitImage(event.target.value)} />
            </label>
          ) : null}
          {kind === 'inpaint' ? (
            <label>
              {t.image.maskImage}
              <input value={maskImage} onChange={(event) => setMaskImage(event.target.value)} />
            </label>
          ) : null}
          <p className="muted">{t.image.visionNote}</p>
          <div className="toolbar wrap">
            <button type="button" disabled={busy} onClick={() => void generate()}>
              {busy ? t.image.generating : t.image.generate}
            </button>
            <button type="button" className="secondary" disabled={!busy} onClick={() => void api.cancelImage()}>
              {t.image.cancel}
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() =>
                void api
                  .updateAgentPermissions({ levels: { image_generate: 'allow_project', image_edit: 'allow_project' } })
                  .then(() => setError(null))
                  .catch((err: unknown) => setError(err instanceof Error ? err.message : t.errors.loadFailed))
              }
            >
              {t.image.allow}
            </button>
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() => void refresh().catch((err: unknown) => setError(err instanceof Error ? err.message : t.errors.loadFailed))}
            >
              {t.image.refresh}
            </button>
          </div>
        </article>
        <article className="card">
          <h2>{t.image.backends}</h2>
          <dl className="specs">
            <div>
              <dt>ComfyUI</dt>
              <dd>
                {status ? (status.comfyui.available ? t.image.available : t.image.missing) : '—'}
                {status?.comfyui.running ? ` · ${t.image.running}` : ''}
              </dd>
            </div>
            <div>
              <dt>AUTOMATIC1111</dt>
              <dd>
                {status ? (status.a1111.available ? t.image.available : t.image.missing) : '—'}
                {status?.a1111.running ? ` · ${t.image.running}` : ''}
              </dd>
            </div>
            <div>
              <dt>{t.image.scheduler}</dt>
              <dd>{status?.scheduler.active ?? '—'}</dd>
            </div>
            <div>
              <dt>{t.image.checkpoints}</dt>
              <dd>{status ? checkpoints.map((item) => item.filename).join(', ') || t.image.noCheckpoints : '—'}</dd>
            </div>
          </dl>
          {busy && livePreview ? (
            <p>
              {String(livePreview.message || t.image.generating)} · {String(livePreview.progress ?? 0)}% · {String(livePreview.elapsed_s ?? '—')}s
              {livePreview.eta_s != null ? ` · ETA ${String(livePreview.eta_s)}s` : ''}
            </p>
          ) : null}
          {busy ? <img className="image-preview" src={`${apiBase()}/api/preview/image/image?ts=${Date.now()}`} alt={t.image.preview} /> : null}
          {preview ? (
            <>
              <img className="image-preview" src={preview} alt={t.image.preview} onClick={() => setGalleryOpen(preview)} />
              <div className="toolbar wrap">
                <a className="secondary-link" href={preview} download>
                  {t.image.export}
                </a>
                <button type="button" className="secondary" onClick={() => setGalleryOpen(preview)}>
                  {t.image.fullscreen}
                </button>
                <button
                  type="button"
                  className="secondary"
                  onClick={() =>
                    setCompare((current) => (current.includes(preview) ? current : [...current, preview].slice(-2)))
                  }
                >
                  {t.image.compare}
                </button>
              </div>
            </>
          ) : (
            <p className="muted">{t.image.noPreview}</p>
          )}
          {advanced && inspection ? <pre className="log-view">{inspection}</pre> : null}
          {galleryOpen ? (
            <button type="button" className="lightbox" onClick={() => setGalleryOpen(null)}>
              <img src={galleryOpen} alt={t.image.preview} />
            </button>
          ) : null}
        </article>
      </div>
      <article className="card">
        <h2>{t.image.assets}</h2>
        {assets.length === 0 ? <p className="muted">{t.image.noAssets}</p> : null}
        <p className="muted">{t.image.compareHint}</p>
        {compare.length > 0 ? (
          <div className="compare-grid">
            {compare.map((item) => (
              <img key={item} src={item} alt={t.image.compare} />
            ))}
            <button type="button" className="secondary" onClick={() => setCompare([])}>
              {t.image.clearCompare}
            </button>
          </div>
        ) : null}
        <div className="gallery-grid">
          {assets
            .filter((asset) => asset.kind === 'generated' || asset.path?.match(/\.(png|jpg|jpeg|webp)$/i))
            .slice(0, 12)
            .map((asset) => {
              const src = `${apiBase()}/api/image/file?path=${encodeURIComponent(asset.path)}`
              return (
                <div key={asset.id} className="gallery-item">
                  <button type="button" className="gallery-open" onClick={() => setGalleryOpen(src)}>
                    <img src={src} alt={asset.name} />
                    <span>{asset.name}</span>
                  </button>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => setCompare((current) => (current.includes(src) ? current : [...current, src].slice(-2)))}
                  >
                    {t.image.compare}
                  </button>
                </div>
              )
            })}
        </div>
      </article>
    </section>
  )
}
