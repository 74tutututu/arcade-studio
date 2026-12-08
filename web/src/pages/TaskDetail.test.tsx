import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import TaskDetail from './TaskDetail';
import {
  jsonError,
  jsonResponse,
  makeTask,
  manifestFixture,
  manifestUrlFixture,
} from '../test-utils';
import type { GenerationTask } from '../lib/api';

function renderTask() {
  return render(
    <MemoryRouter initialEntries={['/tasks/task-1']}>
      <Routes>
        <Route path="/tasks/:id" element={<TaskDetail />} />
        <Route path="/create" element={<p>create page</p>} />
        <Route path="/login" element={<p>login page</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

function taskFetchCount(fetchMock: ReturnType<typeof vi.fn>): number {
  return fetchMock.mock.calls.filter(([input]) => String(input).includes('/api/tasks/')).length;
}

/** Route task polls and manifest loads to different fixtures. */
function routeFetch(task: GenerationTask) {
  return vi.fn((input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes('/api/tasks/')) return Promise.resolve(jsonResponse(task));
    return Promise.resolve(jsonResponse(manifestFixture));
  });
}

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('TaskDetail polling', () => {
  it('stops polling once the task is already terminal on arrival', async () => {
    vi.useFakeTimers();
    const succeeded = makeTask({
      status: 'succeeded',
      current_step: 'packer',
      version_id: 'version-1',
      version_status: 'published',
      preview_manifest_url: manifestUrlFixture,
    });
    const fetchMock = routeFetch(succeeded);
    vi.stubGlobal('fetch', fetchMock);

    renderTask();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByText('已完成')).toBeTruthy();

    const callsAtTerminal = taskFetchCount(fetchMock);
    expect(callsAtTerminal).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(taskFetchCount(fetchMock)).toBe(callsAtTerminal);
  });

  it('ignores a stale response that lands after the terminal one', async () => {
    vi.useFakeTimers();
    let resolveSlow!: (value: Response) => void;
    const slow = new Promise<Response>((resolve) => {
      resolveSlow = resolve;
    });
    const succeeded = makeTask({
      status: 'succeeded',
      current_step: 'packer',
      version_id: 'version-1',
      version_status: 'published',
      preview_manifest_url: manifestUrlFixture,
    });
    const fetchMock = vi
      .fn()
      .mockReturnValueOnce(slow)
      .mockReturnValue(Promise.resolve(jsonResponse(succeeded)));
    vi.stubGlobal('fetch', fetchMock);

    renderTask();
    // The t=0 request hangs; the t=2s poll answers with the terminal state.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(screen.getByText('已完成')).toBeTruthy();

    // The slow t=0 response now arrives carrying the older "running" snapshot.
    await act(async () => {
      resolveSlow(jsonResponse(makeTask({ status: 'running', current_step: 'implementer' })));
      await vi.advanceTimersByTimeAsync(0);
    });

    expect(screen.getByText('已完成')).toBeTruthy();
    expect(screen.queryByText('生成中')).toBeNull();
  });

  it('treats 404 as terminal instead of retrying forever', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn().mockResolvedValue(jsonError(404, 'Task not found'));
    vi.stubGlobal('fetch', fetchMock);

    renderTask();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });

    expect(screen.getByText(/任务不存在/)).toBeTruthy();
    expect(screen.getByText('返回修改创意')).toBeTruthy();
    const callsAtFatal = fetchMock.mock.calls.length;

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000);
    });
    expect(fetchMock.mock.calls.length).toBe(callsAtFatal);
  });

  it('publishes a draft and then locks the button on the published state', async () => {
    const draft = makeTask({
      status: 'succeeded',
      current_step: 'packer',
      version_id: 'version-1',
      version_status: 'draft',
      preview_manifest_url: manifestUrlFixture,
    });
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes('/api/tasks/')) return Promise.resolve(jsonResponse(draft));
      if (url.endsWith('/publish') && init?.method === 'POST') {
        return Promise.resolve(
          jsonResponse({
            id: 'version-1',
            game_id: 'game-1',
            manifest_key: 'games/game-1/version-1/manifest.json',
            status: 'published',
            created_at: '2026-12-08T00:00:00Z',
          }),
        );
      }
      return Promise.resolve(jsonResponse(manifestFixture));
    });
    vi.stubGlobal('fetch', fetchMock);

    renderTask();
    const publishButton = await screen.findByRole('button', { name: '发布' });
    await act(async () => {
      fireEvent.click(publishButton);
    });

    expect(fetchMock.mock.calls.some(([url]) => String(url).endsWith('/publish'))).toBe(true);
    const publishedButton = await screen.findByRole('button', { name: '已发布' });
    expect((publishedButton as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText('version-1')).toBeTruthy();
  });
});
