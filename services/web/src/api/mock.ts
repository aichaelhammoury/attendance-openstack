// API simulée (VITE_API_MODE=mock) : remplace fetch pour les URL /api/*, en respectant
// les contrats T04 (chemins, corps, codes HTTP, erreurs RFC 7807).
// Le reste de l'application (client.ts, refresh, pages) fonctionne exactement comme avec
// les vrais services : seul le réseau est simulé.

import type { Module, Session, TokenPair, User } from './types';

const BASE = import.meta.env.VITE_API_BASE ?? '/api';
const ACCESS_TTL_S = 900;

const USERS: Record<string, { password: string; user: User }> = {
  'prof.demo': {
    password: 'demo',
    user: { id: 'kid-teacher-0001', username: 'prof.demo', name: 'Prof Démo', email: 'prof.demo@exemple.test', roles: ['teacher'] },
  },
  'admin.demo': {
    password: 'demo',
    user: { id: 'kid-admin-0001', username: 'admin.demo', name: 'Admin Démo', email: 'admin.demo@exemple.test', roles: ['admin'] },
  },
};

const MODULES: Module[] = [
  { id: '6f1c2b9a-0d4e-4a51-9c3b-1e2f3a4b5c61', code: 'CLOUD-S5', name: 'Architecture des services cloud', teacher_id: 'kid-teacher-0001', academic_year: '2026-2027' },
  { id: '6f1c2b9a-0d4e-4a51-9c3b-1e2f3a4b5c62', code: 'SECU-S5', name: 'Sécurité des systèmes', teacher_id: 'kid-teacher-0001', academic_year: '2026-2027' },
  { id: '6f1c2b9a-0d4e-4a51-9c3b-1e2f3a4b5c63', code: 'BDD-S5', name: 'Bases de données avancées', teacher_id: 'kid-teacher-0002', academic_year: '2026-2027' },
];

const createdSessions: Session[] = [];

function sessionsOf(m: Module): Session[] {
  const rows: [string, string, string, Session['status'], number][] = [
    ['2026-12-01', '08:30', '10:30', 'READY', 2],
    ['2026-12-08', '08:30', '10:30', 'PROCESSING', 1],
    ['2026-12-15', '08:30', '10:30', 'OPEN', 0],
  ];
  const examples = rows.map(([date, start, end, status, photos], i) => ({
    id: `${m.id.slice(0, -2)}${i}${m.id.slice(-1)}`,
    module_id: m.id,
    module_code: m.code,
    date,
    start_time: start,
    end_time: end,
    room: 'Amphi B',
    teacher_id: m.teacher_id,
    status,
    official_list_version: 1,
    photo_count: photos,
    created_at: `${date}T07:00:00Z`,
  }));
  return [...createdSessions.filter((session) => session.module_id === m.id), ...examples];
}

const accessTokens = new Map<string, { user: User; exp: number }>();
const refreshTokens = new Map<string, User>();

const rand = () => crypto.randomUUID().replace(/-/g, '');

function issue(user: User): TokenPair {
  const access = `mock.${rand()}`;
  const refresh = rand();
  accessTokens.set(access, { user, exp: Date.now() + ACCESS_TTL_S * 1000 });
  refreshTokens.set(refresh, user);
  return { access_token: access, token_type: 'Bearer', expires_in: ACCESS_TTL_S, refresh_token: refresh, user };
}

function json(status: number, body?: unknown): Response {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { 'Content-Type': status >= 400 ? 'application/problem+json' : 'application/json' },
  });
}

function problem(status: number, title: string, detail: string, instance: string): Response {
  return json(status, { type: `https://presence.ensa.local/errors/${status}`, title, status, detail, instance });
}

function currentUser(headers: Headers): User | null {
  const token = headers.get('Authorization')?.replace(/^Bearer /, '');
  const entry = token ? accessTokens.get(token) : undefined;
  if (!entry || entry.exp < Date.now()) return null;
  return entry.user;
}

/** Pour les tests et la démo : fait expirer tous les JWT d'accès (déclenche un refresh). */
export function expireAccessTokens(): void {
  for (const entry of accessTokens.values()) entry.exp = 0;
}

async function handle(url: URL, init: RequestInit): Promise<Response> {
  const path = url.pathname.slice(BASE.length);
  const method = (init.method ?? 'GET').toUpperCase();
  const headers = new Headers(init.headers);
  const multipart = init.body instanceof FormData ? init.body : null;
  const body = typeof init.body === 'string' ? JSON.parse(init.body) : undefined;

  if (method === 'POST' && path === '/auth/login') {
    const account = USERS[body?.username];
    if (!body?.username || !body?.password) return problem(400, 'Requête invalide', 'username et password sont obligatoires.', url.pathname);
    if (!account || account.password !== body.password) return problem(401, 'Identifiants invalides', 'Nom d\'utilisateur ou mot de passe incorrect.', url.pathname);
    return json(200, issue(account.user));
  }
  if (method === 'POST' && path === '/auth/refresh') {
    const user = refreshTokens.get(body?.refresh_token);
    if (!user) return problem(401, 'Session expirée', 'Refresh token inconnu ou révoqué.', url.pathname);
    refreshTokens.delete(body.refresh_token); // rotation : l'ancien refresh token est révoqué
    return json(200, issue(user));
  }

  const user = currentUser(headers);
  if (!user) return problem(401, 'Non authentifié', 'JWT absent, expiré ou invalide.', url.pathname);

  if (method === 'POST' && path === '/auth/logout') {
    refreshTokens.delete(body?.refresh_token);
    return json(204);
  }
  if (method === 'GET' && path === '/auth/me') return json(200, user);

  if (method === 'GET' && path === '/students/modules') {
    const visible = user.roles.includes('admin') ? MODULES : MODULES.filter((m) => m.teacher_id === user.id);
    return json(200, visible);
  }
  const upload = /^\/attendance\/sessions\/([^/]+)\/photos$/.exec(path);
  if (method === 'POST' && upload) {
    const owned = MODULES.filter((module) => module.teacher_id === user.id)
      .flatMap(sessionsOf).find((session) => session.id === upload[1]);
    if (!owned) return problem(404, 'Séance introuvable', 'Choisissez une de vos séances.', url.pathname);
    if (owned.status !== 'OPEN' && owned.status !== 'PROCESSING') {
      return problem(409, 'Séance fermée', 'Cette séance ne reçoit plus de photos.', url.pathname);
    }
    const file = multipart?.get('file');
    if (!(file instanceof File) || !['image/jpeg', 'image/png'].includes(file.type)) {
      return problem(415, 'Format incorrect', 'Formats acceptés : JPEG et PNG.', url.pathname);
    }
    if (file.size > 8 * 1024 * 1024) {
      return problem(413, 'Photo trop volumineuse', 'La photo dépasse 8 Mio.', url.pathname);
    }
    return json(202, { id: rand(), session_id: owned.id, status: 'UPLOADED' });
  }
  if (method === 'POST' && path === '/attendance/sessions') {
    const module = MODULES.find((item) => item.id === body?.module_id && item.teacher_id === user.id);
    if (!module) return problem(404, 'Module introuvable', 'Choisissez un de vos modules.', url.pathname);
    if (!body.date || !body.start_time || !body.end_time || body.end_time <= body.start_time) {
      return problem(422, 'Horaires incorrects', 'Vérifiez les horaires de la séance.', url.pathname);
    }
    const session: Session = {
      id: crypto.randomUUID(),
      module_id: module.id,
      module_code: module.code,
      date: body.date,
      start_time: body.start_time,
      end_time: body.end_time,
      room: body.room,
      teacher_id: user.id,
      status: 'OPEN',
      official_list_version: 1,
      photo_count: 0,
      created_at: new Date().toISOString(),
    };
    createdSessions.unshift(session);
    return json(201, session);
  }
  if (method === 'GET' && path === '/attendance/sessions') {
    const moduleId = url.searchParams.get('module_id');
    const module = MODULES.find((m) => m.id === moduleId);
    if (!module) return problem(404, 'Module inconnu', `Aucun module ${moduleId}.`, url.pathname);
    if (!user.roles.includes('admin') && module.teacher_id !== user.id) {
      return problem(403, 'Accès refusé', 'Ce module n\'est pas le vôtre.', url.pathname);
    }
    return json(200, sessionsOf(module));
  }
  return problem(404, 'Introuvable', `${method} ${path} n'existe pas dans l'API simulée.`, url.pathname);
}

/** Remplace fetch pour /api/* ; les autres URL passent au vrai fetch. */
export function installMockApi(): void {
  const realFetch = globalThis.fetch.bind(globalThis);
  globalThis.fetch = async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(typeof input === 'string' ? input : input instanceof URL ? input.href : input.url, location.origin);
    if (!url.pathname.startsWith(BASE + '/')) return realFetch(input, init);
    await new Promise((r) => setTimeout(r, 150)); // latence réseau simulée
    return handle(url, init);
  };
}
