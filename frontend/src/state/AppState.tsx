import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  useRef,
  type ReactNode,
} from 'react'
import { api } from '../api/client'
import type { AppSettings, HardwareReport, HealthResponse, ModuleStatus } from '../api/types'
import { messages, type Messages } from '../i18n/messages'

interface AppStateValue {
  health: HealthResponse | null
  hardware: HardwareReport | null
  settings: AppSettings | null
  settingsReady: boolean
  modules: ModuleStatus[]
  backendOnline: boolean
  loading: boolean
  error: string | null
  t: Messages
  refresh: (includeSettings?: boolean) => Promise<void>
  saveSettings: (patch: Partial<AppSettings>) => Promise<void>
}

const AppStateContext = createContext<AppStateValue | null>(null)

const fallbackSettings: AppSettings = {
  theme: 'dark',
  language: 'en',
  ui_scale: 1,
  models_dir: '',
  confirm_large_downloads: true,
  large_download_threshold_gb: 4,
  auto_unload_models: true,
  prefer_gpu: true,
  log_level: 'INFO',
  minimize_to_tray: true,
  close_to_tray: false,
  ui_mode: 'simple',
  preview_quality: 'balanced',
  first_launch_complete: false,
  speak_replies: false,
}

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [hardware, setHardware] = useState<HardwareReport | null>(null)
  const [settings, setSettings] = useState<AppSettings | null>(null)
  const [modules, setModules] = useState<ModuleStatus[]>([])
  const [backendOnline, setBackendOnline] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const refreshing=useRef(false)
  const lastHardware=useRef(0)
  const refresh = useCallback(async (includeSettings = false) => {
    if(refreshing.current)return
    refreshing.current=true
    try {
      const nextHealth = await api.health()
      setHealth(nextHealth)
      setBackendOnline(true)
      if(includeSettings || Date.now()-lastHardware.current>60000){
        lastHardware.current=Date.now();
        const [h,m]=await Promise.allSettled([api.hardware(),api.modules()]);
        if(h.status==='fulfilled')setHardware(h.value);if(m.status==='fulfilled')setModules(m.value)
      }
      if (includeSettings) {
        setSettings(await api.settings())
      }
      setError(null)
    } catch (err) {
      setBackendOnline(false)
      setError(err instanceof Error ? err.message : 'Backend unavailable')
    } finally {
      refreshing.current=false
      setLoading(false)
    }
  }, [])

  const saveSettings = useCallback(async (patch: Partial<AppSettings>) => {
    const next = await api.updateSettings(patch)
    setSettings(next)
  }, [])

  useEffect(() => {
    void refresh(true)
    const timer = window.setInterval(() => {
      if(!document.hidden)void refresh(false)
    }, backendOnline ? 20000 : 3500)
    return () => window.clearInterval(timer)
  }, [refresh, backendOnline])

  const activeSettings = settings ?? fallbackSettings
  const t = messages[activeSettings.language]

  useEffect(() => {
    document.documentElement.dataset.theme = activeSettings.theme
    document.documentElement.lang = activeSettings.language
    document.documentElement.style.setProperty('--ui-scale', String(activeSettings.ui_scale))
  }, [activeSettings.theme, activeSettings.language, activeSettings.ui_scale])

  const value = useMemo<AppStateValue>(
    () => ({
      health,
      hardware,
      settings: activeSettings,
      settingsReady: settings !== null,
      modules,
      backendOnline,
      loading,
      error,
      t,
      refresh,
      saveSettings,
    }),
    [
      health,
      hardware,
      activeSettings,
      settings,
      modules,
      backendOnline,
      loading,
      error,
      t,
      refresh,
      saveSettings,
    ],
  )

  return <AppStateContext.Provider value={value}>{children}</AppStateContext.Provider>
}

export function useAppState(): AppStateValue {
  const value = useContext(AppStateContext)
  if (!value) {
    throw new Error('useAppState must be used within AppStateProvider')
  }
  return value
}
