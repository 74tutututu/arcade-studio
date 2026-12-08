import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { GameFrame } from './GameFrame';
import { jsonResponse, manifestFixture, manifestUrlFixture } from '../test-utils';

function dispatchMessage(data: unknown, origin: string, source: MessageEventSource | null) {
  return act(async () => {
    window.dispatchEvent(new MessageEvent('message', { data, origin, source }));
  });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('GameFrame', () => {
  it('accepts GAME_OVER only from its own frame with an opaque origin', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(manifestFixture)));
    const onGameOver = vi.fn();
    render(<GameFrame manifestUrl={manifestUrlFixture} onGameOver={onGameOver} />);

    const iframe = (await screen.findByTitle('猫接鱼')) as HTMLIFrameElement;
    const source = iframe.contentWindow;

    await dispatchMessage({ type: 'GAME_OVER', score: 3 }, 'null', source);
    expect(onGameOver).toHaveBeenCalledWith(3);

    // Same page origin: rejected.
    await dispatchMessage({ type: 'GAME_OVER', score: 7 }, window.location.origin, source);
    // Another opaque-origin frame (origin "null" too): rejected by the source check.
    await dispatchMessage({ type: 'GAME_OVER', score: 9 }, 'null', window);

    expect(onGameOver).toHaveBeenCalledTimes(1);
    expect(onGameOver).toHaveBeenCalledWith(3);
  });

  it('shows an error for an unsupported protocol version', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse({ ...manifestFixture, protocol_version: '2' })),
    );
    render(<GameFrame manifestUrl={manifestUrlFixture} />);

    expect(await screen.findByText(/不支持的协议版本 2/)).toBeTruthy();
    expect(document.querySelector('iframe')).toBeNull();
  });

  it('refuses an entry that points outside the bundle', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(jsonResponse({ ...manifestFixture, entry: 'https://evil.example/x.html' })),
    );
    render(<GameFrame manifestUrl={manifestUrlFixture} />);

    expect(await screen.findByText(/入口不能是绝对地址/)).toBeTruthy();
    expect(document.querySelector('iframe')).toBeNull();
  });

  it('shows a loading hint while the manifest is still in flight', async () => {
    // Never resolves during the assertion window: this is the slow-network state.
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => {})));
    render(<GameFrame manifestUrl={manifestUrlFixture} />);

    expect(screen.getByText('正在加载游戏…')).toBeTruthy();
    expect(document.querySelector('iframe')).toBeNull();
  });
});
