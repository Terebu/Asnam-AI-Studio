import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, apiBase } from '../api/client'
import type { AgentPermissions } from '../api/types'
import { useAppState } from '../state/AppState'

const LEVELS = ['CRITICAL', 'ERROR', 'WARNING', 'INFO', 'PASS', 'UNVERIFIED'] as const
type Level = typeof LEVELS[number]
interface Finding {
  check: string; platform: string; severity: Level; file: string; line: number | null
  reason: string; recommendation: string; confidence: string; evidence: Record<string, unknown>
}
interface RootCause { producer: string; line: number | null; operation: string; affected_reports: number; critical: number }
interface Scenario { scenario: string; platform: string; resolved: number; failed: number; unknown: number }
interface Report {
  version: string; source: string; complete: boolean; counts: Record<Level, number>
  stats: { inventory_entries?: number; inventory_bytes?: number; elapsed_seconds?: number; scenarios?: Scenario[] }
  findings: Finding[]; root_cause_groups: RootCause[]; limitation: string
}
const PAGE_SIZE = 30

export function AMCCPage() {
  const { backendOnline, settings } = useAppState()
  const ru = settings?.language === 'ru'
  const l = (r: string, e: string) => ru ? r : e
  const [permissions, setPermissions] = useState<AgentPermissions | null>(null)
  const [source, setSource] = useState('')
  const [platform, setPlatform] = useState('all')
  const [renpy, setRenpy] = useState('8.4.1')
  const [kind, setKind] = useState('auto')
  const [verifyHashes, setVerifyHashes] = useState(true)
  const [baseGame, setBaseGame] = useState('')
  const [sdk, setSdk] = useState('')
  const [traceback, setTraceback] = useState('')
  const [report, setReport] = useState<Report | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [severity, setSeverity] = useState<Level | 'all'>('all')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(0)

  useEffect(() => {
    if (!backendOnline) return
    let cancelled = false
    void api.agentPermissions().then((p) => { if (!cancelled) setPermissions(p) }).catch((e: unknown) => {
      if (!cancelled) setError(e instanceof Error ? e.message : String(e))
    })
    return () => { cancelled = true }
  }, [backendOnline])

  const matches = useMemo(() => (report?.findings ?? []).filter((item) => {
    if (severity !== 'all' && item.severity !== severity) return false
    const query = search.trim().toLowerCase()
    return !query || [item.file, item.check, item.reason, item.recommendation, item.platform].some(v => v.toLowerCase().includes(query))
  }).sort((a, b) => LEVELS.indexOf(a.severity) - LEVELS.indexOf(b.severity)), [report, severity, search])
  const pageCount = Math.max(1, Math.ceil(matches.length / PAGE_SIZE))
  const fsLevel = permissions?.levels?.filesystem ?? 'deny'

  async function run() {
    if (!source.trim() || busy) return
    setError('')
    let approved = false
    if (fsLevel === 'ask') {
      approved = window.confirm(l('Разрешить AMCC прочитать только выбранные пути в разрешённых каталогах для этого аудита?', 'Allow AMCC to read the selected paths within approved directories for this scan?'))
      if (!approved) return
    }
    setBusy(true); setReport(null); setPage(0); setSearch(''); setSeverity('all')
    try {
      const response = await fetch(`${apiBase()}/api/amcc/scan`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source: source.trim(), platform, renpy, kind, verify_hashes: verifyHashes,
          base_game: baseGame.trim() || null, sdk: sdk.trim() || null, traceback_text: traceback || null, approved }),
      })
      const data = await response.json() as Report & { detail?: string | { detail?: string } }
      if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : data.detail?.detail || `${response.status} ${response.statusText}`)
      setReport(data)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    } finally { setBusy(false) }
  }
  function download() {
    if (!report) return
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }))
    const link = document.createElement('a'); link.href = url; link.download = 'AMCC-report.json'
    document.body.append(link); link.click(); link.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  }

  return (
    <section className="page" aria-label="AMCC">
      <header className="page-header">
        <h1>ASNAM Mobile Compatibility Checker</h1>
        <p>{l('Специализированный статический аудит Ren’Py · Windows / Android / iOS. Использует настоящий AMCC v0.1.0, а не предположения языковой модели.', 'Specialized Ren’Py static audit · Windows / Android / iOS. Runs the real AMCC v0.1.0, not language-model guesses.')}</p>
      </header>
      <article className="card form-card">
        <label>{l('Путь к папке проекта или архиву ZIP / APK / IPA / RPA', 'Project folder or ZIP / APK / IPA / RPA path')}
          <input value={source} onChange={(e) => setSource(e.target.value)} placeholder="D:/Games/MyProject" disabled={busy} />
        </label>
        {!!permissions?.roots?.length && <label>{l('Выбрать разрешённый каталог', 'Choose an authorized root')}
          <select value="" disabled={busy} onChange={(e) => { if (e.target.value) setSource(e.target.value) }}>
            <option value="">{l('Выбрать…', 'Select…')}</option>
            {permissions.roots.map(path => <option key={path} value={path}>{path}</option>)}
          </select>
        </label>}
        <p className="muted">{l('Вставьте локальный путь из Проводника. Исходники и архивы не изменяются; данные остаются на вашем ПК.', 'Paste a local path from Explorer. Sources and archives are read-only; data stays on this PC.')} <Link to="/permissions">{l('Разрешения проекта', 'Project permissions')}</Link></p>
        {(!permissions?.roots?.length || fsLevel === 'deny') && <p className="banner error">{l('Сначала разрешите чтение нужного каталога на странице разрешений.', 'Authorize reading the project directory on the Permissions page first.')}</p>}
        <div className="param-grid">
          <label>{l('Платформа', 'Platform')}<select value={platform} disabled={busy} onChange={e => setPlatform(e.target.value)}>
            <option value="all">{l('Все', 'All')}</option>{['windows','android','ios'].map(v => <option value={v} key={v}>{v}</option>)}
          </select></label>
          <label>{l('Версия Ren’Py', 'Ren’Py version')}<select value={renpy} disabled={busy} onChange={e => setRenpy(e.target.value)}>
            {['7.x','7.4.11','7.8','8.x','8.3','8.4.1','8.5'].map(v => <option key={v} value={v}>{v}</option>)}
          </select></label>
          <label>{l('Тип', 'Kind')}<select value={kind} disabled={busy} onChange={e => setKind(e.target.value)}>
            <option value="auto">{l('Авто', 'Auto')}</option><option value="mod">{l('Мод', 'Mod')}</option><option value="full">{l('Полная игра', 'Full game')}</option>
          </select></label>
        </div>
        <details>
          <summary>{l('Дополнительные параметры', 'Additional scan options')}</summary>
          <label>{l('Базовая игра (разрешённый путь)', 'Base game (authorized path)')}<input value={baseGame} disabled={busy} onChange={e => setBaseGame(e.target.value)} /></label>
          <label>{l('SDK Ren’Py (только чтение общих ресурсов SDK)', 'Ren’Py SDK (read common SDK resources only)')}<input value={sdk} disabled={busy} onChange={e => setSdk(e.target.value)} /></label>
          <label>{l('Traceback (вставить текст, необязательно)', 'Traceback (paste text, optional)')}<textarea value={traceback} disabled={busy} onChange={e => setTraceback(e.target.value)} rows={4} maxLength={1048576} /></label>
          <label><input type="checkbox" checked={verifyHashes} disabled={busy} onChange={e => setVerifyHashes(e.target.checked)} /> {l('Проверять CRC/SHA-256 (рекомендуется)', 'Verify CRC/SHA-256 (recommended)')}</label>
        </details>
        <div className="toolbar wrap">
          <button type="button" disabled={!backendOnline || busy || !source.trim() || !permissions?.roots?.length || fsLevel === 'deny'} onClick={() => void run()}>{busy ? l('Проверка…', 'Scanning…') : l('Запустить AMCC', 'Run AMCC')}</button>
          {report && <button className="secondary" type="button" onClick={download}>{l('Скачать JSON-отчёт', 'Download JSON report')}</button>}
        </div>
        {busy && <div role="status" className="banner"><progress style={{ width: '100%' }} />{l('Реальный анализ файлов и модели загрузчика. Подождите: лимит сканирования 120 секунд.', 'Running file and loader-model analysis. Please wait: scan budget 120 seconds.')}</div>}
        {error && <div role="alert" className="banner error">{error}</div>}
      </article>
      {report && <>
        <article className="card">
          <h2>{l('Итог аудита', 'Audit result')}</h2>
          <p>{report.source} · {report.stats.elapsed_seconds ?? '—'}s · {report.stats.inventory_entries ?? '—'} {l('файлов', 'files')}</p>
          <p>{report.complete ? l('Анализ завершён в пределах модели.', 'Analysis completed within the model.') : l('Анализ неполный: смотрите ограничения и сообщения.', 'Incomplete scan: review limits and findings.')}</p>
          <div className="toolbar wrap" aria-label={l('Количество проблем', 'Finding counts')}>
            {LEVELS.map(level => <button key={level} type="button" className="secondary" onClick={() => {setSeverity(level); setPage(0)}}>{level}: {report.counts[level] ?? 0}</button>)}
          </div>
          <div className="banner">{l('Это статическая проверка, не эмуляция iOS или Android. Даже ноль CRITICAL/ERROR не гарантирует запуск на физическом устройстве. UNVERIFIED не является ошибкой.', 'This is static analysis, not an iOS or Android emulator. Even zero CRITICAL/ERROR does not guarantee launch on physical hardware. UNVERIFIED is not an error.')}</div>
          {!!report.root_cause_groups.length && <><h3>{l('Группы первопричин', 'Root cause groups')}</h3><ul>{report.root_cause_groups.map((item, i) => <li key={i}><code>{item.producer}:{item.line ?? '—'}</code> · {item.operation} · {item.affected_reports} {l('связанных сообщений', 'related findings')}</li>)}</ul></>}
          {!!report.stats.scenarios?.length && <><h3>{l('Модели загрузчика (не устройства)', 'Loader models (not devices)')}</h3><ul>{report.stats.scenarios.map((scenario, i) => <li key={i}>{scenario.scenario} · {l('найдено', 'resolved')} {scenario.resolved} · {l('не найдено', 'failed')} {scenario.failed} · {l('неизвестно', 'unknown')} {scenario.unknown}</li>)}</ul></>}
        </article>
        <article className="card form-card">
          <h2>{l('Проблемы и рекомендации', 'Findings and recommendations')}</h2>
          <div className="toolbar wrap"><select aria-label={l('Уровень', 'Severity')} value={severity} onChange={e => {setSeverity(e.target.value as Level | 'all');setPage(0)}}><option value="all">{l('Все уровни', 'All levels')}</option>{LEVELS.map(level => <option value={level} key={level}>{level}</option>)}</select><input aria-label={l('Поиск', 'Search')} value={search} onChange={e => {setSearch(e.target.value);setPage(0)}} placeholder={l('Файл, сообщение или проверка', 'File, message or check')} /></div>
          <p>{matches.length} {l('сообщений', 'findings')} · {page + 1}/{pageCount}</p>
          <div>{matches.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map((item, index) => <details className="task-item" key={`${page}-${index}`}><summary style={{ overflowWrap: 'anywhere' }}><strong>{item.severity}</strong> · {item.platform} · <code>{item.file}:{item.line ?? '—'}</code> · {item.check}</summary><p>{item.reason}</p><p><strong>{l('Рекомендация:', 'Recommendation:')}</strong> {item.recommendation}</p><p>{l('Достоверность:', 'Confidence:')} {item.confidence}</p>{Object.keys(item.evidence || {}).length > 0 && <pre style={{whiteSpace: 'pre-wrap', overflowWrap: 'anywhere'}}>{JSON.stringify(item.evidence, null, 2)}</pre>}</details>)}</div>
          <div className="toolbar"><button type="button" className="secondary" disabled={page === 0} onClick={() => setPage(v => v - 1)}>{l('Назад', 'Previous')}</button><button type="button" className="secondary" disabled={page + 1 >= pageCount} onClick={() => setPage(v => v + 1)}>{l('Далее', 'Next')}</button></div>
        </article>
      </>}
    </section>
  )
}
