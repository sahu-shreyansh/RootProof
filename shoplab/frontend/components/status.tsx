import Link from "next/link";
import type { ReactNode } from "react";

import type { ApiError } from "@/lib/api";
import styles from "./status.module.css";

export function Loading() {
  return (
    <p className={styles.note} role="status">
      Loading…
    </p>
  );
}

export function ErrorNote({ error, retry }: { error: ApiError; retry: () => void }) {
  return (
    <div className={styles.note} role="alert">
      <p>{error.message}</p>
      <button onClick={retry}>Try again</button>
    </div>
  );
}

/** Shown when the API answers 401. `next` is where to return after signing in. */
export function SignInNote({ next }: { next: string }) {
  return (
    <EmptyNote title="Please sign in">
      <Link href={`/sign-in?next=${encodeURIComponent(next)}`}>Sign in to continue</Link>
    </EmptyNote>
  );
}

export function EmptyNote({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className={styles.note}>
      <h1>{title}</h1>
      {children}
    </div>
  );
}
