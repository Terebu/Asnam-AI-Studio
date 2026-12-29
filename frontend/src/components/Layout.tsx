import { useEffect, useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { projectApi, type ProjectSummary } from '../api/projects'
import type { ConversationSummary } from '../api/types'
import { useAppState } from '../state/AppState'
import { useChatSession } from '../state/ChatSession'

const PRIMARY = [
  { to: '/chat', key: 'chat', icon: '◉' },
  { to: '/projects', key: 'projects', icon: '▰' },
  { to: '/models', key: 'models', icon: '◈' },
  { to: '/image', key: 'image', icon: '▧' },
  { to: '/agent', key: 'agent', icon: '↻' },
  { to: '/tasks', key: 'tasks', icon: '☷' },
] as const
const TOOLBOX = [
  { to: '/research', key: 'research', icon: '⌕' }, { to: '/voice', key: 'voice', icon: '♪' },
  { to: '/computer', key: 'computer', icon: '▣' }, { to: '/security', key: 'security', icon: '◇' },
  { to: '/permissions', key: 'permissions', icon: '⚙' }, { to: '/system', key: 'system', icon: '◫' },
  { to: '/home', key: 'home', icon: '⌂' }, { to: '/settings', key: 'settings', icon: '⚙' },
] as const

export function Layout() {
  const { t, backendOnline, health, loading, settings } = useAppState()
  const chat = useChatSession()
  const navigate = useNavigate()
  const ru = settings?.language === 'ru'
  const [chats, setChats] = useState<ConversationSummary[]>([])
  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [search, setSearch] = useState('')
  const [more, setMore] = useState(false)
  const [sidebar, setSidebar] = useState(true)
  const [computerActive, setComputerActive] = useState(false)
  useEffect(() => {
    if (!settings) return
    void import('@tauri-apps/api/core').then(({ invoke }) => invoke('set_tray_behavior', { minimizeToTray: settings.minimize_to_tray, closeToTray: settings.close_to_tray })).catch(() => undefined)
  }, [settings?.minimize_to_tray, settings?.close_to_tray])
  useEffect(() => {
    if (!backendOnline) { setComputerActive(false); return }
    let cancelled = false
    const poll = () => { if (!document.hidden) void api.computerStatus().then(s => { if (!cancelled) setComputerActive(Boolean(s.active)) }).catch(() => undefined) }
    poll(); const timer = window.setInterval(poll, 12000)
    return () => { cancelled = true; window.clearInterval(timer) }
  }, [backendOnline])
  useEffect(() => {
    if (!backendOnline) return
    let cancelled = false
    const refresh = () => {
      if (document.hidden) return
      void api.conversations(search).then(rows => { if (!cancelled) setChats(rows) }).catch(() => undefined)
      void projectApi.list().then(rows => { if (!cancelled) setProjects(rows) }).catch(() => undefined)
    }
    const delay = window.setTimeout(refresh, search ? 300 : 0)
    const timer = window.setInterval(refresh, 20000)
    return () => { cancelled = true; window.clearTimeout(delay); window.clearInterval(timer) }
  }, [backendOnline, search, chat.conversationId, chat.streaming])
  const nav = (item: typeof PRIMARY[number] | typeof TOOLBOX[number]) => <NavLink key={item.to} to={item.to} className={({isActive}) => isActive ? 'nav-link active' : 'nav-link'}><span aria-hidden="true" className="nav-icon">{item.icon}</span>{t.nav[item.key]}</NavLink>
  return <div className={sidebar ? 'shell studio-shell' : 'shell studio-shell sidebar-hidden'}>
    {sidebar && <aside className="sidebar studio-sidebar" aria-label={ru ? 'Навигация' : 'Navigation'}>
      <div className="brand"><div className="brand-mark" aria-hidden="true">A</div><div><strong>ASNAM</strong><p>AI STUDIO</p></div><button className="icon-btn secondary" type="button" title={ru ? 'Свернуть меню' : 'Hide menu'} onClick={() => setSidebar(false)}>‹</button></div>
      <button className="new-chat-button" type="button" disabled={!backendOnline} onClick={() => { chat.startNewChat(); navigate('/chat') }}>＋ {t.chat.newChat}</button>
      <nav className="primary-nav">{PRIMARY.map(nav)}<NavLink to="/amcc" className={({isActive})=>isActive?'nav-link active':'nav-link'}><span className="nav-icon">✓</span>AMCC</NavLink><NavLink to="/lab" className={({isActive})=>isActive?'nav-link active':'nav-link'}><span className="nav-icon">◇</span>{ru?'Лаборатория':'Laboratory'}</NavLink></nav>
      <div className="sidebar-section"><div className="sidebar-caption">{t.nav.projects}</div>{projects.slice(0,6).map(p => <NavLink className="recent-link" key={p.id} to={`/projects?project=${p.id}`}>▰ {p.name}</NavLink>)}</div>
      <div className="sidebar-section recent-section"><div className="sidebar-caption">{ru ? 'Недавние чаты' : 'Recent chats'}</div><input value={search} onChange={e=>setSearch(e.target.value)} placeholder={t.chat.search} aria-label={t.chat.search}/><div className="recent-scroll">{chats.slice(0,30).map(c=><button type="button" className={chat.conversationId===c.id?'recent-link selected':'recent-link'} title={c.title} key={c.id} onClick={()=>{void chat.openConversation(c.id).then(()=>navigate('/chat')).catch(e=>chat.setError(String(e)))}}>{c.title}</button>)}</div></div>
      <div className="sidebar-tools"><button type="button" className="secondary" onClick={()=>setMore(!more)}>{more?'▾':'▸'} {ru?'Все инструменты':'All tools'}</button>{more && <nav>{TOOLBOX.map(nav)}</nav>}<NavLink to="/settings" className="nav-link">⚙ {t.nav.settings}</NavLink><small className="muted">Technology First · {health?`v${health.version}`:''}</small></div>
    </aside>}
    <div className="workspace"><header className="topbar"><div className="toolbar compact">{!sidebar && <button className="secondary" type="button" onClick={()=>setSidebar(true)}>☰</button>}<span className={backendOnline?'connection online':'connection offline'}><i/> {loading?t.status.connecting:backendOnline?(ru?'Локальный AI':'Local AI'):t.status.backendOffline}</span></div><span className="version">{chat.streaming || chat.task?.active ? <span className="pill active">{t.chat.states.generating}</span> : null} {computerActive ? <span className="pill active">{t.computer.active}</span> : null} <span className="privacy-tag">{ru?'Локально':'Local only'}</span></span></header><main className="content"><Outlet/></main></div>
  </div>
}
