import { useAppState } from '../state/AppState'

export function PendingPage({ moduleId }: { moduleId: string }) {
  const { t, modules } = useAppState()
  const module = modules.find((item) => item.id === moduleId)

  return (
    <section className="page">
      <header className="page-header">
        <h1>{module?.name ?? t.pending.title}</h1>
        <p>{t.pending.body}</p>
      </header>
      <article className="card">
        <p>{module?.summary}</p>
        <p>
          Phase {module?.phase ?? '—'} · {module?.implemented ? t.home.ready : t.home.planned}
        </p>
      </article>
    </section>
  )
}
