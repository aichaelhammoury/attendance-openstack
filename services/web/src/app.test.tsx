import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import App from './App';
import { api } from './api/client';
import { uploadPhoto } from './api/endpoints';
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
  it("propose l'envoi seulement pour les séances ouvertes ou en traitement", async () => {
    await loginAs('prof.demo');
    await screen.findByText('Liste prête');
    // 3 séances : READY (pas de lien), PROCESSING et OPEN (un lien chacune)
    expect(await screen.findAllByRole('link', { name: 'Envoyer une photo' })).toHaveLength(2);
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
