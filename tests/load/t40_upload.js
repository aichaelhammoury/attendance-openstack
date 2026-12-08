// T40 (Sprint 08, E) — Test de charge k6 : de nombreux enseignants envoient leurs photos en même temps.
//
// Chaque utilisateur virtuel (VU) joue un enseignant, par les mêmes API publiques que la page web (T35) :
//   1. POST /api/auth/login                          UNE SEULE FOIS pour tout le test (setup), voir plus bas
//   2. POST /api/attendance/sessions                 séance neuve
//   3. POST /api/attendance/sessions/{id}/photos     PHOTOS_PAR_SEANCE photos (≤ 5, limite de T24)
//   4. POST /api/attendance/sessions/{id}/close      l'enseignant a fini
// La suite (Swift → reconnaissance → liste P/A) est asynchrone : elle se mesure avec t40_metrics.py
// (nombre de pods, lag Kafka), pas ici.
//
// Scénarios (variable SCENARIO) :
//   montee  (défaut) : 1 → VUS_MAX enseignants en paliers, plateau, puis descente (graphe pods/lag/temps)
//   rafale           : RAFALE photos d'un coup (200 par défaut, T39 §3), réparties en séances de 5 photos
//   fumee            : 1 enseignant, 1 séance — vérifier le script avant un vrai test
//
// Connexion unique : auth-service accepte 5 tentatives de connexion par minute et par IP (T04,
// LOGIN_RATE_LIMIT), réussies ou non. Si chaque VU se connectait, 35 des 40 VU de la rafale recevraient
// un 429. On se connecte donc une fois dans setup() et tous les VU partagent le jeton (valable 15 min,
// ACCESS_TOKEN_TTL de T17). Le scénario le plus long dure 13 min ; au-delà de 14 min le test s'arrête.
//
// Exemple (port-forward de l'Ingress sur 127.0.0.1:8443, voir docs/t40-tests-de-charge.md) :
//   k6 run -e BASE_URL=https://attendance.local -e CONNECT_TO=127.0.0.1:8443 \
//          -e USERNAME=teacher-demo -e MODULE_ID=<module de test> -e PHOTO=LN04_IMG_9719.png \
//          --out csv=resultats/k6.csv --summary-export=resultats/k6-resume.json tests/load/t40_upload.js
// Le mot de passe se passe par la variable d'environnement T40_PASSWORD (jamais en argument ni dans Git).

import http from 'k6/http';
import { check, fail, sleep } from 'k6';
import exec from 'k6/execution';
import { Counter, Trend } from 'k6/metrics';

const BASE_URL = (__ENV.BASE_URL || 'https://attendance.local').replace(/\/$/, '');
const USERNAME = __ENV.USERNAME;
const PASSWORD = __ENV.T40_PASSWORD;
const MODULE_ID = __ENV.MODULE_ID;
const SCENARIO = __ENV.SCENARIO || 'montee';
const PHOTOS_PAR_SEANCE = Math.min(5, Math.max(1, parseInt(__ENV.PHOTOS_PAR_SEANCE || '3', 10)));
const VUS_MAX = parseInt(__ENV.VUS_MAX || '20', 10);
const RAFALE = parseInt(__ENV.RAFALE || '200', 10);
const PAUSE = parseFloat(__ENV.PAUSE || '1'); // secondes entre deux photos (temps de prise de vue)

// Photo lue une seule fois au démarrage (k6 « init context ») ; plusieurs fichiers séparés par des virgules.
const PHOTOS = (__ENV.PHOTO || '').split(',').filter((p) => p).map((p) => ({
  name: p.split(/[\\/]/).pop(),
  data: open(p, 'b'),
}));

// Métriques propres à T40 (en plus de http_req_duration de k6)
const uploadDuree = new Trend('t40_upload_ms', true);
const photosEnvoyees = new Counter('t40_photos_envoyees');
const photosRefusees = new Counter('t40_photos_refusees');
const seancesTerminees = new Counter('t40_seances_terminees');

// CONNECT_TO=127.0.0.1:8443 : garder le nom du certificat (attendance.local) mais se connecter au
// port-forward, comme --connect-to de T35 (option « hosts » de k6, équivalent de curl --resolve).
const hosts = {};
if (__ENV.CONNECT_TO) {
  hosts[BASE_URL.replace(/^https?:\/\//, '').split('/')[0]] = __ENV.CONNECT_TO;
}

function scenarios() {
  if (SCENARIO === 'fumee') {
    return { fumee: { executor: 'shared-iterations', vus: 1, iterations: 1 } };
  }
  if (SCENARIO === 'rafale') {
    // 200 photos = 40 séances de 5 photos, envoyées le plus vite possible par 40 enseignants
    const seances = Math.ceil(RAFALE / 5);
    return {
      rafale: {
        executor: 'shared-iterations',
        vus: seances,
        iterations: seances,
        maxDuration: '10m',
        env: { PHOTOS_PAR_SEANCE_RAFALE: '5', PAUSE_RAFALE: '0' },
      },
    };
  }
  // montee : paliers pour voir le HPA (T38) monter puis redescendre
  return {
    montee: {
      executor: 'ramping-vus',
      startVUs: 1,
      stages: [
        { duration: '2m', target: Math.ceil(VUS_MAX / 4) },
        { duration: '3m', target: VUS_MAX },
        { duration: '5m', target: VUS_MAX }, // plateau : le lag doit se stabiliser
        { duration: '2m', target: 0 }, // descente : les pods doivent diminuer ensuite
      ],
      gracefulRampDown: '1m',
    },
  };
}

export const options = {
  scenarios: scenarios(),
  hosts,
  // La CA de l'Ingress (T26) est auto-signée et k6 ne sait pas charger une CA : INSECURE=1 sur le banc de test
  insecureSkipTLSVerify: __ENV.INSECURE === '1',
  thresholds: {
    // Critères de réussite, repris dans docs/t40-tests-de-charge.md
    'http_req_failed{etape:upload}': ['rate<0.01'],
    't40_upload_ms': ['p(95)<3000'],
    checks: ['rate>0.99'],
  },
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'max'],
};

export function setup() {
  if (!USERNAME || !PASSWORD || !MODULE_ID) {
    fail('USERNAME, T40_PASSWORD et MODULE_ID sont obligatoires');
  }
  if (PHOTOS.length === 0) {
    fail('PHOTO est obligatoire (une ou plusieurs photos de groupe, séparées par des virgules)');
  }
  // Une seule connexion pour tout le test (limite de 5 connexions par minute et par IP)
  const res = http.post(
    `${BASE_URL}/api/auth/login`,
    JSON.stringify({ username: USERNAME, password: PASSWORD }),
    { headers: { 'Content-Type': 'application/json' }, tags: { etape: 'login' } },
  );
  if (res.status !== 200) {
    fail(`connexion refusée : HTTP ${res.status} ${res.body ? res.body.slice(0, 200) : ''}`);
  }
  return { jeton: res.json('access_token'), depuis: Date.now() };
}

const JETON_MAX_MS = 14 * 60 * 1000; // jeton valable 15 min : marge d'une minute

function auth(data, extra) {
  if (Date.now() - data.depuis > JETON_MAX_MS) {
    exec.test.abort('jeton bientôt expiré (15 min) : raccourcir le scénario');
  }
  return Object.assign({ Authorization: `Bearer ${data.jeton}` }, extra || {});
}

function stopSi401(res) {
  if (res.status === 401) {
    exec.test.abort('HTTP 401 : jeton refusé ou expiré, inutile de continuer');
  }
}

function uuid4() {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

export default function (data) {
  const nbPhotos = parseInt(__ENV.PHOTOS_PAR_SEANCE_RAFALE || PHOTOS_PAR_SEANCE, 10);
  const pause = parseFloat(__ENV.PAUSE_RAFALE || PAUSE);

  // 2. Séance neuve (pas de contrainte d'unicité module/date/heure : une séance par itération)
  const today = new Date().toISOString().slice(0, 10);
  const s = http.post(
    `${BASE_URL}/api/attendance/sessions`,
    JSON.stringify({
      module_id: MODULE_ID,
      date: today,
      start_time: '08:30',
      end_time: '10:30',
      room: 'T40',
    }),
    { headers: auth(data, { 'Content-Type': 'application/json' }), tags: { etape: 'seance' } },
  );
  stopSi401(s);
  if (!check(s, { 'séance 201': (r) => r.status === 201 })) {
    return;
  }
  const sessionId = s.json('id');

  // 3. Photos
  for (let i = 0; i < nbPhotos; i++) {
    const photo = PHOTOS[(__VU + __ITER + i) % PHOTOS.length];
    const res = http.post(
      `${BASE_URL}/api/attendance/sessions/${sessionId}/photos`,
      { file: http.file(photo.data, photo.name, 'image/' + (photo.name.endsWith('.png') ? 'png' : 'jpeg')) },
      { headers: auth(data, { 'Idempotency-Key': uuid4() }), tags: { etape: 'upload' }, timeout: '60s' },
    );
    stopSi401(res);
    uploadDuree.add(res.timings.duration);
    if (check(res, { 'upload 202': (r) => r.status === 202 })) {
      photosEnvoyees.add(1);
    } else {
      photosRefusees.add(1);
    }
    if (pause > 0) sleep(pause);
  }

  // 4. Fin de la séance
  const c = http.post(`${BASE_URL}/api/attendance/sessions/${sessionId}/close`, null, {
    headers: auth(data),
    tags: { etape: 'close' },
  });
  if (check(c, { 'close 200': (r) => r.status === 200 })) {
    seancesTerminees.add(1);
  }
  if (pause > 0) sleep(pause);
}
