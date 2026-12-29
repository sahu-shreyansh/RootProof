"use client";

import { useCallback, useEffect, useState } from "react";

import { ApiError, callApi } from "./api";

type Result<T> = { key: string; data?: T; error?: ApiError };

/** Load `path`. Both `data` and `error` are undefined while it loads. */
export function useApi<T>(path: string) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<Result<T>>();
  const key = `${attempt} ${path}`;

  useEffect(() => {
    const abort = new AbortController();
    callApi<T>(path, { signal: abort.signal }).then(
      (data) => {
        if (!abort.signal.aborted) setResult({ key, data });
      },
      (error) => {
        if (!abort.signal.aborted) setResult({ key, error });
      },
    );
    return () => abort.abort();
  }, [path, key]);

  // A result for another path is out of date, so it counts as still loading.
  const current = result?.key === key ? result : undefined;
  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  return { data: current?.data, error: current?.error, retry };
}
