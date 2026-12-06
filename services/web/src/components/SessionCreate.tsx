import { useState, type FormEvent } from 'react';
import { api } from '../api/client';
import type { Session } from '../api/types';

export default function SessionCreate({ moduleId, onCreated }: {
  moduleId: string;
  onCreated: (session: Session) => void;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError('');
    try {
      const session = await api<Session>('/attendance/sessions', {
        method: 'POST',
        body: { ...fields, module_id: moduleId },
      });
      setOpen(false);
      onCreated(session);
    } catch (error) {
      setError(error instanceof Error ? error.message : 'Impossible de créer la séance.');
    } finally {
      setBusy(false);
    }
  }

  if (!open) return <button type="button" onClick={() => setOpen(true)}>Nouvelle séance</button>;

  return (
    <form onSubmit={submit}>
      <label>Date <input type="date" name="date" required /></label>
      <label>Début <input type="time" name="start_time" required /></label>
      <label>Fin <input type="time" name="end_time" required /></label>
      <label>Salle <input name="room" maxLength={20} /></label>
      <button type="submit" disabled={busy}>Créer la séance</button>
      <button type="button" disabled={busy} onClick={() => setOpen(false)}>Annuler</button>
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
