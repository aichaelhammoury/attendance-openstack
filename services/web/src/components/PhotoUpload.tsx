import { useState, type FormEvent } from 'react';
import { uploadPhoto } from '../api/endpoints';

export default function PhotoUpload({ sessionId }: { sessionId: string }) {
  const [file, setFile] = useState<File>();
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || busy) return;
    const form = event.currentTarget;
    setError('');
    setStatus('Envoi en cours…');
    setBusy(true);
    try {
      await uploadPhoto(sessionId, file);
      form.reset();
      setFile(undefined);
      setStatus('Photo envoyée, traitement en cours…');
    } catch (error) {
      setStatus('');
      setError(error instanceof Error ? error.message : 'Échec de l’envoi.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit}>
      <label>
        Choisir une photo
        <input type="file" accept="image/jpeg,image/png" disabled={busy}
          onChange={(event) => setFile(event.target.files?.[0])} />
      </label>
      <label>
        Prendre une photo
        <input type="file" accept="image/jpeg,image/png" capture="environment" disabled={busy}
          onChange={(event) => setFile(event.target.files?.[0])} />
      </label>
      {file && <p>{file.name}</p>}
      <button disabled={!file || busy}>Envoyer la photo</button>
      {status && <p role="status">{status}</p>}
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
