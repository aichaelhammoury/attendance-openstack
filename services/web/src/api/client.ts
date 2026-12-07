import { tokens } from './tokens';
import type { Problem, TokenPair } from './types';

const BASE = import.meta.env.VITE_API_BASE ?? '/api';

/** Erreur HTTP avec le corps RFC 7807 quand le service en renvoie un. */
export class ApiError extends Error {
  constructor(public status: number, public problem?: Problem) {
    super(problem?.detail ?? problem?.title ?? `Erreur HTTP ${status}`);
  }
}

type Options = { method?: string; body?: unknown; auth?: boolean; headers?: Record<string, string> };

let onSessionExpired: () => void = () => {};
/** Appelé quand le refresh échoue : l'application renvoie vers la page de connexion. */
export function setSessionExpiredHandler(fn: () => void): void {
  onSessionExpired = fn;
}

async function send(path: string, { method = 'GET', body, auth = true, headers: extra }: Options): Promise<Response> {
  const headers: Record<string, string> = { Accept: 'application/json', ...extra };
  // FormData (upload de photo) : le navigateur pose lui-même Content-Type avec la frontière multipart
  const isForm = body instanceof FormData;
  if (body !== undefined && !isForm) headers['Content-Type'] = 'application/json';
  const access = tokens.getAccess();
  if (auth && access) headers.Authorization = `Bearer ${access}`;
  return fetch(BASE + path, {
    method,
    headers,
    body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
    credentials: 'same-origin',
  });
}

async function toError(res: Response): Promise<ApiError> {
  let problem: Problem | undefined;
  try {
    problem = (await res.json()) as Problem;
  } catch {
    /* corps vide ou non JSON */
  }
  return new ApiError(res.status, problem);
}

// Un seul refresh à la fois, même si plusieurs requêtes reçoivent 401 en même temps.
let refreshing: Promise<boolean> | null = null;

export function refreshSession(): Promise<boolean> {
  const refresh = tokens.getRefresh();
  if (!refresh) return Promise.resolve(false);
  refreshing ??= (async () => {
    try {
      const res = await send('/auth/refresh', { method: 'POST', body: { refresh_token: refresh }, auth: false });
      if (!res.ok) return false;
      const pair = (await res.json()) as TokenPair;
      tokens.set(pair.access_token, pair.refresh_token);
      return true;
    } catch {
      return false;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

/** Envoie la requête ; sur 401, tente un refresh puis rejoue une fois. Lève ApiError si la réponse n'est pas 2xx. */
async function authorized(path: string, options: Options): Promise<Response> {
  let res = await send(path, options);
  if (res.status === 401 && options.auth !== false) {
    if (await refreshSession()) {
      res = await send(path, options);
    } else {
      tokens.clear();
      onSessionExpired();
    }
  }
  if (!res.ok) throw await toError(res);
  return res;
}

/** Requête authentifiée (JSON ou FormData) ; réponse JSON. */
export async function api<T>(path: string, options: Options = {}): Promise<T> {
  const res = await authorized(path, options);
  return (res.status === 204 ? undefined : await res.json()) as T;
}

/** Nom de fichier proposé par le serveur (Content-Disposition: attachment; filename="..."). */
export function filenameFrom(disposition: string | null): string | null {
  const match = disposition?.match(/filename\*?=(?:UTF-8'')?"?([^";]+)"?/i);
  return match ? decodeURIComponent(match[1]) : null;
}

/** Téléchargement authentifié d'un fichier (export CSV, Excel…) : le JWT ne peut pas passer par un simple lien. */
export async function apiFile(path: string, accept: string): Promise<{ blob: Blob; filename: string | null }> {
  const res = await authorized(path, { headers: { Accept: accept } });
  return { blob: await res.blob(), filename: filenameFrom(res.headers.get('Content-Disposition')) };
}
