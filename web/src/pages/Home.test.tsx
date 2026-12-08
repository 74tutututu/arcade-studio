import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Home from './Home';
import { AuthProvider } from '../hooks/AuthContext';
import { jsonError, jsonResponse } from '../test-utils';

/** S2: logging out must drop the session and put the page back in guest mode. */
function routeFetch(state: { loggedIn: boolean }) {
  const logoutMethods: Array<string | undefined> = [];
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes('/api/games')) return Promise.resolve(jsonResponse([]));
    if (url.includes('/api/auth/me')) {
      return Promise.resolve(
        state.loggedIn
          ? jsonResponse({ id: 'user-1', email: 'demo@arcade.studio' })
          : jsonError(401, 'Not authenticated'),
      );
    }
    if (url.includes('/api/auth/logout')) {
      logoutMethods.push(init?.method);
      state.loggedIn = false;
      return Promise.resolve(jsonResponse({ detail: 'Logged out' }));
    }
    return Promise.reject(new Error(`unexpected fetch: ${url}`));
  });
  return { fetchMock, logoutMethods };
}

function renderHome() {
  return render(
    <MemoryRouter>
      <AuthProvider>
        <Home />
      </AuthProvider>
    </MemoryRouter>,
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('Home account bar', () => {
  it('shows the signed-in email and returns to guest mode after logging out', async () => {
    const state = { loggedIn: true };
    const { fetchMock, logoutMethods } = routeFetch(state);
    vi.stubGlobal('fetch', fetchMock);

    renderHome();
    expect(await screen.findByText('demo@arcade.studio')).toBeTruthy();

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: '退出' }));
    });

    expect(logoutMethods).toEqual(['POST']);
    expect(await screen.findByRole('link', { name: '登录' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '退出' })).toBeNull();
  });

  it('offers a login link to guests', async () => {
    vi.stubGlobal('fetch', routeFetch({ loggedIn: false }).fetchMock);

    renderHome();

    expect(await screen.findByRole('link', { name: '登录' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: '退出' })).toBeNull();
  });
});
