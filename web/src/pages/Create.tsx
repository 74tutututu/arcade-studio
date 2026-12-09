import { useRef, useState } from 'react';
import type { ChangeEvent, FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ApiError, apiJson, errorMessage, type CreateTaskResponse } from '../lib/api';

const MAX_FILE_BYTES = 5 * 1024 * 1024; // 5 MB, same limit as POST /api/tasks
const IMAGE_NAME = /\.(png|jpe?g|webp)$/i;

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function Create() {
  const navigate = useNavigate();
  const fileInput = useRef<HTMLInputElement>(null);
  const [prompt, setPrompt] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    const picked = e.target.files?.[0] ?? null;
    setFileError(null);
    setError(null);
    if (!picked) {
      setFile(null);
      return;
    }
    // The server checks the decoded image against the selected suffix.
    if (!IMAGE_NAME.test(picked.name)) {
      e.target.value = '';
      setFile(null);
      setFileError(`${picked.name}：请选择 PNG、JPEG 或静态 WebP 图片`);
      return;
    }
    if (picked.size > MAX_FILE_BYTES) {
      e.target.value = '';
      setFile(null);
      setFileError(`${picked.name}：图片大小 ${formatBytes(picked.size)} 超过 5 MB 上限`);
      return;
    }
    setFile(picked);
  };

  const clearFile = () => {
    if (fileInput.current) fileInput.current.value = '';
    setFile(null);
    setFileError(null);
    setError(null);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);

    const trimmed = prompt.trim();
    if (!trimmed) {
      setError('请先写下你的游戏创意');
      return;
    }
    if (!file) {
      setError(fileError ? null : '请选择一张图片作为游戏素材');
      return;
    }

    const form = new FormData();
    form.append('prompt', trimmed);
    form.append('file', file);

    setSubmitting(true);
    try {
      const data = await apiJson<CreateTaskResponse>('/api/tasks', {
        method: 'POST',
        body: form,
      });
      navigate(`/tasks/${data.task_id}`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        navigate('/login');
        return;
      }
      setError(errorMessage(err, '提交失败，请检查网络后重试'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="min-h-screen bg-stone-950 px-6 py-12 text-stone-100">
      <div className="mx-auto max-w-2xl">
        <div className="flex items-center justify-between">
          <Link to="/" className="text-sm font-semibold tracking-widest text-lime-300">
            ARCADE STUDIO
          </Link>
          <Link to="/" className="rounded bg-stone-800 px-3 py-1.5 text-sm hover:bg-stone-700">
            返回首页
          </Link>
        </div>

        <h1 className="mt-8 text-3xl font-semibold">做一个属于你的小游戏</h1>
        <p className="mt-2 text-sm text-stone-400">
          描述玩法并上传一张素材图片，随后可查看每一步生成进度。
        </p>

        <form
          onSubmit={(e) => {
            void handleSubmit(e);
          }}
          className="mt-8 space-y-6 rounded-xl border border-stone-800 bg-stone-900 p-6"
        >
          <div>
            <label htmlFor="prompt" className="mb-2 block text-sm text-stone-300">
              游戏创意 <span className="text-red-400">*</span>
            </label>
            <textarea
              id="prompt"
              required
              rows={4}
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="用我的猫图做主角，30 秒内接到 3 条鱼就赢"
              className="w-full resize-y rounded-md border border-stone-700 bg-stone-950 px-3 py-2 text-stone-100 placeholder-stone-500 focus:border-lime-400 focus:outline-none"
            />
            <p className="mt-1 text-xs text-stone-500">
              写清主角、操作方式和胜利条件，生成结果会更贴合预期。
            </p>
          </div>

          <div>
            <label htmlFor="asset" className="mb-2 block text-sm text-stone-300">
              素材图片（PNG、JPEG 或静态 WebP，≤ 5 MB，≤ 1600 万像素）{" "}
              <span className="text-red-400">*</span>
            </label>
            <input
              id="asset"
              ref={fileInput}
              type="file"
              accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp"
              onChange={handleFileChange}
              className="block w-full cursor-pointer rounded-md border border-dashed border-stone-700 bg-stone-950 px-3 py-3 text-sm text-stone-400 file:mr-3 file:rounded file:border-0 file:bg-stone-800 file:px-3 file:py-1.5 file:text-stone-100 hover:file:bg-stone-700"
            />
            {file && (
              <div className="mt-2 flex items-center justify-between rounded-md bg-stone-950 px-3 py-2 text-sm">
                <span className="truncate text-stone-300">
                  {file.name} <span className="text-stone-500">· {formatBytes(file.size)}</span>
                </span>
                <button
                  type="button"
                  onClick={clearFile}
                  className="ml-3 shrink-0 text-xs text-stone-400 hover:text-stone-200"
                >
                  移除
                </button>
              </div>
            )}
            {fileError && (
              <p role="alert" className="mt-2 text-sm text-red-400">
                {fileError}
              </p>
            )}
          </div>

          {error && (
            <p role="alert" className="text-sm text-red-400">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-md bg-lime-400 px-4 py-2 font-semibold text-stone-950 hover:bg-lime-300 disabled:opacity-50"
          >
            {submitting ? '提交中…' : '开始生成'}
          </button>
        </form>
      </div>
    </main>
  );
}

export default Create;
