// API simulée (VITE_API_MODE=mock) : remplace fetch pour les URL /api/*, en respectant
// les contrats T04 (chemins, corps, codes HTTP, erreurs RFC 7807).
// Le reste de l'application (client.ts, refresh, pages) fonctionne exactement comme avec
// les vrais services : seul le réseau est simulé.

import type { AttendanceRecord, AttendanceSheet, ClassPhoto, Counts, Module, Session, TokenPair, User } from './types';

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
    photo_count: photos + (uploads.get(`${m.id.slice(0, -2)}${i}${m.id.slice(-1)}`)?.length ?? 0),
    created_at: `${date}T07:00:00Z`,
  }));
  return [...createdSessions.filter((session) => session.module_id === m.id), ...examples].map(withClose);
}

// Photos envoyées pendant la démo (T24). L'état avance avec le temps pour simuler
// le storage-worker (T21) puis la reconnaissance (T28) : UPLOADED → STORED → RECOGNIZED.
const MAX_PHOTO_BYTES = 8 * 1024 * 1024;
const MAX_PHOTOS = 5;
const uploads = new Map<string, (ClassPhoto & { key?: string; created: number })[]>();

function photoView(p: ClassPhoto & { key?: string; created: number }): ClassPhoto {
  const age = Date.now() - p.created;
  const { key: _key, created: _created, ...photo } = p;
  if (age < 2500) return photo;
  const stored = { ...photo, swift_container: 'class-photos', object_name: `${photo.session_id}/${photo.id}.jpg` };
  return age < 5000 ? { ...stored, status: 'STORED' } : { ...stored, status: 'RECOGNIZED', faces_detected: 24 };
}

async function sniff(file: Blob): Promise<string | null> {
  // FileReader plutôt que Blob.arrayBuffer() : disponible aussi dans jsdom (tests)
  const buffer = await new Promise<ArrayBuffer>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as ArrayBuffer);
    reader.onerror = () => reject(reader.error);
    reader.readAsArrayBuffer(file.slice(0, 8));
  });
  const head = new Uint8Array(buffer);
  if (head[0] === 0xff && head[1] === 0xd8 && head[2] === 0xff) return 'image/jpeg';
  if ([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a].every((b, i) => head[i] === b)) return 'image/png';
  return null;
}

// Séances terminées par l'enseignant pendant la démo (POST /close, T32). Comme le vrai service :
// PROCESSING tant qu'une photo est en cours, READY quand toutes sont traitées.
const closed = new Set<string>();

function photosDone(sessionId: string): boolean {
  return (uploads.get(sessionId) ?? []).map(photoView).every((p) => p.status === 'RECOGNIZED' || p.status === 'FAILED');
}

function withClose(session: Session): Session {
  if (!closed.has(session.id)) return session;
  return { ...session, status: photosDone(session.id) ? 'READY' : 'PROCESSING' };
}

function findSession(id: string): Session | undefined {
  return MODULES.flatMap(sessionsOf).find((s) => s.id === id);
}

/** Pour les tests : vide les photos envoyées, les séances terminées et les corrections de listes. */
export function resetMockUploads(): void {
  uploads.clear();
  closed.clear();
  sheets.clear();
}

// Listes P/A (T32, T34) : générées pour les séances READY, gardées en mémoire pour que les
// corrections restent visibles. Noms fictifs. Scores = cosinus SFace (seuil 0,363, T08).
const FAKE_STUDENTS: [string, string][] = [
  ['Sara', 'ALAMI'], ['Yassine', 'BENNANI'], ['Imane', 'CHERKAOUI'], ['Omar', 'DAOUDI'],
  ['Salma', 'EL FASSI'], ['Mehdi', 'FILALI'], ['Nour', 'GHAZI'], ['Anas', 'HAMDI'],
  ['Kenza', 'IDRISSI'], ['Reda', 'JABRI'], ['Hiba', 'KABBAJ'], ['Ilyas', 'LAHLOU'],
];
const ABSENT = new Set([3, 7, 11]);
const sheets = new Map<string, AttendanceSheet>();

function countsOf(records: AttendanceRecord[], flagged: number, unknown: number): Counts {
  const present = records.filter((r) => r.status === 'P').length;
  return { on_official_list: records.length, present, absent: records.length - present, flagged, unknown_faces: unknown };
}

function sheetFor(session: Session): AttendanceSheet {
  const existing = sheets.get(session.id);
  if (existing) return existing;
  const records: AttendanceRecord[] = FAKE_STUDENTS.map(([first, last], i) => ({
    student_id: `${session.id.slice(0, 24)}${String(i + 1).padStart(12, '0')}`,
    cne: `D1${String(34000000 + i * 1371).padStart(8, '0')}`,
    first_name: first,
    last_name: last,
    status: ABSENT.has(i) ? 'A' : 'P',
    source: 'FACE',
    // L'étudiant 10 est reconnu de justesse (score faible : à vérifier par l'enseignant)
    confidence: ABSENT.has(i) ? null : i === 10 ? 0.39 : Number((0.74 - i * 0.02).toFixed(3)),
    corrected_by: null,
    correction_reason: null,
    updated_at: `${session.date}T10:45:00Z`,
  }));
  const flagged = [
    { student_id: `${session.id.slice(0, 24)}000000000099`, cne: 'D134999999', first_name: 'Adam', last_name: 'MANSOURI', confidence: 0.58 },
    // Reconnu mais pas inscrit au module : T32 n'envoie que l'UUID et le score
    { student_id: `${session.id.slice(0, 24)}000000000098`, confidence: 0.47 },
  ];
  const sheet = { session_id: session.id, counts: countsOf(records, flagged.length, 2), records, flagged };
  sheets.set(session.id, sheet);
  return sheet;
}

function file(status: number, content: string, type: string, filename: string): Response {
  return new Response(content, {
    status,
    headers: { 'Content-Type': type, 'Content-Disposition': `attachment; filename="${filename}"` },
  });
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
  const closePath = path.match(/^\/attendance\/sessions\/([^/]+)\/close$/);
  if (method === 'POST' && closePath) {
    const session = findSession(decodeURIComponent(closePath[1]));
    if (!session) return problem(404, 'Séance introuvable', 'Aucune séance avec cet identifiant.', url.pathname);
    if (!(user.roles.includes('teacher') && session.teacher_id === user.id)) {
      return problem(403, 'Accès refusé', "Seul l'enseignant de la séance peut la terminer.", url.pathname);
    }
    if (session.status === 'OPEN') {
      if ((uploads.get(session.id) ?? []).length === 0) {
        return problem(409, 'Aucune photo', 'Envoyez au moins une photo avant de terminer la séance.', url.pathname);
      }
      closed.add(session.id);
    }
    // Second appel (double clic) : rien ne change, on renvoie le statut actuel
    return json(200, { session_id: session.id, status: withClose(session).status });
  }
  const sessionPath = path.match(/^\/attendance\/sessions\/([^/]+)(\/attendance(?:\/([^/]+))?|\/export)?$/);
  if (sessionPath && !path.endsWith('/photos')) {
    const session = findSession(decodeURIComponent(sessionPath[1]));
    if (!session) return problem(404, 'Séance introuvable', 'Aucune séance avec cet identifiant.', url.pathname);
    const owner = user.roles.includes('teacher') && session.teacher_id === user.id;
    if (!owner && !user.roles.includes('admin')) return problem(403, 'Accès refusé', "Cette séance n'est pas la vôtre.", url.pathname);
    const part = sessionPath[2];
    if (method === 'GET' && !part) {
      return json(200, session.status === 'READY' ? { ...session, counts: sheetFor(session).counts } : session);
    }
    if (part && session.status !== 'READY') {
      return problem(409, 'Liste pas encore prête', "La reconnaissance de cette séance n'est pas terminée.", url.pathname);
    }
    if (method === 'GET' && part === '/attendance') {
      const sheet = sheetFor(session);
      const status = url.searchParams.get('status');
      return json(200, status ? { ...sheet, records: sheet.records.filter((r) => r.status === status) } : sheet);
    }
    const studentId = sessionPath[3] && decodeURIComponent(sessionPath[3]);
    if (method === 'PATCH' && studentId) {
      // Correction manuelle : réservée à l'enseignant de la séance (l'admin consulte seulement)
      if (!owner) return problem(403, 'Accès refusé', "Seul l'enseignant de la séance corrige la liste.", url.pathname);
      const reason = typeof body?.reason === 'string' ? body.reason.trim() : '';
      if (!['P', 'A'].includes(body?.status) || reason.length < 3 || reason.length > 200) {
        return problem(400, 'Requête invalide', 'Statut P ou A et raison de 3 à 200 caractères obligatoires.', url.pathname);
      }
      const sheet = sheetFor(session);
      const index = sheet.records.findIndex((r) => r.student_id === studentId);
      if (index < 0) return problem(404, 'Étudiant introuvable', "Cet étudiant n'est pas sur la liste officielle.", url.pathname);
      const record: AttendanceRecord = {
        ...sheet.records[index], status: body.status, source: 'MANUAL', corrected_by: user.id,
        correction_reason: reason, updated_at: new Date().toISOString(),
      };
      sheet.records[index] = record;
      sheet.counts = countsOf(sheet.records, sheet.flagged.length, sheet.counts.unknown_faces ?? 0);
      return json(200, record);
    }
    if (method === 'GET' && part === '/export') {
      const format = url.searchParams.get('format') ?? 'csv';
      const name = `${session.module_code ?? 'seance'}_${session.date}`;
      if (format === 'csv') {
        const lines = sheetFor(session).records.map((r) => `${r.cne};${r.last_name};${r.first_name};${r.status}`);
        return file(200, ['cne;nom;prenom;statut', ...lines].join('\r\n') + '\r\n', 'text/csv; charset=utf-8', `${name}.csv`);
      }
      if (format === 'xlsx' || format === 'pdf') {
        // Un vrai fichier Excel ou PDF demande le vrai service (T32) : l'API simulée ne le fabrique pas
        return problem(501, 'Non disponible en démo', `L'export ${format === 'xlsx' ? 'Excel' : 'PDF'} est produit par le vrai service de présences (T32).`, url.pathname);
      }
      return problem(400, 'Format inconnu', 'Formats acceptés : csv, xlsx, pdf.', url.pathname);
    }
  }
  const photosPath = path.match(/^\/attendance\/sessions\/([^/]+)\/photos$/);
  if (photosPath) {
    const session = findSession(decodeURIComponent(photosPath[1]));
    if (!session) return problem(404, 'Séance introuvable', 'Aucune séance avec cet identifiant.', url.pathname);
    const owner = user.roles.includes('teacher') && session.teacher_id === user.id;
    const list = uploads.get(session.id) ?? [];
    if (method === 'GET') {
      if (!owner && !user.roles.includes('admin')) return problem(403, 'Accès refusé', "Cette séance n'est pas la vôtre.", url.pathname);
      return json(200, list.map(photoView));
    }
    if (method === 'POST') {
      if (!owner) return problem(403, 'Accès refusé', "Cette séance n'est pas la vôtre.", url.pathname);
      if (session.status !== 'OPEN') return problem(409, 'Séance terminée', `Plus aucune photo n'est acceptée (statut ${session.status}).`, url.pathname);
      const file = init.body instanceof FormData ? init.body.get('file') : null;
      if (!(file instanceof Blob) || file.size === 0) return problem(400, 'Requête invalide', 'Le fichier est vide ou absent.', url.pathname);
      if (file.size > MAX_PHOTO_BYTES) return problem(413, 'Fichier trop volumineux', 'La photo dépasse 8 Mo.', url.pathname);
      const contentType = await sniff(file);
      if (!contentType) return problem(415, 'Type de fichier non supporté', 'Seuls JPEG et PNG sont acceptés.', url.pathname);
      const key = headers.get('Idempotency-Key') ?? undefined;
      const again = key ? list.find((p) => p.key === key) : undefined;
      if (again) return json(202, photoView(again));
      if (list.filter((p) => p.status !== 'FAILED').length >= MAX_PHOTOS) {
        return problem(409, 'Limite de photos atteinte', `${MAX_PHOTOS} photos maximum par séance.`, url.pathname);
      }
      const photo = {
        id: crypto.randomUUID(), session_id: session.id, status: 'UPLOADED' as const, swift_container: null,
        object_name: null, size_bytes: file.size, checksum: null, delete_at: null, faces_detected: null,
        uploaded_by: user.id, uploaded_at: new Date().toISOString(), key, created: Date.now(),
      };
      uploads.set(session.id, [...list, photo]);
      return json(202, photoView(photo));
    }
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
