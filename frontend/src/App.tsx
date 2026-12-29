import { lazy, Suspense, useState } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { ChatPage } from './pages/ChatPage'
import { WizardPage } from './pages/WizardPage'
import { useAppState } from './state/AppState'

const AgentPage = lazy(() => import('./pages/AgentPage').then(m=>({default:m.AgentPage})))
const ProjectsPage = lazy(() => import('./pages/ProjectsPage').then(m=>({default:m.ProjectsPage})))
const AMCCPage = lazy(() => import('./pages/AMCCPage').then(m=>({default:m.AMCCPage})))
const ComputerPage = lazy(() => import('./pages/ComputerPage').then(m=>({default:m.ComputerPage})))
const HomePage = lazy(() => import('./pages/HomePage').then(m=>({default:m.HomePage})))
const ImagePage = lazy(() => import('./pages/ImagePage').then(m=>({default:m.ImagePage})))
const ModelsPage = lazy(() => import('./pages/ModelsPage').then(m=>({default:m.ModelsPage})))
const PendingPage = lazy(() => import('./pages/PendingPage').then(m=>({default:m.PendingPage})))
const PermissionsPage = lazy(() => import('./pages/PermissionsPage').then(m=>({default:m.PermissionsPage})))
const LabPage = lazy(() => import('./pages/LabPage').then(m=>({default:m.LabPage})))
const ResearchPage = lazy(() => import('./pages/ResearchPage').then(m=>({default:m.ResearchPage})))
const SecurityPage = lazy(() => import('./pages/SecurityPage').then(m=>({default:m.SecurityPage})))
const SettingsPage = lazy(() => import('./pages/SettingsPage').then(m=>({default:m.SettingsPage})))
const SystemPage = lazy(() => import('./pages/SystemPage').then(m=>({default:m.SystemPage})))
const TasksPage = lazy(() => import('./pages/TasksPage').then(m=>({default:m.TasksPage})))
const VoicePage = lazy(() => import('./pages/VoicePage').then(m=>({default:m.VoicePage})))

export default function App() {
  const { settings, settingsReady, backendOnline, t } = useAppState()
  const [wizardDone, setWizardDone] = useState(false)
  const showWizard = backendOnline && settingsReady && settings && !settings.first_launch_complete && !wizardDone

  if (!settingsReady && backendOnline) {
    return (
      <div className="wizard">
        <section className="page wizard-card">
          <p>{t.status.connecting}</p>
        </section>
      </div>
    )
  }

  if (showWizard) {
    return <WizardPage onDone={() => setWizardDone(true)} />
  }

  return (
    <Suspense fallback={<div className="banner">{t.status.connecting}</div>}><Routes>
      <Route element={<Layout />}>
        <Route index element={<Navigate to="/chat" replace />} />
        <Route path="home" element={<HomePage />} />
        <Route path="chat" element={<ChatPage />} />
        <Route path="tasks" element={<TasksPage />} />
        <Route path="agent" element={<AgentPage />} />
        <Route path="writer" element={<PendingPage moduleId="writer" />} />
        <Route path="image" element={<ImagePage />} />
        <Route path="permissions" element={<PermissionsPage />} />
        <Route path="lab" element={<LabPage />} />
        <Route path="research" element={<ResearchPage />} />
        <Route path="security" element={<SecurityPage />} />
        <Route path="computer" element={<ComputerPage />} />
        <Route path="voice" element={<VoicePage />} />
        <Route path="training" element={<PendingPage moduleId="trainer" />} />
        <Route path="models" element={<ModelsPage />} />
        <Route path="knowledge" element={<PendingPage moduleId="knowledge" />} />
        <Route path="projects" element={<ProjectsPage />} />
        <Route path="amcc" element={<AMCCPage />} />
        <Route path="system" element={<SystemPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes></Suspense>
  )
}
