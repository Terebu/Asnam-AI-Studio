import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { projectApi, type ProjectDetail, type ProjectSummary } from '../api/projects'
import type { ConversationSummary } from '../api/types'
import { useAppState } from '../state/AppState'
import { useChatSession } from '../state/ChatSession'
import './ProjectsPage.css'

const copy = {
  ru: {
    title: 'Проекты', subtitle: 'Соберите связанные диалоги в одном месте. Все данные остаются на вашем компьютере.',
    create: 'Новый проект', name: 'Название проекта', placeholder: 'Например, My Project', add: 'Создать',
    none: 'У вас пока нет проектов. Создайте первый, чтобы организовать чаты.', folders: 'Ваши проекты',
    empty: 'В этом проекте пока нет чатов. Начните новый диалог или перенесите уже существующий.',
    newChat: 'Новый чат в проекте', open: 'Открыть', detach: 'Убрать из проекта', rename: 'Переименовать',
    save: 'Сохранить', cancel: 'Отмена', move: 'Перенести чат', pick: 'Выберите существующий чат',
    refresh: 'Обновить', offline: 'Локальный сервер недоступен. Повторите после подключения.', loading: 'Загрузка…',
    remove: 'Удалить проект', confirm: 'Удалить только папку проекта? Все диалоги и сообщения останутся в истории.',
    confirmRemove: 'Да, удалить папку', choose: 'Выберите проект слева.', noModel: 'Модель ещё не выбрана',
    chooseName: 'Введите название проекта', retry: 'Повторить', chat: 'чаты',
  },
  en: {
    title: 'Projects', subtitle: 'Keep related chats together. Everything stays on your computer.',
    create: 'New project', name: 'Project name', placeholder: 'For example, My Project', add: 'Create',
    none: 'No projects yet. Create one to organize your chats.', folders: 'Your projects',
    empty: 'There are no chats in this project yet. Start one or move an existing conversation here.',
    newChat: 'New chat in project', open: 'Open', detach: 'Remove from project', rename: 'Rename',
    save: 'Save', cancel: 'Cancel', move: 'Move chat', pick: 'Choose an existing chat',
    refresh: 'Refresh', offline: 'Local server is unavailable. Try again when it connects.', loading: 'Loading…',
    remove: 'Delete project', confirm: 'Delete the project folder only? All conversations and messages stay in your history.',
    confirmRemove: 'Yes, delete folder', choose: 'Select a project on the left.', noModel: 'No model selected yet',
    chooseName: 'Enter a project name', retry: 'Retry', chat: 'chats',
  },
}

export function ProjectsPage() {
  const { backendOnline, settings, t } = useAppState()
  const words = settings?.language === 'ru' ? copy.ru : copy.en
  const chat = useChatSession()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const requestedId = Number(params.get('project')) || null
  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [detail, setDetail] = useState<ProjectDetail | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [version, setVersion] = useState(0)
  const [newName, setNewName] = useState('')
  const [renameName, setRenameName] = useState<string | null>(null)
  const [picked, setPicked] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)

  const projectId = projects.some((project) => project.id === requestedId) ? requestedId : projects[0]?.id ?? null
  const owners = useMemo(() => new Map(projects.flatMap((project) => project.conversation_ids.map((id) => [id, project] as const))), [projects])
  const candidates = conversations.filter((item) => owners.get(item.id)?.id !== projectId)
  const visibleDetail = detail?.id === projectId ? detail : null

  const refresh = useCallback(() => setVersion((value) => value + 1), [])

  useEffect(() => {
    if (!backendOnline) { setLoading(false); return }
    let cancelled = false
    setLoading(true)
    void Promise.all([projectApi.list(), api.conversations()]).then(([nextProjects, nextConversations]) => {
      if (cancelled) return
      setProjects(nextProjects)
      setConversations(nextConversations)
      setError(null)
    }).catch((err: unknown) => {
      if (!cancelled) setError(err instanceof Error ? err.message : String(err))
    }).finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [backendOnline, version])

  useEffect(() => {
    setRenameName(null)
    setPicked('')
    setConfirmDelete(false)
  }, [projectId])

  useEffect(() => {
    if (!backendOnline || !projectId) { setDetail(null); return }
    let cancelled = false
    void projectApi.get(projectId).then((value) => {
      if (!cancelled) setDetail(value)
    }).catch((err: unknown) => {
      if (!cancelled) setError(err instanceof Error ? err.message : String(err))
    })
    return () => { cancelled = true }
  }, [backendOnline, projectId, version])

  async function perform(action: () => Promise<void>) {
    setBusy(true)
    setError(null)
    try { await action() }
    catch (err) { setError(err instanceof Error ? err.message : String(err)) }
    finally { setBusy(false) }
  }

  function create(event: FormEvent) {
    event.preventDefault()
    const name = newName.trim()
    if (!name) return
    void perform(async () => {
      const project = await projectApi.create(name)
      setProjects((current) => [project, ...current])
      setDetail(project)
      setParams({ project: String(project.id) })
      setNewName('')
      refresh()
    })
  }

  function openConversation(id: number) {
    void perform(async () => {
      await chat.openConversation(id)
      navigate('/chat')
    })
  }

  function createChat() {
    if (!projectId) return
    void perform(async () => {
      const conversation = await projectApi.newChat(projectId, { system_prompt: t.chat.defaultSystem })
      await chat.openConversation(conversation.id)
      navigate('/chat')
    })
  }

  function moveChat() {
    if (!projectId || !picked) return
    void perform(async () => {
      const updated = await projectApi.assign(projectId, Number(picked))
      setDetail(updated)
      setPicked('')
      refresh()
    })
  }

  return (
    <section className="page project-page">
      <header className="page-header project-title">
        <div><h1>{words.title}</h1><p>{words.subtitle}</p></div>
        <button type="button" className="secondary" onClick={refresh} disabled={!backendOnline || loading || busy}>{words.refresh}</button>
      </header>
      {!backendOnline ? <div className="banner error">{words.offline}</div> : null}
      {error ? <div className="banner error" role="alert">{error} <button type="button" className="secondary" onClick={refresh}>{words.retry}</button></div> : null}
      <div className="project-columns">
        <aside className="card project-sidebar">
          <h2>{words.create}</h2>
          <form onSubmit={create} className="project-form">
            <label htmlFor="project-new-name">{words.name}</label>
            <input id="project-new-name" value={newName} maxLength={120} onChange={(event) => setNewName(event.target.value)} placeholder={words.placeholder} required />
            <button type="submit" disabled={!backendOnline || busy || !newName.trim()}>{words.add}</button>
          </form>
          <h2>{words.folders}</h2>
          {loading && !projects.length ? <p>{words.loading}</p> : null}
          {!loading && !projects.length ? <p>{words.none}</p> : null}
          <div className="project-list">
            {projects.map((project) => (
              <button type="button" key={project.id} className={`project-link ${projectId === project.id ? 'selected' : ''}`} onClick={() => setParams({ project: String(project.id) })} aria-pressed={projectId === project.id} disabled={busy}>
                <span className="project-folder-icon" aria-hidden="true">▰</span>
                <span>{project.name}<small>{project.conversation_count} {words.chat}</small></span>
              </button>
            ))}
          </div>
        </aside>
        <article className="card project-detail">
          {visibleDetail ? <>
            <div className="project-detail-head">
              <h2>{visibleDetail.name}</h2>
              <button type="button" onClick={createChat} disabled={!backendOnline || busy}>{words.newChat}</button>
            </div>
            <div className="toolbar wrap project-tools">
              {renameName === null ? <button type="button" className="secondary" onClick={() => setRenameName(visibleDetail.name)} disabled={busy}>{words.rename}</button> : (
                <form className="project-inline" onSubmit={(event) => {
                  event.preventDefault()
                  const name = renameName.trim()
                  if (!name) return
                  void perform(async () => {
                    const updated = await projectApi.rename(visibleDetail.id, name)
                    setDetail(updated)
                    setRenameName(null)
                    refresh()
                  })
                }}>
                  <input aria-label={words.name} value={renameName} onChange={(event) => setRenameName(event.target.value)} maxLength={120} required />
                  <button type="submit" disabled={busy || !renameName.trim()}>{words.save}</button>
                  <button type="button" className="secondary" onClick={() => setRenameName(null)}>{words.cancel}</button>
                </form>
              )}
              <button type="button" className="secondary" onClick={() => setConfirmDelete(true)} disabled={busy}>{words.remove}</button>
            </div>
            {confirmDelete ? <div className="banner project-delete-confirm" role="alert">
              <p>{words.confirm}</p>
              <div className="toolbar wrap">
                <button type="button" disabled={busy} onClick={() => void perform(async () => {
                  await projectApi.remove(visibleDetail.id)
                  setProjects((current) => current.filter((project) => project.id !== visibleDetail.id))
                  setDetail(null)
                  setParams({})
                  refresh()
                })}>{words.confirmRemove}</button>
                <button type="button" className="secondary" onClick={() => setConfirmDelete(false)}>{words.cancel}</button>
              </div>
            </div> : null}
            <div className="project-transfer">
              <label htmlFor="project-conversation-pick">{words.move}</label>
              <div className="project-inline">
                <select id="project-conversation-pick" value={picked} onChange={(event) => setPicked(event.target.value)}>
                  <option value="">{words.pick}</option>
                  {candidates.map((item) => <option key={item.id} value={item.id}>{item.title}{owners.has(item.id) ? ` — ${owners.get(item.id)?.name}` : ''}</option>)}
                </select>
                <button type="button" className="secondary" onClick={moveChat} disabled={!picked || busy}>{words.move}</button>
              </div>
            </div>
            {visibleDetail.conversations.length ? <ul className="project-conversations">
              {visibleDetail.conversations.map((item) => <li key={item.id} className="project-conversation">
                <button type="button" className="project-chat-open" aria-label={`${words.open}: ${item.title}`} onClick={() => openConversation(item.id)} disabled={busy}>
                  <strong>{item.title}</strong><small>{item.model_id || words.noModel}</small>
                </button>
                <button type="button" className="secondary" disabled={busy} onClick={() => void perform(async () => {
                  setDetail(await projectApi.detach(visibleDetail.id, item.id))
                  refresh()
                })}>{words.detach}</button>
              </li>)}
            </ul> : <p className="project-empty">{words.empty}</p>}
          </> : <p className="project-empty">{projectId || loading ? words.loading : words.choose}</p>}
        </article>
      </div>
    </section>
  )
}
