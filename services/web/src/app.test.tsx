import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeAll, describe, expect, it } from 'vitest';
import App from './App';
import { api } from './api/client';
import { expireAccessTokens, installMockApi } from './api/mock';
import { tokens } from './api/tokens';
import { AuthProvider } from './auth/AuthContext';

beforeAll(() => installMockApi());
afterEach(() => {
  cleanup();
  tokens.clear();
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
