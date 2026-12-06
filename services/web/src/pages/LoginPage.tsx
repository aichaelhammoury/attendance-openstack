import { useState, type FormEvent } from 'react';
import { Navigate, useLocation, useNavigate } from 'react-router-dom';
import { ApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';

const MOCK = import.meta.env.VITE_API_MODE !== 'api';

function message(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.status === 401) return 'Nom d\'utilisateur ou mot de passe incorrect.';
    if (err.status === 403) return 'Votre compte n\'a pas accès à l\'application.';
    if (err.status === 429) return 'Trop de tentatives. Réessayez dans quelques minutes.';
    if (err.status === 503) return 'Service de connexion indisponible. Réessayez plus tard.';
    return err.message;
  }
  return 'Impossible de joindre le serveur.';
}

export default function LoginPage() {
  const { user, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const from = (location.state as { from?: string } | null)?.from ?? '/';
  if (user) return <Navigate to={from} replace />;

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await login(username.trim(), password);
      navigate(from, { replace: true });
    } catch (err) {
      setError(message(err));
      setPassword('');
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <form className="card" onSubmit={onSubmit} aria-labelledby="login-title">
        <h1 id="login-title">Présences ENSA</h1>
        <p className="muted">Connectez-vous avec votre compte de l'école.</p>

        <label htmlFor="username">Nom d'utilisateur</label>
        <input id="username" autoComplete="username" required value={username}
               onChange={(e) => setUsername(e.target.value)} />

        <label htmlFor="password">Mot de passe</label>
        <input id="password" type="password" autoComplete="current-password" required value={password}
               onChange={(e) => setPassword(e.target.value)} />

        {error && <p className="error" role="alert">{error}</p>}

        <button type="submit" disabled={busy}>{busy ? 'Connexion…' : 'Se connecter'}</button>

        {MOCK && (
          <p className="hint">
            Mode démo : <code>prof.demo</code> / <code>demo</code> (enseignant) ou <code>admin.demo</code> / <code>demo</code>
          </p>
        )}
      </form>
    </main>
  );
}
