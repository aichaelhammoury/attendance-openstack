import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { useAuth } from '../auth/AuthContext';

const ROLE_LABEL = { teacher: 'Enseignant', admin: 'Administration', service: 'Service' } as const;

/** En-tête + garde : sans session, renvoie vers /login en mémorisant la page demandée. */
export default function Layout() {
  const { user, loading, logout } = useAuth();
  const location = useLocation();

  if (loading) return <p className="muted center">Chargement…</p>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;

  return (
    <>
      <header className="topbar">
        <span className="brand">Présences ENSA</span>
        <span className="user">
          <span>{user.name ?? user.username}</span>
          <span className="muted"> · {user.roles.map((r) => ROLE_LABEL[r]).join(', ')}</span>
        </span>
        <button type="button" className="secondary" onClick={() => void logout()}>Déconnexion</button>
      </header>
      <main className="content">
        <Outlet />
      </main>
    </>
  );
}
