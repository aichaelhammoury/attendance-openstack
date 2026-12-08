import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ApiError } from '../api/client';
import { closeSession, getSession, listPhotos, uploadPhoto } from '../api/endpoints';
import type { ClassPhoto, PhotoStatus, SessionStatus } from '../api/types';
import { STATUS_LABEL } from '../labels';
import { preparePhoto, type PreparedPhoto } from '../upload/compress';

const PHOTO_LABEL: Record<PhotoStatus, string> = {
  UPLOADED: 'Envoyée, traitement en cours…',
  STORED: 'Enregistrée, reconnaissance en attente…',
  RECOGNIZED: 'Analysée',
  FAILED: 'Échec du traitement',
};
const PHOTO_BADGE: Record<PhotoStatus, string> = {
  UPLOADED: 'processing',
  STORED: 'processing',
  RECOGNIZED: 'ready',
  FAILED: 'failed',
};
const POLL_MS = 3000;
const MAX_PHOTOS = 5;

function sizeText(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} Mo` : `${Math.ceil(bytes / 1024)} Ko`;
}

function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 503) return 'Le service est momentanément indisponible. Réessayez : la photo ne sera pas envoyée deux fois.';
    return e.message;
  }
  if (e instanceof Error) return e.message;
  return "L'envoi a échoué. Vérifiez la connexion et réessayez.";
}

export default function UploadPage() {
  const { sessionId = '' } = useParams();
  const [photos, setPhotos] = useState<ClassPhoto[] | null>(null);
  // Statut de la séance : OPEN tant que l'enseignant envoie, puis PROCESSING → READY après « Terminer »
  const [status, setStatus] = useState<SessionStatus | null>(null);
  const [closing, setClosing] = useState(false);
  const [selected, setSelected] = useState<PreparedPhoto | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // Même clé tant que la même photo n'est pas acceptée : un nouvel essai ne crée pas de doublon
  const idempotencyKey = useRef<string>(crypto.randomUUID());

  const refresh = useCallback(async () => {
    try {
      const [list, session] = await Promise.all([listPhotos(sessionId), getSession(sessionId)]);
      setPhotos(list);
      setStatus(session.status);
    } catch (e) {
      setError(errorText(e));
    }
  }, [sessionId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Tant qu'une photo ou la séance est en cours de traitement, on redemande leur état toutes les 3 s
  const pending =
    status === 'PROCESSING' || (photos?.some((p) => p.status === 'UPLOADED' || p.status === 'STORED') ?? false);
  useEffect(() => {
    if (!pending) return;
    const timer = setInterval(() => void refresh(), POLL_MS);
    return () => clearInterval(timer);
  }, [pending, refresh]);

  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview);
  }, [preview]);

  async function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = ''; // permet de rechoisir le même fichier
    if (!file) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const prepared = await preparePhoto(file);
      setSelected(prepared);
      setPreview(URL.createObjectURL(prepared.blob));
      idempotencyKey.current = crypto.randomUUID(); // nouvelle photo = nouvelle clé
    } catch (err) {
      setSelected(null);
      setPreview(null);
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function onSend() {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      await uploadPhoto(sessionId, selected.blob, selected.name, idempotencyKey.current);
      setSelected(null);
      setPreview(null);
      setNotice('Photo envoyée, traitement en cours…');
      await refresh();
    } catch (e) {
      setError(errorText(e)); // la photo reste sélectionnée pour pouvoir réessayer
    } finally {
      setBusy(false);
    }
  }

  async function onClose() {
    setClosing(true);
    setError(null);
    setNotice(null);
    try {
      const result = await closeSession(sessionId);
      setStatus(result.status); // PROCESSING, ou READY tout de suite si tout est déjà traité
    } catch (e) {
      setError(errorText(e));
    } finally {
      setClosing(false);
    }
  }

  const active = photos?.filter((p) => p.status !== 'FAILED').length ?? 0;
  const full = active >= MAX_PHOTOS;
  const open = status === 'OPEN';
  const locked = busy || full || !open;

  return (
    <section>
      <p><Link to="/">← Séances</Link></p>
      <h1>Photo de la séance</h1>
      <p className="muted">
        Prenez la classe entière, de face et bien éclairée. Jusqu'à {MAX_PHOTOS} photos pour une grande salle.
      </p>

      {status && (
        <p className="session-state">
          Séance : <span className={`badge badge-${status.toLowerCase()}`}>{STATUS_LABEL[status]}</span>
        </p>
      )}

      {open && <div className="card upload">
        <div className="pickers">
          {/* capture : ouvre directement l'appareil photo arrière du téléphone */}
          <label className={`button${locked ? ' disabled' : ''}`}>
            Prendre une photo
            <input type="file" accept="image/jpeg,image/png" capture="environment" onChange={onFile} disabled={locked} className="visually-hidden" />
          </label>
          <label className={`button secondary${locked ? ' disabled' : ''}`}>
            Choisir un fichier
            <input type="file" accept="image/jpeg,image/png" onChange={onFile} disabled={locked} className="visually-hidden" data-testid="file-input" />
          </label>
        </div>

        {full && <p className="muted">Limite de {MAX_PHOTOS} photos atteinte pour cette séance.</p>}

        {selected && preview && (
          <div className="preview">
            <img src={preview} alt="Aperçu de la photo choisie" />
            <p className="muted">
              {selected.name} · {sizeText(selected.blob.size)}
              {selected.compressed ? ' (compressée)' : ''}
            </p>
            <button type="button" onClick={() => void onSend()} disabled={busy}>
              {busy ? 'Envoi…' : 'Envoyer la photo'}
            </button>
          </div>
        )}

        {notice && <p className="ok" role="status">{notice}</p>}

        {/* Fin de l'envoi (POST /close, T32) : la comparaison P/A démarre quand tout est traité */}
        <div className="close-session">
          <button type="button" className="secondary" onClick={() => void onClose()}
            disabled={closing || busy || !photos || photos.length === 0 || selected !== null}>
            {closing ? 'Clôture…' : 'Terminer la séance'}
          </button>
          <p className="muted">
            {photos?.length === 0
              ? 'Envoyez au moins une photo avant de terminer la séance.'
              : selected
                ? "Envoyez d'abord la photo choisie."
                : 'Quand toutes les photos sont envoyées. Ensuite, plus aucune photo ne sera acceptée.'}
          </p>
        </div>
      </div>}

      {error && <p className="error" role="alert">{error}</p>}
      {status === 'PROCESSING' && (
        <p className="ok" role="status">Séance terminée : reconnaissance en cours, la liste sera prête dans quelques instants…</p>
      )}
      {status === 'READY' && (
        <p className="ok" role="status">
          Liste de présence prête. <Link to={`/sessions/${sessionId}`}>Voir la liste</Link>
        </p>
      )}
      {status === 'FAILED' && (
        <p className="error" role="alert">Le traitement a échoué pour toutes les photos de cette séance.</p>
      )}

      <h2>Photos envoyées</h2>
      {!photos && <p className="muted">Chargement…</p>}
      {photos?.length === 0 && <p className="muted">Aucune photo pour cette séance.</p>}
      <ul className="sessions">
        {photos?.map((p, i) => (
          <li key={p.id} className="card session">
            <div>
              <strong>Photo {i + 1}</strong>
              <span className="muted"> · {sizeText(p.size_bytes)} · {new Date(p.uploaded_at).toLocaleTimeString('fr-FR')}</span>
            </div>
            <div className="session-meta">
              <span className={`badge badge-${PHOTO_BADGE[p.status]}`}>{PHOTO_LABEL[p.status]}</span>
              {p.faces_detected != null && <span className="muted">{p.faces_detected} visages</span>}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}
