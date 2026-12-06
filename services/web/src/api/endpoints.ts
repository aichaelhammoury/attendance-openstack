// Un appel par endpoint T04 utilisé par l'interface.
import { api } from './client';
import { tokens } from './tokens';
import type { ClassPhoto, Module, Session, TokenPair, User } from './types';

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
