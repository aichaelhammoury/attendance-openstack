import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ApiError } from '../api/client';
import { listPhotos, uploadPhoto } from '../api/endpoints';
import type { ClassPhoto, PhotoStatus } from '../api/types';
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
  const [selected, setSelected] = useState<PreparedPhoto | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  // Même clé tant que la même photo n'est pas acceptée : un nouvel essai ne crée pas de doublon
  const idempotencyKey = useRef<string>(crypto.randomUUID());

  const refresh = useCallback(async () => {
    try {
      setPhotos(await listPhotos(sessionId));
    } catch (e) {
      setError(errorText(e));
    }
  }, [sessionId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  // Tant qu'une photo est en cours de traitement, on redemande son état toutes les 3 s
  const pending = photos?.some((p) => p.status === 'UPLOADED' || p.status === 'STORED') ?? false;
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

  const active = photos?.filter((p) => p.status !== 'FAILED').length ?? 0;
  const full = active >= MAX_PHOTOS;

  return (
    <section>
      <p><Link to="/">← Séances</Link></p>
      <h1>Photo de la séance</h1>
      <p className="muted">
        Prenez la classe entière, de face et bien éclairée. Jusqu'à {MAX_PHOTOS} photos pour une grande salle.
      </p>

      <div className="card upload">
        <div className="pickers">
          {/* capture : ouvre directement l'appareil photo arrière du téléphone */}
          <label className={`button${busy || full ? ' disabled' : ''}`}>
            Prendre une photo
            <input type="file" accept="image/jpeg,image/png" capture="environment" onChange={onFile} disabled={busy || full} className="visually-hidden" />
          </label>
          <label className={`button secondary${busy || full ? ' disabled' : ''}`}>
            Choisir un fichier
            <input type="file" accept="image/jpeg,image/png" onChange={onFile} disabled={busy || full} className="visually-hidden" data-testid="file-input" />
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

        {error && <p className="error" role="alert">{error}</p>}
        {notice && <p className="ok" role="status">{notice}</p>}
      </div>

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
