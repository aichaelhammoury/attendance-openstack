import { Navigate, Route, Routes } from 'react-router-dom';
import Layout from './components/Layout';
import LoginPage from './pages/LoginPage';
import ResultsPage from './pages/ResultsPage';
import SessionsPage from './pages/SessionsPage';
import UploadPage from './pages/UploadPage';

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<Layout />}>
        <Route path="/" element={<SessionsPage />} />
        <Route path="/sessions/:sessionId/upload" element={<UploadPage />} />
        <Route path="/sessions/:sessionId" element={<ResultsPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
