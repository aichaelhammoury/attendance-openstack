import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import App from './App';
import { api } from './api/client';
import { closeSession, correctAttendance, getAttendance, uploadPhoto } from './api/endpoints';
import { expireAccessTokens, installMockApi, resetMockUploads } from './api/mock';
import { tokens } from './api/tokens';
import { AuthProvider } from './auth/AuthContext';

beforeAll(() => {
  installMockApi();
  // jsdom ne fournit pas les URL d'aperçu des fichiers
  URL.createObjectURL = vi.fn(() => 'blob:apercu');
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  cleanup();
  tokens.clear();
  resetMockUploads();
});

function renderApp(path = '/') {
  return render(
    <MemoryRouter initialEntries={[path]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

async function loginAs(username: string, password = 'demo') {
  renderApp();
  fireEvent.change(await screen.findByLabelText("Nom d'utilisateur"), { target: { value: username } });
  fireEvent.change(screen.getByLabelText('Mot de passe'), { target: { value: password } });
  fireEvent.click(screen.getByRole('button', { name: 'Se connecter' }));
}

describe('connexion', () => {
  it('redirige vers /login sans session', async () => {
    renderApp('/');
    expect(await screen.findByRole('button', { name: 'Se connecter' })).toBeTruthy();
  });

  it('affiche une erreur avec un mauvais mot de passe', async () => {
    await loginAs('prof.demo', 'faux');
    expect((await screen.findByRole('alert')).textContent).toContain('incorrect');
    expect(tokens.getAccess()).toBeNull();
  });

  it("ouvre la page des séances avec les modules de l'enseignant", async () => {
    await loginAs('prof.demo');
    expect(await screen.findByText('Séances')).toBeTruthy();
    const options = screen.getAllByRole('option').map((o) => o.textContent);
    expect(options).toEqual(['CLOUD-S5 · Architecture des services cloud', 'SECU-S5 · Sécurité des systèmes']);
    expect(await screen.findByText('Liste prête')).toBeTruthy();
  });

  it("l'admin voit tous les modules", async () => {
    await loginAs('admin.demo');
    await screen.findByText('Séances');
    expect(screen.getAllByRole('option')).toHaveLength(3);
  });
});

describe('jetons', () => {
  it("ne met jamais le JWT d'accès dans le stockage du navigateur", async () => {
    await loginAs('prof.demo');
    await screen.findByText('Séances');
    const access = tokens.getAccess()!;
    expect(access).toBeTruthy();
    expect(JSON.stringify({ ...localStorage })).not.toContain(access);
    expect(JSON.stringify({ ...sessionStorage })).not.toContain(access);
  });

  it('renouvelle le JWT expiré sans déconnecter (refresh + rotation)', async () => {
    await loginAs('prof.demo');
    await screen.findByText('Séances');
    const oldAccess = tokens.getAccess();
    const oldRefresh = tokens.getRefresh();
    expireAccessTokens();
    const modules = await api<unknown[]>('/students/modules');
    expect(modules).toHaveLength(2);
    expect(tokens.getAccess()).not.toBe(oldAccess);
    expect(tokens.getRefresh()).not.toBe(oldRefresh);
  });

  it('la déconnexion révoque le refresh token et revient à la connexion', async () => {
    await loginAs('prof.demo');
    await screen.findByText('Séances');
    const refresh = tokens.getRefresh();
    fireEvent.click(screen.getByRole('button', { name: 'Déconnexion' }));
    expect(await screen.findByRole('button', { name: 'Se connecter' })).toBeTruthy();
    expect(tokens.getAccess()).toBeNull();
    expect(tokens.getRefresh()).toBeNull();
    const res = await fetch('/api/auth/refresh', { method: 'POST', body: JSON.stringify({ refresh_token: refresh }) });
    expect(res.status).toBe(401);
  });

  it('restaure la session au rechargement grâce au refresh token', async () => {
    await loginAs('prof.demo');
    await screen.findByText('Séances');
    cleanup();
    // Rechargement : la mémoire est vidée, seul le refresh token reste dans sessionStorage
    tokens.set('', tokens.getRefresh()!);
    renderApp('/');
    await waitFor(() => expect(screen.getByText('Séances')).toBeTruthy());
  });
});

// Séance OPEN du module CLOUD-S5 de prof.demo (données de l'API simulée)
const OPEN_SESSION = '6f1c2b9a-0d4e-4a51-9c3b-1e2f3a4b5c21';
const READY_SESSION = '6f1c2b9a-0d4e-4a51-9c3b-1e2f3a4b5c01';

const jpegFile = (name = 'classe.jpg', size = 2000) =>
  new File([new Uint8Array([0xff, 0xd8, 0xff, 0xe0]), new Uint8Array(size - 4)], name, { type: 'image/jpeg' });

async function openUploadPage() {
  await loginAs('prof.demo');
  const links = await screen.findAllByRole('link', { name: 'Envoyer une photo' });
  fireEvent.click(links[links.length - 1]); // séance OPEN (la dernière de la liste)
  await screen.findByText('Photo de la séance');
  await screen.findByText('Aucune photo pour cette séance.');
}

function choose(file: File) {
  fireEvent.change(screen.getByTestId('file-input'), { target: { files: [file] } });
}

describe('upload de photo (T24)', () => {
  it("propose l'envoi seulement pour les séances ouvertes, et le suivi pour celles en traitement", async () => {
    await loginAs('prof.demo');
    await screen.findByText('Liste prête');
    // 3 séances : READY (« Voir la liste »), PROCESSING (terminée, « Suivre le traitement ») et OPEN
    expect(await screen.findAllByRole('link', { name: 'Envoyer une photo' })).toHaveLength(1);
    expect(screen.getAllByRole('link', { name: 'Suivre le traitement' })).toHaveLength(1);
  });

  it("l'admin ne voit pas le bouton d'envoi", async () => {
    await loginAs('admin.demo');
    await screen.findByText('Liste prête');
    expect(screen.queryByRole('link', { name: 'Envoyer une photo' })).toBeNull();
  });

  it("envoie une photo et affiche « envoyée, traitement en cours… »", async () => {
    await openUploadPage();
    expect(screen.getByText('Prendre une photo')).toBeTruthy();
    const camera = document.querySelector('input[capture="environment"]');
    expect(camera).toBeTruthy(); // ouvre l'appareil photo du téléphone
    choose(jpegFile());
    expect(await screen.findByAltText('Aperçu de la photo choisie')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Envoyer la photo' }));
    expect((await screen.findByRole('status')).textContent).toContain('Photo envoyée, traitement en cours');
    expect(await screen.findByText('Envoyée, traitement en cours…')).toBeTruthy();
    expect(screen.getByText('Photo 1')).toBeTruthy();
  });

  it('refuse un format autre que JPEG ou PNG avant tout envoi', async () => {
    await openUploadPage();
    choose(new File(['GIF89a'], 'anim.gif', { type: 'image/gif' }));
    expect((await screen.findByRole('alert')).textContent).toContain('JPEG ou PNG');
    expect(screen.queryByRole('button', { name: 'Envoyer la photo' })).toBeNull();
  });

  it('affiche le refus du serveur pour un faux JPEG (415)', async () => {
    await openUploadPage();
    choose(new File(['%PDF-1.7 pas une image'], 'faux.jpg', { type: 'image/jpeg' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Envoyer la photo' }));
    expect((await screen.findByRole('alert')).textContent).toContain('Seuls JPEG et PNG');
  });

  it("la même Idempotency-Key n'envoie la photo qu'une fois", async () => {
    await loginAs('prof.demo');
    await screen.findByText('Séances');
    const key = crypto.randomUUID();
    const first = await uploadPhoto(OPEN_SESSION, jpegFile(), 'a.jpg', key);
    const second = await uploadPhoto(OPEN_SESSION, jpegFile(), 'a.jpg', key);
    expect(second.id).toBe(first.id);
  });

  it('limite à 5 photos par séance (409)', async () => {
    await loginAs('prof.demo');
    await screen.findByText('Séances');
    for (let i = 0; i < 5; i++) await uploadPhoto(OPEN_SESSION, jpegFile(), 'a.jpg', crypto.randomUUID());
    await expect(uploadPhoto(OPEN_SESSION, jpegFile(), 'a.jpg', crypto.randomUUID())).rejects.toMatchObject({ status: 409 });
  });

  it('refuse une photo pour une séance déjà traitée (409)', async () => {
    await loginAs('prof.demo');
    await screen.findByText('Séances');
    await expect(uploadPhoto(READY_SESSION, jpegFile(), 'a.jpg', crypto.randomUUID())).rejects.toMatchObject({ status: 409 });
  });
});

describe('terminer la séance (POST /close, T32)', () => {
  it("le bouton attend au moins une photo, puis la séance passe en traitement puis « liste prête »", async () => {
    await openUploadPage();
    expect(screen.getByText('Ouverte')).toBeTruthy();
    const close = screen.getByRole('button', { name: 'Terminer la séance' }) as HTMLButtonElement;
    expect(close.disabled).toBe(true); // aucune photo encore
    choose(jpegFile());
    fireEvent.click(await screen.findByRole('button', { name: 'Envoyer la photo' }));
    await screen.findByText('Photo 1');
    await waitFor(() => expect(close.disabled).toBe(false));

    fireEvent.click(close);
    expect(await screen.findByText(/reconnaissance en cours, la liste sera prête/)).toBeTruthy();
    expect(screen.getByText('En traitement')).toBeTruthy();
    expect(screen.queryByText('Prendre une photo')).toBeNull(); // plus aucun envoi possible

    // La reconnaissance (simulée) finit : la page, qui redemande l'état toutes les 3 s, affiche READY
    const now = Date.now();
    const clock = vi.spyOn(Date, 'now').mockImplementation(() => now + 10_000);
    try {
      expect(await screen.findByText('Liste prête', {}, { timeout: 5000 })).toBeTruthy();
      expect(screen.getByRole('link', { name: 'Voir la liste' }).getAttribute('href')).toBe(`/sessions/${OPEN_SESSION}`);
    } finally {
      clock.mockRestore();
    }
  }, 10_000);

  it('refuse de terminer une séance sans photo (409)', async () => {
    await loginAs('prof.demo');
    await screen.findByText('Séances');
    await expect(closeSession(OPEN_SESSION)).rejects.toMatchObject({ status: 409 });
  });

  it("un double clic ne change rien, et plus aucune photo n'est acceptée ensuite (409)", async () => {
    await loginAs('prof.demo');
    await screen.findByText('Séances');
    await uploadPhoto(OPEN_SESSION, jpegFile(), 'a.jpg', crypto.randomUUID());
    const first = await closeSession(OPEN_SESSION);
    const second = await closeSession(OPEN_SESSION);
    expect(first.status).toBe('PROCESSING');
    expect(second.status).toBe('PROCESSING');
    await expect(uploadPhoto(OPEN_SESSION, jpegFile(), 'b.jpg', crypto.randomUUID())).rejects.toMatchObject({ status: 409 });
  });

  it("seul l'enseignant de la séance peut la terminer (403 pour l'admin)", async () => {
    await loginAs('admin.demo');
    await screen.findByText('Séances');
    await expect(closeSession(OPEN_SESSION)).rejects.toMatchObject({ status: 403 });
  });
});

// --- T34 : liste de présence, correction, exports ----------------------------------------
async function openResults(username = 'prof.demo') {
  await loginAs(username);
  fireEvent.click(await screen.findByRole('link', { name: 'Voir la liste' }));
  await screen.findByText('Liste de présence');
  await screen.findAllByRole('listitem');
}

const countOf = (label: string) => screen.getByText(label, { selector: 'dt' }).nextElementSibling?.textContent;
const row = (name: string) => screen.getByRole('listitem', { name });

describe('liste de présence (T34)', () => {
  it('propose « Voir la liste » seulement pour les séances prêtes', async () => {
    await loginAs('prof.demo');
    await screen.findByText('Liste prête');
    expect(await screen.findAllByRole('link', { name: 'Voir la liste' })).toHaveLength(1);
  });

  it('affiche P/A, le score de reconnaissance et les compteurs', async () => {
    await openResults();
    expect(countOf('Présents')).toBe('9');
    expect(countOf('Absents')).toBe('3');
    expect(countOf('Visages inconnus')).toBe('2');
    expect(within(row('ALAMI Sara')).getByText('Présent')).toBeTruthy();
    expect(within(row('ALAMI Sara')).getByText(/score 0,74/)).toBeTruthy();
    expect(within(row('DAOUDI Omar')).getByText('Absent')).toBeTruthy();
    expect(within(row('DAOUDI Omar')).getByText('Non reconnu sur les photos')).toBeTruthy();
    // score 0,39 : au-dessus du seuil de présence (0,363) mais faible → à vérifier
    expect(within(row('KABBAJ Hiba')).getByText(/à vérifier/)).toBeTruthy();
    expect(screen.getByText('Reconnus mais absents de la liste officielle')).toBeTruthy();
    expect(screen.getByText('MANSOURI Adam')).toBeTruthy();
    expect(screen.getByText('Étudiant non inscrit à ce module')).toBeTruthy(); // flagged sans nom (T32)
  });

  it('trie par nom et filtre les absents ou les cas à vérifier', async () => {
    await openResults();
    const names = () => screen.getAllByRole('listitem').map((li) => li.getAttribute('aria-label')).filter(Boolean);
    expect(names().slice(0, 3)).toEqual(['ALAMI Sara', 'BENNANI Yassine', 'CHERKAOUI Imane']);
    fireEvent.click(screen.getByRole('button', { name: 'Absents (3)' }));
    expect(names()).toEqual(['DAOUDI Omar', 'HAMDI Anas', 'LAHLOU Ilyas']);
    fireEvent.click(screen.getByRole('button', { name: 'À vérifier (1)' }));
    expect(names()).toEqual(['KABBAJ Hiba']);
  });

  it("l'enseignant corrige un absent en présent, avec la raison", async () => {
    await openResults();
    fireEvent.click(within(row('DAOUDI Omar')).getByRole('button', { name: 'Corriger' }));
    fireEvent.click(within(row('DAOUDI Omar')).getByRole('button', { name: 'Marquer présent' }));
    expect(within(row('DAOUDI Omar')).getByRole('alert').textContent).toContain('raison');
    fireEvent.change(within(row('DAOUDI Omar')).getByLabelText('Raison de la correction'),
      { target: { value: 'Visage caché sur la photo' } });
    fireEvent.click(within(row('DAOUDI Omar')).getByRole('button', { name: 'Marquer présent' }));
    expect((await screen.findByRole('status')).textContent).toContain('Omar DAOUDI : présent');
    expect(within(row('DAOUDI Omar')).getByText('Présent')).toBeTruthy();
    expect(within(row('DAOUDI Omar')).getByText('Corrigé : Visage caché sur la photo')).toBeTruthy();
    expect(countOf('Présents')).toBe('10');
    expect(countOf('Absents')).toBe('2');
    // Côté serveur : source MANUAL et corrected_by = l'enseignant (audit)
    const sheet = await getAttendance(READY_SESSION);
    const omar = sheet.records.find((r) => r.last_name === 'DAOUDI');
    expect(omar).toMatchObject({ status: 'P', source: 'MANUAL', corrected_by: 'kid-teacher-0001' });
  });

  it("l'admin consulte la liste sans pouvoir la corriger", async () => {
    await openResults('admin.demo');
    expect(screen.queryByRole('button', { name: 'Corriger' })).toBeNull();
    expect(screen.getByText(/Consultation seule/)).toBeTruthy();
    await expect(correctAttendance(READY_SESSION, (await getAttendance(READY_SESSION)).records[0].student_id,
      { status: 'A', reason: 'test admin' })).rejects.toMatchObject({ status: 403 });
  });

  it('refuse une correction sans raison valable (400)', async () => {
    await openResults();
    const id = (await getAttendance(READY_SESSION)).records[0].student_id;
    await expect(correctAttendance(READY_SESSION, id, { status: 'A', reason: 'x' })).rejects.toMatchObject({ status: 400 });
  });

  it("indique que la liste n'est pas prête tant que la reconnaissance tourne (409)", async () => {
    await loginAs('prof.demo');
    await screen.findByText('Séances');
    cleanup();
    renderApp(`/sessions/${OPEN_SESSION}`);
    expect((await screen.findByRole('status')).textContent).toContain("n'est pas terminée");
    expect(screen.getByRole('link', { name: 'Envoyer une photo' })).toBeTruthy();
  });

  it('exporte la liste en CSV (cne;nom;prenom;statut) sous le nom donné par le serveur', async () => {
    const downloads: string[] = [];
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
      downloads.push(this.download);
    });
    await openResults();
    fireEvent.click(screen.getByRole('button', { name: 'Exporter en CSV' }));
    await waitFor(() => expect(downloads).toEqual(['CLOUD-S5_2026-12-01.csv']));
    const calls = vi.mocked(URL.createObjectURL).mock.calls;
    const blob = calls[calls.length - 1][0] as Blob;
    // Selon la version de Node, le Blob vient de Node (blob.text()) ou de jsdom (FileReader seulement)
    const text = typeof blob.text === 'function'
      ? await blob.text()
      : await new Promise<string>((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result as string);
        reader.readAsText(blob);
      });
    expect(blob.type).toContain('text/csv');
    expect(text.split('\r\n')[0]).toBe('cne;nom;prenom;statut');
    expect(text).toContain(';DAOUDI;Omar;A');
    click.mockRestore();
  });

  it("affiche l'erreur si l'export Excel n'est pas disponible", async () => {
    await openResults();
    fireEvent.click(screen.getByRole('button', { name: 'Exporter en Excel' }));
    expect((await screen.findByRole('alert')).textContent).toContain('vrai service');
  });
});
