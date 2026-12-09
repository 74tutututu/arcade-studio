// Shared fetch helpers + API response types for the Create flow.

/** A non-2xx response from the API, carrying the backend's `detail` message. */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

/** FastAPI sends `detail` as a string, or as an array of issue objects on 422. */
function detailToString(detail: unknown): string | null {
  if (typeof detail === 'string' && detail.length > 0) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) =>
        item && typeof item === 'object' && 'msg' in item
          ? String((item as { msg: unknown }).msg)
          : null,
      )
      .filter((msg): msg is string => msg !== null && msg.length > 0);
    if (messages.length > 0) return messages.join('；');
  }
  if (detail !== undefined && detail !== null) return JSON.stringify(detail);
  return null;
}

async function readDetail(res: Response): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: unknown };
    const text = detailToString(body.detail);
    if (text) return text;
  } catch {
    // Body was not JSON (e.g. proxy error page); fall through to the status code.
  }
  return `请求失败（HTTP ${res.status}）`;
}

/** fetch wrapper that throws ApiError for any non-2xx response. */
export async function apiFetch(input: string, init?: RequestInit): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(input, init);
  } catch {
    throw new ApiError(0, '网络错误，请检查连接后重试');
  }
  if (!res.ok) throw new ApiError(res.status, await readDetail(res));
  return res;
}

/** Same as apiFetch, but parses the JSON body. */
export async function apiJson<T>(input: string, init?: RequestInit): Promise<T> {
  const res = await apiFetch(input, init);
  return (await res.json()) as T;
}

/** One message for any thrown value; `fallback` when nothing usable is inside. */
export function errorMessage(e: unknown, fallback: string): string {
  if (e instanceof ApiError) return e.detail;
  if (e instanceof Error && e.message) return e.message;
  return fallback;
}

export type TaskStatus = 'pending' | 'running' | 'succeeded' | 'failed';
export type VersionStatus = 'draft' | 'published';

export interface AgentStep {
  id: string;
  step_name: string;
  model: string | null;
  input_summary: string;
  output_summary: string;
}

export interface TaskAsset {
  number: number;
  filename: string | null;
}

export interface GenerationTask {
  id: string;
  status: TaskStatus;
  current_step: string | null;
  error_summary: string | null;
  game_id: string;
  /** The task's game version, whatever its status; null before packer runs. */
  version_id: string | null;
  version_status: VersionStatus | null;
  /** Manifest of that version (draft or published); null before packer runs. */
  preview_manifest_url: string | null;
  steps: AgentStep[];
  assets?: TaskAsset[];
}

export interface CreateTaskResponse {
  task_id: string;
}

export interface PublishVersionResponse {
  id: string;
  game_id: string;
  manifest_key: string;
  status: string;
  created_at: string;
}

/** Public game detail returned by GET /api/games/:id (published versions only). */
export interface GameDetail {
  id: string;
  title: string;
  description: string;
  tags: string[];
  cover_url: string | null;
  owner_email: string;
  published_at: string;
  manifest_url: string;
}
