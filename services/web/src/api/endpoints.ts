// Un appel par endpoint T04 utilisé par l'interface.
import { api } from './client';
import { tokens } from './tokens';
import type { Module, Session, TokenPair, User } from './types';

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

export function uploadPhoto(sessionId: string, file: File) {
  const body = new FormData();
  body.append('file', file);
  return api<{ id: string }>(`/attendance/sessions/${encodeURIComponent(sessionId)}/photos`, { method: 'POST', body });
}
