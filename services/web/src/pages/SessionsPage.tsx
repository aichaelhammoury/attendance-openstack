import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import SessionCreate from '../components/SessionCreate';
import { ApiError } from '../api/client';
import { listModules, listSessions } from '../api/endpoints';
import type { Module, Session } from '../api/types';
import { useAuth } from '../auth/AuthContext';
import { STATUS_LABEL } from '../labels';

function formatDate(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString('fr-FR', { weekday: 'short', day: 'numeric', month: 'short' });
}

const errorText = (e: unknown) => (e instanceof ApiError ? e.message : 'Impossible de charger les données.');

export default function SessionsPage() {
  const { user } = useAuth();
  const isTeacher = user?.roles.includes('teacher') ?? false;
  const [modules, setModules] = useState<Module[] | null>(null);
  const [moduleId, setModuleId] = useState<string>('');
  const [sessions, setSessions] = useState<Session[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listModules()
      .then((list) => {
        setModules(list);
        if (list.length > 0) setModuleId(list[0].id);
      })
      .catch((e) => setError(errorText(e)));
  }, []);

  useEffect(() => {
    if (!moduleId) return;
    let cancelled = false;
    setSessions(null);
    listSessions(moduleId)
      .then((list) => !cancelled && setSessions(list))
      .catch((e) => !cancelled && setError(errorText(e)));
    return () => {
      cancelled = true;
    };
  }, [moduleId]);

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!modules) return <p className="muted">Chargement des modules…</p>;
  if (modules.length === 0) return <p className="muted">Aucun module ne vous est attribué.</p>;

  return (
    <section>
      <div className="toolbar">
        <label htmlFor="module">Module</label>
        <select id="module" value={moduleId} onChange={(e) => setModuleId(e.target.value)}>
          {modules.map((m) => (
            <option key={m.id} value={m.id}>{m.code} · {m.name}</option>
          ))}
        </select>
        {isTeacher && (
          <SessionCreate key={moduleId} moduleId={moduleId}
            onCreated={(session) => setSessions((current) => [session, ...(current ?? [])])} />
        )}
      </div>

      <h2>Séances</h2>
      {!sessions && <p className="muted">Chargement des séances…</p>}
      {sessions?.length === 0 && <p className="muted">Aucune séance pour ce module.</p>}
      <ul className="sessions">
        {sessions?.map((s) => (
          <li key={s.id} className="card session">
            <div>
              <strong>{formatDate(s.date)}</strong>
              <span className="muted"> · {s.start_time}{s.end_time ? `–${s.end_time}` : ''}{s.room ? ` · ${s.room}` : ''}</span>
            </div>
            <div className="session-meta">
              <span className={`badge badge-${s.status.toLowerCase()}`}>{STATUS_LABEL[s.status]}</span>
              <span className="muted">{s.photo_count} photo{s.photo_count > 1 ? 's' : ''}</span>
              {isTeacher && s.status === 'OPEN' && (
                <Link className="button small" to={`/sessions/${s.id}/upload`}>Envoyer une photo</Link>
              )}
              {/* Séance terminée (POST /close) : plus d'envoi, on suit seulement le traitement */}
              {isTeacher && s.status === 'PROCESSING' && (
                <Link className="button small secondary" to={`/sessions/${s.id}/upload`}>Suivre le traitement</Link>
              )}
              {s.status === 'READY' && (
                <Link className="button small" to={`/sessions/${s.id}`}>Voir la liste</Link>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
