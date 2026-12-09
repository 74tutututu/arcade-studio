import { useEffect, useRef, useState } from 'react';
import { apiJson, errorMessage } from '../lib/api';

export interface GameManifest {
  protocol_version: string;
  entry: string;
  title: string;
  hint: string;
  assets: string[];
  postMessage: boolean;
}

type Phase =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; entryUrl: string; manifest: GameManifest; frameKey: number };

interface GameFrameProps {
  /** URL of a game version's manifest.json (MinIO object, or a same-origin proxy). */
  manifestUrl: string;
  /** Called when the sandboxed game posts `{ type: 'GAME_OVER', score }`. */
  onGameOver?: (score: number) => void;
  /** Called once the manifest is fetched and validated (title/hint live there). */
  onManifest?: (manifest: GameManifest) => void;
  /** Bump this value to re-fetch the manifest and remount the iframe. */
  reloadToken?: number;
  /** Replay control that may hand its focus to the new frame once loaded. */
  focusFrom?: HTMLElement | null;
  className?: string;
}

/**
 * Resolve `entry` against the manifest's own directory, refusing anything that
 * would load code from outside the bundle: absolute URLs, protocol-relative
 * URLs, and parent-directory escapes.
 */
export function resolveEntryUrl(manifestUrl: string, entry: string): string {
  const trimmed = entry.trim();
  if (!trimmed) throw new Error('清单没有指定入口文件');
  if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed)) {
    throw new Error(`入口不能是绝对地址：${trimmed}`);
  }
  if (trimmed.startsWith('//')) {
    throw new Error(`入口不能是协议相对地址：${trimmed}`);
  }
  if (trimmed.split(/[\\/]/).includes('..')) {
    throw new Error(`入口不能跳出游戏包目录：${trimmed}`);
  }
  const base = manifestUrl.substring(0, manifestUrl.lastIndexOf('/') + 1);
  const resolved = new URL(trimmed, base);
  if (!resolved.href.startsWith(base)) {
    throw new Error(`入口必须位于清单同目录下：${trimmed}`);
  }
  return resolved.href;
}

/**
 * Loads a game bundle and runs it in a sandboxed iframe.
 *
 * Protocol (see docs/spec.md): fetch manifest.json → validate protocol_version
 * → resolve `entry` relative to the manifest's directory → load in
 * `<iframe sandbox="allow-scripts">` → the game reports completion via
 * `window.parent.postMessage({ type: 'GAME_OVER', score }, '*')`.
 *
 * ADR-0001: the message source must be the string "null" because a sandboxed
 * iframe without allow-same-origin has an opaque origin. Anything else —
 * including our own origin — is rejected. Every opaque-origin frame shares the
 * origin "null", so the sender must also be this component's own iframe.
 */
export function GameFrame({
  manifestUrl,
  onGameOver,
  onManifest,
  reloadToken = 0,
  focusFrom,
  className = 'h-full w-full',
}: GameFrameProps) {
  const [phase, setPhase] = useState<Phase>({ kind: 'loading' });
  const iframeRef = useRef<HTMLIFrameElement>(null);
  const loadedFrameRef = useRef<HTMLIFrameElement>(null);
  const readyRef = useRef(false);
  // Keep the latest callbacks in refs so the message listener and the loader
  // never need to re-subscribe when a parent re-renders.
  const onGameOverRef = useRef(onGameOver);
  const onManifestRef = useRef(onManifest);

  useEffect(() => {
    onGameOverRef.current = onGameOver;
  }, [onGameOver]);

  useEffect(() => {
    onManifestRef.current = onManifest;
  }, [onManifest]);

  useEffect(() => {
    let cancelled = false;
    readyRef.current = false;
    setPhase({ kind: 'loading' });

    void (async () => {
      try {
        const manifest = await apiJson<GameManifest>(manifestUrl);
        if (cancelled) return;
        if (manifest.protocol_version !== '1') {
          throw new Error(`不支持的协议版本 ${manifest.protocol_version}`);
        }
        const entryUrl = resolveEntryUrl(manifestUrl, manifest.entry);
        readyRef.current = true;
        setPhase({ kind: 'ready', entryUrl, manifest, frameKey: Date.now() });
        onManifestRef.current?.(manifest);
      } catch (e: unknown) {
        if (cancelled) return;
        setPhase({ kind: 'error', message: errorMessage(e, '加载失败') });
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [manifestUrl, reloadToken]);

  useEffect(() => {
    function onMessage(event: MessageEvent) {
      if (event.origin !== 'null') return;
      if (event.source !== iframeRef.current?.contentWindow) return;
      const data = event.data as { type?: unknown; score?: unknown } | null;
      if (!data || data.type !== 'GAME_OVER') return;
      if (!readyRef.current) return;
      const score =
        typeof data.score === 'number' && Number.isFinite(data.score) ? data.score : 0;
      onGameOverRef.current?.(score);
    }
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, []);

  if (phase.kind !== 'ready') {
    return (
      <div className={`flex items-center justify-center p-6 text-center ${className}`}>
        <p className={phase.kind === 'loading' ? 'text-stone-400' : 'text-red-400'}>
          {phase.kind === 'loading' ? '正在加载游戏…' : `加载失败：${phase.message}`}
        </p>
      </div>
    );
  }

  return (
    <iframe
      ref={iframeRef}
      key={phase.frameKey}
      sandbox="allow-scripts"
      src={phase.entryUrl}
      title={phase.manifest.title}
      onLoad={({ currentTarget: frame }) => {
        if (frame !== iframeRef.current || frame === loadedFrameRef.current) return;
        loadedFrameRef.current = frame;
        const active = frame.ownerDocument.activeElement;
        if (active === frame.ownerDocument.body || active === focusFrom) {
          frame.focus({ preventScroll: true });
        }
      }}
      className={`border-0 bg-stone-900 ${className}`}
    />
  );
}
