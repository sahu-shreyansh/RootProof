"use client";

import { useRef, useState } from "react";

import { ApiError } from "./api";

/** Runs one action at a time, and keeps the message to show if it fails. */
export function useSubmit() {
  const running = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function submit(action: () => Promise<void>) {
    // The ref also stops a second click that lands before the button is disabled.
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError(undefined);
    try {
      await action();
    } catch (failure) {
      if (!(failure instanceof ApiError)) throw failure;
      setError(failure.message);
    } finally {
      running.current = false;
      setBusy(false);
    }
  }

  return { busy, error, submit };
}
