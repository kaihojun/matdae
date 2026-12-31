"use client";

import { useCallback, useEffect, useState } from "react";
import { api, errorText } from "./api";

const POLL_MS = 1000;

type State<T> = { path: string | null; data: T | null; error: string | null };

/** 불러오고, pending이 true인 동안 계속 다시 확인한다. path가 null이면 불러오지 않는다. */
export function useApi<T>(path: string | null, pending: (data: T) => boolean) {
  const [state, setState] = useState<State<T>>({ path: null, data: null, error: null });
  const [round, setRound] = useState(0);

  useEffect(() => {
    if (path === null) return;
    const stop = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      try {
        const data = await api<T>(path, { signal: stop.signal });
        if (stop.signal.aborted) return;
        setState({ path, data, error: null });
        if (pending(data)) timer = setTimeout(load, POLL_MS);
      } catch (error) {
        if (stop.signal.aborted) return;
        // 이미 보여주던 내용은 지우지 않는다
        setState((old) => ({
          path,
          data: old.path === path ? old.data : null,
          error: errorText(error),
        }));
      }
    };
    void load();
    return () => {
      stop.abort();
      clearTimeout(timer);
    };
  }, [path, pending, round]);

  const reload = useCallback(() => setRound((n) => n + 1), []);
  /** 처리한 뒤 서버가 돌려준 새 결과로 바꾼다. */
  const update = useCallback(
    (data: T) => setState({ path, data, error: null }),
    [path],
  );
  const current = state.path === path;
  return {
    data: current ? state.data : null,
    error: current ? state.error : null,
    reload,
    update,
  };
}
