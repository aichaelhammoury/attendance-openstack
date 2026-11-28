// Stockage des jetons.
//
// - Le JWT d'accès (15 min) reste UNIQUEMENT en mémoire : jamais dans localStorage,
//   donc un script injecté ne peut pas le lire après coup ni le retrouver au rechargement.
// - Le refresh token (8 h) est gardé dans sessionStorage pour survivre à un rechargement
//   de la page ; il disparaît à la fermeture de l'onglet et est révoqué au logout.
//   Quand la passerelle (T26) sera en place, il pourra passer en cookie HttpOnly.

const REFRESH_KEY = 'attendance.refresh_token';

let accessToken: string | null = null;

export const tokens = {
  getAccess: (): string | null => accessToken,

  getRefresh(): string | null {
    try {
      return sessionStorage.getItem(REFRESH_KEY);
    } catch {
      return null;
    }
  },

  set(access: string, refresh: string): void {
    accessToken = access;
    try {
      sessionStorage.setItem(REFRESH_KEY, refresh);
    } catch {
      /* stockage indisponible (navigation privée) : la session ne survivra pas au rechargement */
    }
  },

  clear(): void {
    accessToken = null;
    try {
      sessionStorage.removeItem(REFRESH_KEY);
    } catch {
      /* rien à faire */
    }
  },
};
