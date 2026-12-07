// Un appel par endpoint T04 utilisé par l'interface.
import { api, apiFile } from './client';
import { tokens } from './tokens';
import type {
  AttendanceCorrection, AttendanceRecord, AttendanceSheet, ClassPhoto, ExportFormat, Module, Session, SessionCloseResult,
  TokenPair, User,
} from './types';

export async function login(username: string, password: string): Promise<User> {
  const pair = await api<TokenPair>('/auth/login', { method: 'POST', body: { username, password }, auth: false });
  tokens.set(pair.access_token, pair.refresh_token);
  return pair.user;
}

export async function logout(): Promise<void> {
  const refresh = tokens.getRefresh();
  try {
    if (refresh) await api<void>('/auth/logout', { method: 'POST', body: { refresh_token: refresh } });
  } finally {
    tokens.clear(); // même si le serveur ne répond pas, on oublie les jetons localement
  }
}

export const me = () => api<User>('/auth/me');

/** student-service : GET /modules (un teacher ne voit que les siens) */
export const listModules = () => api<Module[]>('/students/modules');

/** attendance-service : GET /sessions?module_id= */
export const listSessions = (moduleId: string) =>
  api<Session[]>(`/attendance/sessions?module_id=${encodeURIComponent(moduleId)}`);

/** attendance-service : POST /sessions/{id}/photos (T24) → 202, photo en état UPLOADED */
export function uploadPhoto(sessionId: string, file: Blob, fileName: string, idempotencyKey: string) {
  const form = new FormData();
  form.append('file', file, fileName);
  return api<ClassPhoto>(`/attendance/sessions/${encodeURIComponent(sessionId)}/photos`, {
    method: 'POST',
    body: form,
    headers: { 'Idempotency-Key': idempotencyKey }, // même clé si on réessaie : pas de doublon
  });
}

/** attendance-service : GET /sessions/{id}/photos */
export const listPhotos = (sessionId: string) =>
  api<ClassPhoto[]>(`/attendance/sessions/${encodeURIComponent(sessionId)}/photos`);

/**
 * attendance-service : POST /sessions/{id}/close (T32) : l'enseignant a fini d'envoyer ses photos.
 * OPEN → PROCESSING, puis READY quand la dernière photo est traitée. Un second appel renvoie le statut actuel.
 */
export const closeSession = (sessionId: string) =>
  api<SessionCloseResult>(`/attendance/sessions/${encodeURIComponent(sessionId)}/close`, { method: 'POST' });

/** attendance-service : GET /sessions/{id} (détail et état du traitement) */
export const getSession = (sessionId: string) =>
  api<Session>(`/attendance/sessions/${encodeURIComponent(sessionId)}`);

/** attendance-service : GET /sessions/{id}/attendance (T32, T34) ; 409 tant que la séance n'est pas READY */
export const getAttendance = (sessionId: string) =>
  api<AttendanceSheet>(`/attendance/sessions/${encodeURIComponent(sessionId)}/attendance`);

/** attendance-service : PATCH /sessions/{id}/attendance/{student_id} (correction manuelle, T34) */
export const correctAttendance = (sessionId: string, studentId: string, correction: AttendanceCorrection) =>
  api<AttendanceRecord>(
    `/attendance/sessions/${encodeURIComponent(sessionId)}/attendance/${encodeURIComponent(studentId)}`,
    { method: 'PATCH', body: correction },
  );

export const EXPORT_TYPES: Record<ExportFormat, string> = {
  csv: 'text/csv',
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  pdf: 'application/pdf',
};

/** attendance-service : GET /sessions/{id}/export?format= (T32) */
export const downloadExport = (sessionId: string, format: ExportFormat) =>
  apiFile(`/attendance/sessions/${encodeURIComponent(sessionId)}/export?format=${format}`, EXPORT_TYPES[format]);
