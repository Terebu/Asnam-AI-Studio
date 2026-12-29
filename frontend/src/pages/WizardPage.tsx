import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { LanguageCode } from '../api/types'
import { messages } from '../i18n/messages'
import { useAppState } from '../state/AppState'
import './WizardPage.css'

const tour = {
  en: {
    steps: ['Your device', 'Your workspace', 'Control and safety'], next: 'Continue', back: 'Back', skip: 'Skip tour and start', retry: 'Retry detection', scanning: 'Checking your device…', notRequired: 'You can finish setup without a model.',
    startNote: 'You decide when to download models, run an agent, use the internet or start a schedule. Nothing is enabled by this tour.',
    model: 'Models & downloads', modelText: 'Use a local language model in Chat. In Models, inspect a Hugging Face repository, choose a GGUF or compatible image checkpoint, review its size and start the download explicitly. Existing models can be reused.',
    chat: 'Chat & attachments', chatText: 'Select a model and Chat or Tools mode. Attach supported images, audio, video or source/text files; local tools supply evidence to the model. Media understanding depends on available engines; a text-only model does not become a vision model.',
    projects: 'Projects', projectsText: 'Create project folders, start chats inside them or move existing chats. History stays on this device. Removing a folder keeps its conversations.',
    research: 'Research & image', researchText: 'Research can search the web only with your permission. Image generates locally when a compatible engine and checkpoint are available.',
    permissions: 'Permissions & privacy', permissionsText: 'Review file roots, network and tool permissions under All tools → Permissions. Confirm requests you understand. No permission is granted by this setup.',
    agent: 'Agents & Persistence', agentText: 'Choose a model and goal in Agent, set a workspace and limits, then run. Observe progress in Tasks; pause or stop when needed. Persistence uses the selected local model and has bounded resources.',
    amcc: 'AMCC', amccText: 'Run a read-only Ren’Py compatibility audit on an authorized folder or archive. Static analysis is not a real iPhone or Android device test.',
    lab: 'Laboratory', labText: 'Compare bounded prompt experiments on fixed tests. Schedules are off until you explicitly configure one; review results and apply a profile manually. Model weights are not silently changed.',
    resources: 'System resources', resourcesText: 'System reports CPU, RAM, GPU and disk use. Use Models to unload a language model when you need memory. Some local engines are optional and can remain uninstalled.',
  },
  ru: {
    steps: ['Ваш компьютер', 'Ваше пространство', 'Управление и безопасность'], next: 'Продолжить', back: 'Назад', skip: 'Пропустить и начать', retry: 'Повторить проверку', scanning: 'Проверяем компьютер…', notRequired: 'Можно закончить настройку даже без модели.',
    startNote: 'Вы решаете, когда загрузить модели, запустить агента, выйти в интернет или настроить расписание. Мастер ничего не включает автоматически.',
    model: 'Модели и загрузки', modelText: 'Выберите локальную языковую модель в чате. В разделе «Модели» можно проверить репозиторий Hugging Face, выбрать GGUF или совместимый графический чекпойнт, посмотреть размер и самостоятельно начать загрузку. Уже установленные модели можно использовать повторно.',
    chat: 'Чат и вложения', chatText: 'Выберите модель и режим «Чат» или «Инструменты». Прикрепляйте поддерживаемые изображения, аудио, видео, текст или исходники: локальные инструменты передают модели результаты анализа. Возможности зависят от движков; текстовая модель сама по себе не становится визуальной.',
    projects: 'Проекты', projectsText: 'Создавайте папки проектов, начинайте в них новые чаты и переносите существующие. История остаётся на компьютере; удаление папки сохраняет диалоги.',
    research: 'Исследования и изображения', researchText: 'Исследования обращаются к интернету только с вашим разрешением. Генерация графики работает локально при наличии совместимых движка и чекпойнта.',
    permissions: 'Разрешения и приватность', permissionsText: 'В меню «Все инструменты → Разрешения» проверьте доступ к файлам, сети и инструментам. Подтверждайте только понятные запросы. Мастер не выдаёт разрешения.',
    agent: 'Агенты и Persistence', agentText: 'Выберите модель, задачу, рабочую папку и лимиты в разделе «Агент», затем запустите. Следите за прогрессом в «Задачах», ставьте на паузу или останавливайте. Persistence использует выбранную локальную модель в заданных пределах.',
    amcc: 'AMCC', amccText: 'Статическая проверка совместимости Ren’Py читает только разрешённую папку или архив. Это не испытание на настоящем iPhone или Android.',
    lab: 'Лаборатория', labText: 'Сравнивайте ограниченные эксперименты с промптами на фиксированных тестах. Расписание выключено до явной настройки; результаты проверяются, успешный профиль применяется вручную. Веса модели не меняются автоматически.',
    resources: 'Ресурсы компьютера', resourcesText: 'Раздел «Система» показывает процессор, RAM, GPU и диск. Если нужна память, выгрузите языковую модель в разделе «Модели». Необязательные движки можно не устанавливать.',
  },
}

export function WizardPage({ onDone }: { onDone: () => void }) {
  const { settings, saveSettings } = useAppState()
  const [language, setLanguage] = useState<LanguageCode>(settings?.language || 'en')
  const t = messages[language]
  const w = tour[language]
  const [step, setStep] = useState(0)
  const [report, setReport] = useState<Record<string, unknown> | null>(null)
  const [modelsDir, setModelsDir] = useState('')
  const [detectedDir, setDetectedDir] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [detecting, setDetecting] = useState(true)
  const [retry, setRetry] = useState(0)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    let cancelled = false
    setDetecting(true)
    void api.setupStatus().then((payload) => {
      if (cancelled) return
      setReport(payload)
      const directory = String(payload.models_dir || '')
      setDetectedDir(directory)
      setModelsDir(directory)
      setError(null)
    }).catch((err: unknown) => {
      if (!cancelled) setError(err instanceof Error ? err.message : String(err))
    }).finally(() => { if (!cancelled) setDetecting(false) })
    return () => { cancelled = true }
  }, [retry])

  async function finish() {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const changedDir = modelsDir.trim() && modelsDir.trim() !== detectedDir
      let directory = detectedDir
      if (changedDir) {
        const paths = await api.saveSetupPaths({ models_dir: modelsDir.trim() })
        directory = String(paths.models_dir || modelsDir.trim())
      }
      await saveSettings({ ...(directory ? { models_dir: directory } : {}), language, first_launch_complete: true, ui_mode: 'simple' })
      onDone()
    } catch (err) {
      setError(err instanceof Error ? err.message : t.errors.loadFailed)
    } finally { setBusy(false) }
  }

  const hardware = (report?.hardware ?? {}) as Record<string, unknown>
  const cpu = (hardware.cpu ?? {}) as Record<string, unknown>
  const memory = (hardware.memory ?? {}) as Record<string, unknown>
  const gpus = (hardware.gpus as Array<{ name?: string; memory_total_bytes?: number }> | undefined) ?? []
  const existing = (report?.existing ?? {}) as Record<string, unknown>
  const languageModels = (existing.language_models as Array<{ name: string }> | undefined) ?? []
  const recommendations = (report?.recommendations ?? {}) as Record<string, string>
  const feature = (icon: string, title: string, body: string) => <article className="card tour-feature"><span className="tour-icon" aria-hidden="true">{icon}</span><div><h2>{title}</h2><p>{body}</p></div></article>

  return (
    <div className="wizard intro-wizard">
      <section className="page wizard-card tour-card" lang={language} aria-label={t.wizard.title}>
        <header className="page-header tour-header">
          <div className="tour-brand"><span className="brand-mark" aria-hidden="true">A</span><strong>ASNAM AI STUDIO</strong></div>
          <label className="tour-language"><span>{t.settings.language}</span><select aria-label={t.settings.language} value={language} onChange={(event) => setLanguage(event.target.value as LanguageCode)} disabled={busy}><option value="ru">Русский</option><option value="en">English</option></select></label>
          <h1>{t.wizard.title}</h1>
          <p>{t.wizard.intro}</p>
        </header>
        <ol className="tour-steps" aria-label={language === 'ru' ? 'Этапы настройки' : 'Setup steps'}>{w.steps.map((title, index) => <li key={index} aria-current={index === step ? 'step' : undefined} className={index === step ? 'current' : index < step ? 'done' : ''}><span>{index < step ? '✓' : index + 1}</span>{title}</li>)}</ol>
        {error ? <div className="banner error" role="alert">{error}</div> : null}
        <div className="tour-body">
          {step === 0 && <>
            <article className="card">
              <h2>{t.wizard.detected}</h2>
              {detecting ? <p role="status">{w.scanning}</p> : report ? <><p>{[cpu.name && String(cpu.name), memory.total_bytes && `${Math.round(Number(memory.total_bytes) / 1024 ** 3)} GB RAM`, ...gpus.map(gpu => gpu.name)].filter(Boolean).join(' · ')}</p><p className="muted">{recommendations.recommended_llm_size}</p><p className="muted">{recommendations.ram_note}</p></> : <button className="secondary" type="button" onClick={() => setRetry(value => value + 1)}>{w.retry}</button>}
            </article>
            <article className="card tour-models">
              <h2>{t.wizard.existing}</h2>
              <p>{languageModels.length ? languageModels.map(item => item.name).join(', ') : detecting ? w.scanning : t.wizard.noModels}</p>
              <label>{t.wizard.modelsDir}<input value={modelsDir} onChange={(event) => setModelsDir(event.target.value)} disabled={detecting || busy} /></label>
              <p className="muted">{t.wizard.reuse} {w.notRequired}</p>
            </article>
            {feature('◈', w.model, w.modelText)}
          </>}
          {step === 1 && <div className="tour-grid">{feature('◉', w.chat, w.chatText)}{feature('▰', w.projects, w.projectsText)}{feature('⌕', w.research, w.researchText)}</div>}
          {step === 2 && <div className="tour-grid">{feature('⚙', w.permissions, w.permissionsText)}{feature('↻', w.agent, w.agentText)}{feature('✓', w.amcc, w.amccText)}{feature('◇', w.lab, w.labText)}{feature('◫', w.resources, w.resourcesText)}</div>}
        </div>
        <p className="tour-note">{w.startNote}</p>
        <footer className="tour-actions">
          <button type="button" className="secondary" disabled={step === 0 || busy} onClick={() => setStep(value => value - 1)}>{w.back}</button>
          <div className="toolbar wrap"><button type="button" className="secondary" disabled={busy} onClick={() => void finish()}>{w.skip}</button>
            <button type="button" disabled={busy} onClick={() => step === 2 ? void finish() : setStep(value => value + 1)}>{step === 2 ? t.wizard.start : w.next}</button></div>
        </footer>
      </section>
    </div>
  )
}
