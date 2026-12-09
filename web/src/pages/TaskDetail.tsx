import { useEffect, useRef, useState, type MouseEvent } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { GameFrame } from '../components/GameFrame';
import {
  ApiError,
  apiJson,
  errorMessage,
  type AgentStep,
  type GenerationTask,
  type PublishVersionResponse,
  type TaskStatus,
} from '../lib/api';

const POLL_INTERVAL_MS = 2000;
const SUMMARY_PREVIEW_CHARS = 260;
// Errors that mean "this task will never load": retrying cannot change them.
const TERMINAL_ERROR_STATUSES = [400, 403, 404];

const STATUS_LABELS: Record<TaskStatus, string> = {
  pending: '排队中',
  running: '生成中',
  succeeded: '已完成',
  failed: '失败',
};

const STATUS_STYLES: Record<TaskStatus, string> = {
  pending: 'bg-stone-800 text-stone-300',
  running: 'bg-sky-900/60 text-sky-300',
  succeeded: 'bg-lime-900/60 text-lime-300',
  failed: 'bg-red-900/60 text-red-300',
};

const STEP_LABELS: Record<string, string> = {
  planner: '策划',
  implementer: '实现',
  validator: '校验',
  repair: '修复',
  packer: '打包',
};

function isTerminal(status: TaskStatus): boolean {
  return status === 'succeeded' || status === 'failed';
}

function stepLabel(name: string | null): string {
  if (!name) return '未知';
  return STEP_LABELS[name] ?? name;
}

function TaskDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [task, setTask] = useState<GenerationTask | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [fatalError, setFatalError] = useState<string | null>(null);
  const [score, setScore] = useState<number | null>(null);
  const [replay, setReplay] = useState<{ token: number; control: HTMLElement | null }>({
    token: 0,
    control: null,
  });
  const [publishing, setPublishing] = useState(false);
  const [publishError, setPublishError] = useState<string | null>(null);

  // Set once the task reaches a terminal state (or a non-retryable error);
  // polling stops for good.
  const stoppedRef = useRef(false);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    // Monotonic request id: only the newest response may touch the screen, so a
    // slow older poll cannot overwrite a newer terminal state.
    let latestReqId = 0;
    stoppedRef.current = false;
    setTask(null);
    setError(null);
    setFatalError(null);
    setScore(null);
    setPublishError(null);

    const stopPolling = () => {
      stoppedRef.current = true;
      if (timerRef.current !== null) {
        window.clearInterval(timerRef.current);
        timerRef.current = null;
      }
    };

    const load = async () => {
      if (stoppedRef.current) return;
      const reqId = ++latestReqId;
      try {
        const data = await apiJson<GenerationTask>(`/api/tasks/${id}`);
        if (cancelled || reqId !== latestReqId || stoppedRef.current) return;
        setTask(data);
        setError(null);
        if (isTerminal(data.status)) stopPolling();
      } catch (e) {
        if (cancelled || reqId !== latestReqId) return;
        if (e instanceof ApiError && e.status === 401) {
          navigate('/login', { replace: true });
          return;
        }
        if (e instanceof ApiError && TERMINAL_ERROR_STATUSES.includes(e.status)) {
          stopPolling();
          setFatalError(e.status === 404 ? '任务不存在，或你无权访问该任务' : e.detail);
          return;
        }
        // Network errors and 5xx: keep the task on screen and retry next tick.
        setError(errorMessage(e, '加载失败'));
      }
    };

    // Fetch immediately, then poll until the task is terminal.
    timerRef.current = window.setInterval(() => {
      void load();
    }, POLL_INTERVAL_MS);
    void load();

    return () => {
      cancelled = true;
      if (timerRef.current !== null) {
        window.clearInterval(timerRef.current);
        timerRef.current = null;
      }
    };
  }, [id, navigate]);

  const handlePublish = async () => {
    if (!task || publishing || task.version_status !== 'draft') return;
    setPublishing(true);
    setPublishError(null);
    try {
      await apiJson<PublishVersionResponse>(`/api/games/${task.game_id}/publish`, {
        method: 'POST',
      });
      // Keep the preview: the same version is what visitors will now load.
      setTask((current) => (current ? { ...current, version_status: 'published' } : current));
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        navigate('/login');
        return;
      }
      setPublishError(errorMessage(e, '发布失败，请检查网络后重试'));
    } finally {
      setPublishing(false);
    }
  };

  const replayPreview = (event: MouseEvent<HTMLButtonElement>) => {
    const control = event.currentTarget;
    setScore(null);
    setReplay(({ token }) => ({ token: token + 1, control }));
  };

  return (
    <main className="min-h-screen bg-stone-950 px-6 py-10 text-stone-100">
      <div className="mx-auto max-w-3xl">
        <div className="flex items-center justify-between">
          <Link to="/" className="text-sm font-semibold tracking-widest text-lime-300">
            ARCADE STUDIO
          </Link>
          <div className="flex gap-2">
            <Link
              to="/create"
              className="rounded bg-stone-800 px-3 py-1.5 text-sm hover:bg-stone-700"
            >
              新建
            </Link>
            <Link
              to="/"
              className="rounded bg-stone-800 px-3 py-1.5 text-sm hover:bg-stone-700"
            >
              返回首页
            </Link>
          </div>
        </div>

        <h1 className="mt-8 text-2xl font-semibold">生成任务</h1>
        <p className="mt-1 font-mono text-xs text-stone-500">任务编号：{id}</p>

        {fatalError ? (
          <div className="mt-10 space-y-4">
            <p className="text-red-400">{fatalError}</p>
            <div className="flex gap-3">
              <Link
                to="/create"
                className="rounded bg-stone-800 px-4 py-2 text-sm hover:bg-stone-700"
              >
                返回修改创意
              </Link>
              <Link
                to="/"
                className="rounded bg-stone-800 px-4 py-2 text-sm hover:bg-stone-700"
              >
                返回首页
              </Link>
            </div>
          </div>
        ) : !task ? (
          <p className="mt-10 text-stone-400">
            {error ? `加载任务失败（正在重试）：${error}` : '正在加载任务…'}
          </p>
        ) : (
          <>
            {error && (
              <p
                role="alert"
                className="mt-4 rounded border border-red-900/60 bg-red-950/30 px-3 py-2 text-sm text-red-300"
              >
                状态刷新失败（会自动重试）：{error}
              </p>
            )}

            <section
              aria-live="polite"
              className="mt-6 flex flex-wrap items-center gap-3 rounded-xl border border-stone-800 bg-stone-900 px-5 py-4"
            >
              <span
                aria-label="任务状态"
                className={`rounded-full px-3 py-1 text-sm font-medium ${STATUS_STYLES[task.status] ?? 'bg-stone-800 text-stone-300'}`}
              >
                {STATUS_LABELS[task.status] ?? task.status}
              </span>
              <span className="text-sm text-stone-400">
                当前步骤：
                <span className="text-stone-200">
                  {isTerminal(task.status) ? '—' : stepLabel(task.current_step)}
                </span>
              </span>
              {!isTerminal(task.status) && (
                <span className="ml-auto text-xs text-stone-500">每 2 秒自动刷新</span>
              )}
            </section>

            {task.assets?.length ? (
              <section className="mt-6 rounded-xl border border-stone-800 bg-stone-900 px-5 py-4">
                <h2 className="text-sm font-semibold">本次上传的素材</h2>
                <ul className="mt-2 flex flex-wrap gap-2">
                  {task.assets.map(({ number, filename }) => (
                    <li key={number} className="max-w-full break-words rounded bg-stone-950 px-2 py-1 text-xs text-stone-300">
                      <span className="font-medium text-lime-300">图 {number}</span>
                      {filename && ` · ${filename}`}
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}

            {task.status === 'failed' && (
              <section className="mt-6 rounded-xl border border-red-900/60 bg-red-950/30 p-5">
                <h2 className="font-semibold text-red-300">生成失败</h2>
                <p className="mt-1 text-sm text-stone-400">
                  失败步骤：<span className="text-stone-200">{stepLabel(task.current_step)}</span>
                </p>
                <p className="mt-2 whitespace-pre-wrap break-words text-sm text-stone-300">
                  {task.error_summary ?? '未提供失败原因'}
                </p>
                <Link
                  to="/create"
                  className="mt-4 inline-block rounded bg-stone-800 px-4 py-2 text-sm hover:bg-stone-700"
                >
                  返回修改创意
                </Link>
              </section>
            )}

            {task.status === 'succeeded' && task.preview_manifest_url && (
              <section className="mt-6 rounded-xl border border-stone-800 bg-stone-900 p-4">
                <div className="flex items-center justify-between">
                  <div>
                    <h2 className="text-lg font-semibold">预览</h2>
                    <p className="text-xs text-stone-500">
                      {task.version_status === 'published'
                        ? '这是已发布版本，访客从首页进入时加载的就是这一版。'
                        : '这是生成出来的草稿版本，发布前只有你能看到。'}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={replayPreview}
                    className="rounded bg-stone-800 px-3 py-1.5 text-sm hover:bg-stone-700"
                  >
                    重新开始
                  </button>
                </div>
                <div className="relative mt-3 h-[520px] overflow-hidden rounded-lg bg-stone-950">
                  <GameFrame
                    manifestUrl={task.preview_manifest_url}
                    onGameOver={setScore}
                    reloadToken={replay.token}
                    focusFrom={replay.control}
                    className="h-full w-full"
                  />
                  {score !== null && (
                    <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3 bg-stone-950/85 backdrop-blur-sm">
                      <p className="text-xl font-semibold text-lime-300">这一局结束</p>
                      <p className="text-2xl">得分：{score}</p>
                      <button
                        type="button"
                        onClick={replayPreview}
                        className="rounded bg-lime-400 px-5 py-2 font-medium text-stone-950 hover:bg-lime-300"
                      >
                        再玩一次
                      </button>
                    </div>
                  )}
                </div>
              </section>
            )}

            {task.status === 'succeeded' && task.version_status === null && (
              <p className="mt-6 text-sm text-stone-500">该任务没有可预览或发布的版本。</p>
            )}

            {task.status === 'succeeded' && task.version_status !== null && (
              <section className="mt-6 rounded-xl border border-stone-800 bg-stone-900 px-5 py-4">
                <div className="flex flex-wrap items-center gap-3">
                  <button
                    type="button"
                    onClick={() => {
                      void handlePublish();
                    }}
                    disabled={task.version_status === 'published' || publishing}
                    className="rounded bg-lime-400 px-5 py-2 font-semibold text-stone-950 hover:bg-lime-300 disabled:opacity-50"
                  >
                    {task.version_status === 'published'
                      ? '已发布'
                      : publishing
                        ? '发布中…'
                        : '发布'}
                  </button>
                  {task.version_status === 'published' && (
                    <p className="text-sm text-lime-300">
                      已发布，可在{' '}
                      <Link to="/" className="underline hover:text-lime-200">
                        首页
                      </Link>{' '}
                      查看，或{' '}
                      <Link
                        to={`/play/${task.game_id}`}
                        className="underline hover:text-lime-200"
                      >
                        直接游玩
                      </Link>
                    </p>
                  )}
                  {publishError && (
                    <p role="alert" className="text-sm text-red-400">
                      发布失败：{publishError}
                    </p>
                  )}
                </div>
                {task.version_id && (
                  <p className="mt-3 text-xs text-stone-500">
                    版本编号：<code className="font-mono text-stone-400">{task.version_id}</code>
                  </p>
                )}
              </section>
            )}

            <section className="mt-8">
              <h2 className="text-lg font-semibold">
                执行步骤{' '}
                <span className="text-sm font-normal text-stone-500">
                  （{task.steps.length} 步）
                </span>
              </h2>
              {task.steps.length === 0 ? (
                <p className="mt-3 text-sm text-stone-500">
                  还没有步骤记录，任务开始执行后会逐步出现。
                </p>
              ) : (
                <ol className="mt-4 space-y-3">
                  {task.steps.map((step, index) => (
                    <StepRow key={step.id} step={step} index={index} />
                  ))}
                </ol>
              )}
            </section>
          </>
        )}
      </div>
    </main>
  );
}

function StepRow({ step, index }: { step: AgentStep; index: number }) {
  const [expanded, setExpanded] = useState(false);
  const summary = step.output_summary ?? '';
  const isLong = summary.length > SUMMARY_PREVIEW_CHARS;
  const shown = isLong && !expanded ? `${summary.slice(0, SUMMARY_PREVIEW_CHARS)}…` : summary;

  return (
    <li className="rounded-lg border border-stone-800 bg-stone-900 p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-stone-500">#{index + 1}</span>
        <span className="font-medium text-stone-100">
          {STEP_LABELS[step.step_name] ?? step.step_name}
        </span>
        <code className="rounded bg-stone-950 px-1.5 py-0.5 text-xs text-stone-500">
          {step.step_name}
        </code>
        {step.model && (
          <span className="rounded-full bg-stone-800 px-2 py-0.5 text-xs text-stone-300">
            {step.model}
          </span>
        )}
      </div>

      {step.input_summary && (
        <p className="mt-2 line-clamp-2 text-xs text-stone-500">输入：{step.input_summary}</p>
      )}

      {summary ? (
        <>
          <p className="mt-2 whitespace-pre-wrap break-words text-sm text-stone-300">{shown}</p>
          {isLong && (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="mt-2 text-xs text-lime-300 hover:underline"
            >
              {expanded ? '收起' : `展开全部（${summary.length} 字）`}
            </button>
          )}
        </>
      ) : (
        <p className="mt-2 text-sm text-stone-500">（暂无输出摘要）</p>
      )}
    </li>
  );
}

export default TaskDetail;
