import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter } from 'react-router-dom';
import App from './App';
import { installMockApi } from './api/mock';
import { AuthProvider } from './auth/AuthContext';
import './styles.css';

// Par défaut l'API est simulée : l'UI marche sans backend (Sprint 04).
if (import.meta.env.VITE_API_MODE !== 'api') installMockApi();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </BrowserRouter>
  </StrictMode>,
);
