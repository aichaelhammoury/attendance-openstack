import type { SessionStatus } from './api/types';

/** Libellés des statuts de séance (contrat T04), partagés par la liste des séances et la page d'upload. */
export const STATUS_LABEL: Record<SessionStatus, string> = {
  OPEN: 'Ouverte',
  PROCESSING: 'En traitement',
  READY: 'Liste prête',
  FAILED: 'Échec',
};
