import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { GameFrame, type GameManifest } from '../components/GameFrame';
import { apiJson, errorMessage, type GameDetail } from '../lib/api';

export default function Play() {
  const { id } = useParams<{ id: string }>();
  const [detail, setDetail] = useState<GameDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [manifest, setManifest] = useState<GameManifest | null>(null);
  const [score, setScore] = useState<number | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    setDetail(null);
    setError(null);
    setManifest(null);
    setScore(null);
    apiJson<GameDetail>(`/api/games/${id}`)
      .then((data) => {
        if (!cancelled) setDetail(data);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(errorMessage(e, '加载失败'));
      });
    return () => {
      cancelled = true;
    };
  }, [id]);

  const replay = () => {
    setScore(null);
    setReloadToken((n) => n + 1);
  };

  const title = manifest?.title ?? detail?.title ?? 'ARCADE STUDIO';
  const hint = manifest?.hint ?? '';

  return (
    <div className="flex min-h-screen flex-col bg-stone-950 text-stone-100">
      <header className="flex items-center justify-between border-b border-stone-800 px-6 py-4">
        <div>
          <h1 className="text-lg font-semibold">{title}</h1>
          {hint && <p className="text-xs text-stone-400">{hint}</p>}
        </div>
        <Link to="/" className="rounded bg-stone-800 px-3 py-1.5 text-sm hover:bg-stone-700">
          返回首页
        </Link>
      </header>

      {error ? (
        <main className="flex flex-1 flex-col items-center justify-center gap-4 px-6 py-10 text-center">
          <p className="text-red-400">加载失败：{error}</p>
          <Link
            to="/"
            className="rounded bg-stone-800 px-4 py-2 text-stone-100 hover:bg-stone-700"
          >
            返回首页
          </Link>
        </main>
      ) : !detail ? (
        <main className="flex flex-1 items-center justify-center px-6 py-10 text-center">
          <p className="text-stone-400">正在加载游戏…</p>
        </main>
      ) : (
        <div className="relative flex min-h-0 flex-1">
          {/* An iframe is a replaced element: `inset-0` alone leaves its intrinsic
              150px height, and a bare `h-full` has no definite parent to resolve
              against. Both are needed to fill the remaining viewport. */}
          <GameFrame
            manifestUrl={detail.manifest_url}
            onGameOver={setScore}
            onManifest={setManifest}
            reloadToken={reloadToken}
            className="absolute inset-0 h-full w-full"
          />
          {score !== null && (
            <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-4 bg-stone-950/85 backdrop-blur-sm">
              <p className="text-2xl font-semibold text-lime-300">游戏结束</p>
              <p className="text-xl">得分：{score}</p>
              <div className="flex gap-3">
                <button
                  onClick={replay}
                  className="rounded bg-lime-400 px-5 py-2 font-medium text-stone-950 hover:bg-lime-300"
                >
                  重玩
                </button>
                <Link
                  to="/"
                  className="rounded bg-stone-800 px-5 py-2 font-medium hover:bg-stone-700"
                >
                  返回首页
                </Link>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
