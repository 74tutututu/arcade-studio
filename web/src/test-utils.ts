// Helpers shared by the component tests (not shipped: build output only imports
// modules reachable from main.tsx).
import type { GameManifest } from './components/GameFrame';
import type { GenerationTask } from './lib/api';

/** Minimal Response stand-in: `apiJson` only reads `ok`, `status` and `json()`. */
export function jsonResponse(data: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => data,
  } as unknown as Response;
}

export function jsonError(status: number, detail: string): Response {
  return jsonResponse({ detail }, status);
}

export function makeTask(overrides: Partial<GenerationTask> = {}): GenerationTask {
  return {
    id: 'task-1',
    status: 'running',
    current_step: 'planner',
    error_summary: null,
    game_id: 'game-1',
    version_id: null,
    version_status: null,
    preview_manifest_url: null,
    steps: [],
    ...overrides,
  };
}

export const manifestFixture: GameManifest = {
  protocol_version: '1',
  entry: 'index.html',
  title: '猫接鱼',
  hint: '方向键控制猫，接到 3 条鱼获胜',
  assets: [],
  postMessage: true,
};

export const manifestUrlFixture = 'http://localhost:9000/arcade-games/games/g1/v1/manifest.json';
