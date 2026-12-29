import { Link } from 'react-router-dom'
import { useAppState } from '../state/AppState'

const TASKS = [
  { to: '/chat', titleKey: 'chat', bodyKey: 'chatBody' },
  { to: '/image', titleKey: 'image', bodyKey: 'imageBody' },
  { to: '/research', titleKey: 'research', bodyKey: 'researchBody' },
  { to: '/voice', titleKey: 'voice', bodyKey: 'voiceBody' },
] as const

export function HomePage() {
  const { t, hardware, modules, error, loading, settings } = useAppState()
  const gpu = hardware?.gpus[0]
  const advanced = settings?.ui_mode === 'advanced'

  return (
    <section className="page">
      <header className="page-header">
        <h1>{t.home.title}</h1>
        <p>{t.home.intro}</p>
      </header>

      {error ? <div className="banner error">{t.errors.loadFailed}</div> : null}
      {loading && !hardware ? <div className="banner">{t.status.connecting}</div> : null}

      <div className="task-grid">
        {TASKS.map((task) => (
          <Link key={task.to} to={task.to} className="task-card">
            <strong>{t.home[task.titleKey]}</strong>
            <span>{t.home[task.bodyKey]}</span>
          </Link>
        ))}
      </div>

      {hardware ? (
        <article className="card">
          <h2>{t.home.hardware}</h2>
          <p>
            {hardware.cpu.name} · {Math.round(hardware.memory.total_bytes / 1024 ** 3)} GB RAM
            {gpu ? ` · ${gpu.name}` : ''}
          </p>
          <p className="muted">{hardware.recommendations.ram_note}</p>
        </article>
      ) : null}

      {advanced ? (
        <article className="card">
          <h2>{t.home.modules}</h2>
          <div className="module-grid">
            {modules.map((module) => (
              <div key={module.id} className="module-item">
                <div className="module-title">
                  <strong>{module.name}</strong>
                  <span className={`tag state-${module.state || (module.implemented ? 'implemented' : 'planned')}`}>
                    {t.states[module.state || (module.implemented ? 'implemented' : 'planned')]}
                  </span>
                </div>
                <p>{module.summary}</p>
                {module.verification ? <p className="muted">{module.verification}</p> : null}
              </div>
            ))}
          </div>
        </article>
      ) : (
        <article className="card">
          <h2>{t.home.modules}</h2>
          <p className="muted">{t.home.simpleModules}</p>
        </article>
      )}
    </section>
  )
}
