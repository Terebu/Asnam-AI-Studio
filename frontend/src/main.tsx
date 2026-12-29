import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App'
import { AppStateProvider } from './state/AppState'
import { ChatSessionProvider } from './state/ChatSession'
import './index.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter>
      <AppStateProvider>
        <ChatSessionProvider>
          <App />
        </ChatSessionProvider>
      </AppStateProvider>
    </BrowserRouter>
  </StrictMode>,
)
