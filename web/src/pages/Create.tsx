import { useEffect, useState } from 'react';
import type { ChangeEvent, FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ApiError, apiJson, errorMessage, type CreateTaskResponse } from '../lib/api';

const MAX_FILES = 5;
const MAX_FILE_BYTES = 5 * 1024 * 1024; // 5 MB, same limit as POST /api/tasks
const IMAGE_NAME = /\.(png|jpe?g|webp)$/i;

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

interface SelectedAsset {
  number: number;
  file: File;
}

function AssetThumbnail({ file }: { file: File }) {
  const [src, setSrc] = useState<string>();
  useEffect(() => {
    const url = URL.createObjectURL(file);
    setSrc(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  return (
    <div className="flex size-12 shrink-0 items-center justify-center overflow-hidden rounded bg-stone-800">
      {src && <img src={src} alt="" className="h-full w-full object-contain" />}
    </div>
  );
}

function Create() {
  const navigate = useNavigate();
  const [prompt, setPrompt] = useState('');
  const [assets, setAssets] = useState<SelectedAsset[]>([]);
  const [fileErrors, setFileErrors] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    const picked = Array.from(e.target.files ?? []);
    if (!picked.length) return;
    e.target.value = '';
    setError(null);

    const available = Array.from({ length: MAX_FILES }, (_, i) => i + 1)
      .filter((number) => !assets.some((asset) => asset.number === number));
    const additions: SelectedAsset[] = [];
    const errors: string[] = [];
    for (const file of picked) {
      if (!IMAGE_NAME.test(file.name)) {
        errors.push(`${file.name}：请选择 PNG、JPEG 或静态 WebP 图片`);
      } else if (file.size > MAX_FILE_BYTES) {
        errors.push(`${file.name}：图片大小 ${formatBytes(file.size)} 超过 5 MB 上限`);
      } else {
        const number = available.shift();
        if (number === undefined) {
          errors.push(`${file.name}：每次最多选择 5 张图片`);
        } else {
          additions.push({ number, file });
        }
      }
    }
    setAssets([...assets, ...additions].sort((a, b) => a.number - b.number));
    setFileErrors(errors);
  };

  const removeAsset = (number: number) => {
    setAssets((selected) => selected.filter((asset) => asset.number !== number));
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
    if (submitting || fileErrors.length) return;
    if (!assets.length) {
      setError('请至少选择一张图片作为游戏素材');
      return;
    }

    const form = new FormData();
    form.append('prompt', trimmed);
    for (const { file, number } of assets) {
      form.append('file', file);
      form.append('asset_numbers', String(number));
    }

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
          描述玩法，添加 1–5 张游戏素材。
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
              placeholder="图 1 做主角、图 2 做背景、图 3 做道具，集齐 3 个道具获胜"
              className="w-full resize-y rounded-md border border-stone-700 bg-stone-950 px-3 py-2 text-stone-100 placeholder-stone-500 focus:border-lime-400 focus:outline-none"
            />
            <p className="mt-1 text-xs text-stone-500">
              用图片编号指定用途，写清操作方式和胜利条件。
            </p>
          </div>

          <div>
            <label htmlFor="asset" className="mb-2 block text-sm text-stone-300">
              素材图片（PNG、JPEG 或静态 WebP，每张最多 5 MB 和 1600 万像素）{' '}
              <span className="text-red-400">*</span>
            </label>
            <input
              id="asset"
              type="file"
              multiple
              disabled={submitting}
              accept=".png,.jpg,.jpeg,.webp,image/png,image/jpeg,image/webp"
              onChange={handleFileChange}
              className="block w-full cursor-pointer rounded-md border border-dashed border-stone-700 bg-stone-950 px-3 py-3 text-sm text-stone-400 file:mr-3 file:rounded file:border-0 file:bg-stone-800 file:px-3 file:py-1.5 file:text-stone-100 hover:file:bg-stone-700"
            />
            {assets.length > 0 && (
              <ul aria-label="已选素材" className="mt-3 space-y-2">
                {assets.map(({ number, file }) => (
                  <li
                    key={number}
                    className="flex items-center gap-3 rounded-md bg-stone-950 px-3 py-2 text-sm"
                  >
                    <AssetThumbnail file={file} />
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-lime-300">图 {number}</p>
                      <p className="truncate text-stone-300" title={file.name}>{file.name}</p>
                      <p className="text-xs text-stone-500">{formatBytes(file.size)}</p>
                    </div>
                    <button
                      type="button"
                      aria-label={`移除图 ${number} ${file.name}`}
                      disabled={submitting}
                      onClick={() => removeAsset(number)}
                      className="shrink-0 rounded px-2 py-1 text-xs text-stone-400 hover:text-stone-200"
                    >
                      移除
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {fileErrors.length > 0 && (
              <div className="mt-3 rounded border border-red-900/60 bg-red-950/30 px-3 py-2">
                <ul role="alert" className="space-y-1 break-words text-sm text-red-300">
                  {fileErrors.map((message, index) => <li key={index}>{message}</li>)}
                </ul>
                <button
                  type="button"
                  onClick={() => setFileErrors([])}
                  className="mt-2 text-xs text-stone-300 underline"
                >
                  忽略这些文件
                </button>
              </div>
            )}
          </div>

          {error && (
            <p role="alert" className="text-sm text-red-400">
              {error}
            </p>
          )}

          <button
            type="submit"
            disabled={submitting || fileErrors.length > 0}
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
