import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { jsonResponse } from '../test-utils';
import Create from './Create';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('preserves image numbers and sends remaining files in slot order after fixing a selection', async () => {
  vi.stubGlobal('URL', Object.assign(class extends URL {}, {
    createObjectURL: () => 'blob:thumbnail',
    revokeObjectURL: () => {},
  }));
  const fetchMock = vi.fn(async (_url: string, _options: RequestInit) => jsonResponse({
    task_id: 'new-task',
  }));
  vi.stubGlobal('fetch', fetchMock);
  render(
    <MemoryRouter initialEntries={['/create']}>
      <Routes>
        <Route path="/create" element={<Create />} />
        <Route path="/tasks/:id" element={<p>task page</p>} />
      </Routes>
    </MemoryRouter>,
  );

  const input = screen.getByLabelText(/素材图片/);
  const cat = new File(['cat'], 'cat.png');
  const sky = new File(['sky'], 'sky.jpg');
  const prop = new File(['prop'], 'prop.webp');
  const invalid = new File(['invalid'], 'notes.txt');
  fireEvent.change(screen.getByLabelText(/游戏创意/), { target: { value: '图 3 做道具' } });
  fireEvent.change(input, { target: { files: [cat, sky, prop, invalid] } });
  expect(screen.getByRole('alert').textContent).toContain('notes.txt');
  const generate = screen.getByRole('button', { name: '开始生成' });
  fireEvent.click(generate);
  expect(fetchMock).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole('button', { name: '移除图 2 sky.jpg' }));
  expect(screen.getByRole('button', { name: '移除图 3 prop.webp' })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: '忽略这些文件' }));
  fireEvent.click(generate);
  await screen.findByText('task page');
  const [, request] = fetchMock.mock.calls[0];
  if (!(request.body instanceof FormData)) throw new Error('Expected multipart upload');
  expect(request.body.getAll('asset_numbers')).toEqual(['1', '3']);
  expect(request.body.getAll('file')).toEqual([cat, prop]);
});
