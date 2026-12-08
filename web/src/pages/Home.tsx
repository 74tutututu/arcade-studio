import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../hooks/useAuth';

interface GameCard {
  id: string;
  title: string;
  description: string;
  tags: string[];
  cover_url: string | null;
  owner_email: string;
  published_at: string;
}

/** Brand row plus the account actions: create, current user, log out. */
function BrandBar({
  user,
  loggingOut,
  onLogout,
}: {
  user: { email: string } | null;
  loggingOut: boolean;
  onLogout: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <p className="text-sm font-semibold tracking-widest text-lime-300">ARCADE STUDIO</p>
      <div className="flex items-center gap-3 text-sm">
        <Link
          to="/create"
          className="rounded bg-lime-400 px-3 py-1.5 font-medium text-stone-950 hover:bg-lime-300"
        >
          开始创作
        </Link>
        {user ? (
          <>
            <span className="hidden text-stone-400 sm:inline">{user.email}</span>
            <button
              type="button"
              onClick={onLogout}
              disabled={loggingOut}
              className="rounded bg-stone-800 px-3 py-1.5 hover:bg-stone-700 disabled:opacity-50"
            >
              {loggingOut ? '退出中…' : '退出'}
            </button>
          </>
        ) : (
          <Link to="/login" className="rounded bg-stone-800 px-3 py-1.5 hover:bg-stone-700">
            登录
          </Link>
        )}
      </div>
    </div>
  );
}

export default function Home() {
  const { user, refresh } = useAuth();
  const [games, setGames] = useState<GameCard[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [loggingOut, setLoggingOut] = useState(false);

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await fetch('/api/auth/logout', { method: 'POST', credentials: 'include' });
    } finally {
      // Re-read /api/auth/me so the header reflects the server, not a guess.
      await refresh();
      setLoggingOut(false);
    }
  };

  useEffect(() => {
    fetch('/api/games')
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json() as Promise<GameCard[]>;
      })
      .then((data) => {
        setGames(data);
        setLoading(false);
      })
      .catch((e: unknown) => {
        setError(e instanceof Error ? e.message : '加载失败');
        setLoading(false);
      });
  }, []);

  if (loading) {
    return (
      <main className="min-h-screen bg-stone-950 px-6 py-16 text-stone-100">
        <div className="mx-auto max-w-5xl">
          <BrandBar user={user} loggingOut={loggingOut} onLogout={() => { void handleLogout(); }} />
          <p className="mt-8 text-stone-400">加载中…</p>
        </div>
      </main>
    );
  }

  if (error) {
    return (
      <main className="min-h-screen bg-stone-950 px-6 py-16 text-stone-100">
        <div className="mx-auto max-w-5xl">
          <BrandBar user={user} loggingOut={loggingOut} onLogout={() => { void handleLogout(); }} />
          <p className="mt-8 text-red-400">加载游戏列表失败：{error}</p>
        </div>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-stone-950 px-6 py-16 text-stone-100">
      <div className="mx-auto max-w-5xl">
        <BrandBar user={user} loggingOut={loggingOut} onLogout={() => { void handleLogout(); }} />
        <h1 className="mt-6 text-4xl font-semibold">游戏广场</h1>
        <div className="mt-10 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {games.map((game) => (
            <Link
              key={game.id}
              to={`/play/${game.id}`}
              className="group flex flex-col overflow-hidden rounded-xl border border-stone-800 bg-stone-900 hover:border-lime-500 transition-colors"
            >
              <div className="aspect-video overflow-hidden bg-stone-800">
                {game.cover_url ? (
                  <img
                    src={game.cover_url}
                    alt={game.title}
                    className="h-full w-full object-cover group-hover:scale-105 transition-transform"
                  />
                ) : (
                  <div className="h-full w-full flex items-center justify-center text-stone-600 text-sm">
                    无封面
                  </div>
                )}
              </div>
              <div className="flex flex-col gap-2 p-4">
                <h2 className="text-lg font-semibold text-stone-100">{game.title}</h2>
                <p className="text-sm text-stone-400 line-clamp-2">{game.description}</p>
                <div className="flex flex-wrap gap-1 mt-1">
                  {game.tags.map((tag) => (
                    <span
                      key={tag}
                      className="rounded-full bg-stone-800 px-2 py-0.5 text-xs text-stone-300"
                    >
                      {tag}
                    </span>
                  ))}
                </div>
                <p className="mt-auto pt-2 text-xs text-stone-500">
                  {game.owner_email} · {new Date(game.published_at).toLocaleDateString('zh-CN')}
                </p>
              </div>
            </Link>
          ))}
        </div>
        {games.length === 0 && (
          <p className="mt-12 text-stone-500">暂无已发布游戏。</p>
        )}
      </div>
    </main>
  );
}
