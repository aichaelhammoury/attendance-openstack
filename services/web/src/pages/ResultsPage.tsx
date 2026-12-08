// T34 (Sprint 07) : liste P/A d'une séance, correction manuelle par l'enseignant, exports.
// Contrat : GET /sessions/{id}/attendance, PATCH /sessions/{id}/attendance/{student_id},
// GET /sessions/{id}/export?format= (attendance-service, T04 ; serveur : T32).
import { useEffect, useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ApiError } from '../api/client';
import { correctAttendance, downloadExport, getAttendance, getSession } from '../api/endpoints';
import type { AttendanceRecord, AttendanceSheet, AttendanceStatus, ExportFormat, Session } from '../api/types';
import { useAuth } from '../auth/AuthContext';

/** Sous ce score, l'étudiant est marqué « à vérifier » (indication pour l'enseignant ; seuil de présence : 0,363). */
export const LOW_CONFIDENCE = 0.45;

type Filter = 'all' | AttendanceStatus | 'check';

const errorText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

function formatDate(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString('fr-FR', { weekday: 'long', day: 'numeric', month: 'long' });
}

const score = (value: number) => value.toFixed(2).replace('.', ',');
const needsCheck = (r: AttendanceRecord) =>
  r.source === 'FACE' && r.status === 'P' && r.confidence != null && r.confidence < LOW_CONFIDENCE;

/** Télécharge un Blob sous le nom donné (le JWT empêche un simple lien vers l'API). */
function saveFile(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

function CorrectionForm({ sessionId, record, onSaved, onCancel }: {
  sessionId: string;
  record: AttendanceRecord;
  onSaved: (updated: AttendanceRecord) => void;
  onCancel: () => void;
}) {
  const target: AttendanceStatus = record.status === 'P' ? 'A' : 'P';
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputId = `raison-${record.student_id}`;

  async function submit(event: FormEvent) {
    event.preventDefault();
    const text = reason.trim();
    if (text.length < 3) {
      setError('Indiquez la raison de la correction (3 caractères minimum).');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onSaved(await correctAttendance(sessionId, record.student_id, { status: target, reason: text }));
    } catch (e) {
      setError(errorText(e, "La correction n'a pas pu être enregistrée. Réessayez."));
      setBusy(false);
    }
  }

  return (
    <form className="correction" onSubmit={submit}>
      <label htmlFor={inputId}>Raison de la correction</label>
      <input id={inputId} value={reason} maxLength={200} autoFocus
        placeholder={target === 'P' ? 'Ex. visage caché sur la photo' : 'Ex. confondu avec un autre étudiant'}
        onChange={(e) => setReason(e.target.value)} />
      <div className="actions">
        <button type="submit" disabled={busy}>{target === 'P' ? 'Marquer présent' : 'Marquer absent'}</button>
        <button type="button" className="secondary" disabled={busy} onClick={onCancel}>Annuler</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  );
}

export default function ResultsPage() {
  const { sessionId = '' } = useParams();
  const { user } = useAuth();
  const [session, setSession] = useState<Session | null>(null);
  const [sheet, setSheet] = useState<AttendanceSheet | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notReady, setNotReady] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>('all');
  const [editing, setEditing] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [exporting, setExporting] = useState<ExportFormat | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    getSession(sessionId)
      .then(async (s) => {
        if (cancelled) return;
        setSession(s);
        try {
          const loaded = await getAttendance(sessionId);
          if (!cancelled) setSheet(loaded);
        } catch (e) {
          if (cancelled) return;
          if (e instanceof ApiError && e.status === 409) setNotReady(e.message);
          else setError(errorText(e, 'Impossible de charger la liste de présence.'));
        }
      })
      .catch((e) => !cancelled && setError(errorText(e, 'Impossible de charger la séance.')));
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  const canCorrect = !!user && user.roles.includes('teacher') && session?.teacher_id === user.id;

  function saved(updated: AttendanceRecord) {
    setSheet((current) => {
      if (!current) return current;
      const records = current.records.map((r) => (r.student_id === updated.student_id ? updated : r));
      const present = records.filter((r) => r.status === 'P').length;
      return { ...current, records, counts: { ...current.counts, present, absent: records.length - present } };
    });
    setEditing(null);
    setNotice(`${updated.first_name} ${updated.last_name} : ${updated.status === 'P' ? 'présent' : 'absent'} (correction enregistrée).`);
  }

  async function exportAs(format: ExportFormat) {
    setExporting(format);
    setExportError(null);
    try {
      const { blob, filename } = await downloadExport(sessionId, format);
      saveFile(blob, filename ?? `presences_${session?.module_code ?? sessionId}_${session?.date ?? ''}.${format}`);
    } catch (e) {
      setExportError(errorText(e, "L'export a échoué. Réessayez."));
    } finally {
      setExporting(null);
    }
  }

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!session) return <p className="muted">Chargement de la séance…</p>;

  const header = (
    <>
      <p><Link to="/">← Séances</Link></p>
      <h1>Liste de présence</h1>
      <p className="muted">
        {session.module_code ?? 'Séance'} · {formatDate(session.date)} · {session.start_time}
        {session.end_time ? `–${session.end_time}` : ''}{session.room ? ` · ${session.room}` : ''}
      </p>
    </>
  );

  if (notReady) {
    return (
      <section>
        {header}
        <p className="card" role="status">{notReady}</p>
        {canCorrect && (session.status === 'OPEN' || session.status === 'PROCESSING') && (
          <Link className="button" to={`/sessions/${session.id}/upload`}>
            {session.status === 'OPEN' ? 'Envoyer une photo' : 'Suivre le traitement'}
          </Link>
        )}
      </section>
    );
  }
  if (!sheet) return <section>{header}<p className="muted">Chargement de la liste…</p></section>;

  const toCheck = sheet.records.filter(needsCheck).length;
  const shown = sheet.records
    .filter((r) => (filter === 'all' ? true : filter === 'check' ? needsCheck(r) : r.status === filter))
    .sort((a, b) => a.last_name.localeCompare(b.last_name, 'fr') || a.first_name.localeCompare(b.first_name, 'fr'));
  const { present = 0, absent = 0, unknown_faces = 0 } = sheet.counts;

  return (
    <section className="results">
      {header}

      <dl className="counts">
        <div><dt>Présents</dt><dd className="ok">{present}</dd></div>
        <div><dt>Absents</dt><dd className="error">{absent}</dd></div>
        <div><dt>À vérifier</dt><dd>{toCheck + sheet.flagged.length}</dd></div>
        <div><dt>Visages inconnus</dt><dd>{unknown_faces}</dd></div>
      </dl>

      <div className="exports">
        <button type="button" className="secondary" disabled={exporting !== null} onClick={() => void exportAs('csv')}>
          {exporting === 'csv' ? 'Export…' : 'Exporter en CSV'}
        </button>
        <button type="button" className="secondary" disabled={exporting !== null} onClick={() => void exportAs('xlsx')}>
          {exporting === 'xlsx' ? 'Export…' : 'Exporter en Excel'}
        </button>
      </div>
      {exportError && <p className="error" role="alert">{exportError}</p>}
      {notice && <p className="ok" role="status">{notice}</p>}

      <div className="filters" role="group" aria-label="Filtrer la liste">
        {([['all', `Tous (${sheet.records.length})`], ['P', `Présents (${present})`], ['A', `Absents (${absent})`],
          ['check', `À vérifier (${toCheck})`]] as [Filter, string][]).map(([value, label]) => (
          <button key={value} type="button" className={filter === value ? '' : 'secondary'}
            aria-pressed={filter === value} onClick={() => setFilter(value)}>{label}</button>
        ))}
      </div>

      {shown.length === 0 && <p className="muted">Aucun étudiant dans ce filtre.</p>}
      <ul className="roster">
        {shown.map((r) => (
          <li key={r.student_id} className="card student" aria-label={`${r.last_name} ${r.first_name}`}>
            <div className="student-main">
              <div>
                <strong>{r.last_name} {r.first_name}</strong>
                <span className="muted"> · {r.cne}</span>
              </div>
              <span className={`badge badge-${r.status === 'P' ? 'ready' : 'failed'}`}>
                {r.status === 'P' ? 'Présent' : 'Absent'}
              </span>
            </div>
            <div className="student-meta muted">
              {r.source === 'MANUAL'
                ? <span>Corrigé : {r.correction_reason}</span>
                : r.confidence != null
                  ? <span>Reconnu, score {score(r.confidence)}{needsCheck(r) && <strong className="warn"> · à vérifier</strong>}</span>
                  : <span>Non reconnu sur les photos</span>}
              {canCorrect && editing !== r.student_id && (
                <button type="button" className="secondary small" onClick={() => { setEditing(r.student_id); setNotice(null); }}>
                  Corriger
                </button>
              )}
            </div>
            {editing === r.student_id && (
              <CorrectionForm sessionId={sessionId} record={r} onSaved={saved} onCancel={() => setEditing(null)} />
            )}
          </li>
        ))}
      </ul>

      {sheet.flagged.length > 0 && (
        <>
          <h2>Reconnus mais absents de la liste officielle</h2>
          <p className="muted">Inscrits au module, mais pas sur la liste officielle de la séance : à vérifier avec l'administration.</p>
          <ul className="roster">
            {sheet.flagged.map((f, i) => {
              // Reconnu mais inconnu de la séance (pas inscrit au module) : le serveur n'envoie que l'UUID
              const name = [f.last_name, f.first_name].filter(Boolean).join(' ') || 'Étudiant non inscrit à ce module';
              const details = [f.cne, f.confidence != null ? `score ${score(f.confidence)}` : null].filter(Boolean);
              return (
                <li key={f.student_id ?? i} className="card student">
                  <strong>{name}</strong>
                  {details.length > 0 && <span className="muted"> · {details.join(' · ')}</span>}
                </li>
              );
            })}
          </ul>
        </>
      )}
      {!canCorrect && <p className="muted">Consultation seule : seul l'enseignant de la séance peut corriger la liste.</p>}
    </section>
  );
}
