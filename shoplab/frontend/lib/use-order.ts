"use client";

import { useCallback, useEffect, useState } from "react";

import { type ApiError, callApi, type Order } from "./api";

const POLL_MS = 2_000;
const SLOW_POLL_MS = 10_000;
const SLOW_AFTER_MS = 60_000;

type State = { key: string; order?: Order; error?: ApiError; slow?: boolean };

/** Load an order, and keep asking until the worker has dealt with it. */
export function useOrder(id: string) {
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<State>();
  const key = `${attempt} ${id}`;

  useEffect(() => {
    const abort = new AbortController();
    const started = Date.now();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let order: Order | undefined;

    async function load() {
      try {
        order = await callApi<Order>(`/orders/${encodeURIComponent(id)}`, { signal: abort.signal });
      } catch (failure) {
        if (abort.signal.aborted) return;
        const error = failure as ApiError;
        // One failed poll doesn't matter once the order is on screen, unless the session ended.
        if (!order || error.status === 401) {
          setState({ key, error });
          return;
        }
      }
      if (abort.signal.aborted) return;
      const slow = Date.now() - started >= SLOW_AFTER_MS;
      setState({ key, order, slow });
      if (order?.status === "pending") timer = setTimeout(load, slow ? SLOW_POLL_MS : POLL_MS);
    }

    void load();
    return () => {
      abort.abort();
      clearTimeout(timer);
    };
  }, [id, key]);

  const current = state?.key === key ? state : undefined;
  const retry = useCallback(() => setAttempt((n) => n + 1), []);
  return { order: current?.order, error: current?.error, slow: current?.slow ?? false, retry };
}
