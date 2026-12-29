import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { DiagnosticsReport, GovernorStatus, LiveHardware } from '../api/types'
import { formatBytes, formatPercent } from '../lib/format'
import { useAppState } from '../state/AppState'

export function SystemPage() {
  const { t } = useAppState()
  const [live, setLive] = useState<LiveHardware | null>(null)
  const [diagnostics, setDiagnostics] = useState<DiagnosticsReport | null>(null)
  const [governor, setGovernor] = useState<GovernorStatus | null>(null)
  const [error, setError] = useState<string | null>(null)

  async function load() {
    try {
      const [nextLive, nextDiagnostics, nextGovernor] = await Promise.all([
        api.liveHardware(),
        api.diagnostics(),
        api.governor(),
      ])
      setLive(nextLive)
      setDiagnostics(nextDiagnostics)
      setGovernor(nextGovernor)
      setError(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    }
  }

  useEffect(() => {
    void load()
    const source = new EventSource(`${window.location.port === '5173' ? '' : 'http://127.0.0.1:8741'}/api/hardware/stream`)
    source.onmessage = (event) => {
      setLive(JSON.parse(event.data) as LiveHardware)
    }
    source.onerror = () => {
      source.close()
    }
    return () => source.close()
  }, [])

  const gpu = live?.gpus[0]

  return (
    <section className="page">
      <header className="page-header">
        <h1>{t.system.title}</h1>
        <p>{t.system.privacy}</p>
      </header>
      {error ? <div className="banner error">{error}</div> : null}
      <div className="toolbar">
        <button type="button" onClick={() => void load()}>
          {t.system.refresh}
        </button>
      </div>
      <div className="grid two">
        <article className="card">
          <h2>{t.system.live}</h2>
          <dl className="specs">
            <div>
              <dt>CPU</dt>
              <dd>{formatPercent(live?.cpu_percent)}</dd>
            </div>
            <div>
              <dt>RAM</dt>
              <dd>
                {live
                  ? `${formatBytes(live.memory.used_bytes)} / ${formatBytes(live.memory.total_bytes)} (${formatPercent(live.memory.percent)})`
                  : '—'}
              </dd>
            </div>
            <div>
              <dt>GPU</dt>
              <dd>
                {gpu
                  ? `${formatPercent(gpu.utilization_percent)} · ${formatBytes(gpu.vram_used_bytes)} / ${formatBytes(gpu.vram_total_bytes)}`
                  : '—'}
              </dd>
            </div>
            <div>
              <dt>GPU temperature</dt>
              <dd>{gpu?.temperature_c != null ? `${gpu.temperature_c.toFixed(0)} °C` : '—'}</dd>
            </div>
            <div>
              <dt>Governor</dt>
              <dd>
                {governor
                  ? `${governor.policy.mode} · ${governor.pressure} · ${formatBytes(governor.snapshot.memory_available_bytes)} RAM free`
                  : '—'}
              </dd>
            </div>
          </dl>
        </article>
        <article className="card">
          <h2>Paths</h2>
          <dl className="specs">
            {diagnostics
              ? Object.entries(diagnostics.paths).map(([key, value]) => (
                  <div key={key}>
                    <dt>{key}</dt>
                    <dd className="mono">{value}</dd>
                  </div>
                ))
              : null}
          </dl>
        </article>
      </div>
      <article className="card">
        <h2>{t.system.logs}</h2>
        <pre className="log-view">{diagnostics?.recent_logs.join('\n') || 'No log lines yet.'}</pre>
      </article>
    </section>
  )
}
