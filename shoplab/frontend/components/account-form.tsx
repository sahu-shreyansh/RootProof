"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import type { FormEvent } from "react";

import { sendApi, type User } from "@/lib/api";
import { safeNextPath } from "@/lib/next-path";
import { useSubmit } from "@/lib/use-submit";
import styles from "./form.module.css";
import { useSession } from "./session";

export function AccountForm({ mode }: { mode: "sign-in" | "sign-up" }) {
  const isNew = mode === "sign-up";
  const next = safeNextPath(useSearchParams().get("next"));
  const router = useRouter();
  const { refresh } = useSession();
  const { busy, error, submit } = useSubmit();

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    void submit(async () => {
      await sendApi<User>("POST", isNew ? "/users" : "/sessions", fields);
      await refresh();
      router.push(next);
    });
  }

  const other = isNew ? "/sign-in" : "/sign-up";
  return (
    // "post" keeps the password out of the address bar if the page's script hasn't loaded.
    <form className={styles.form} method="post" onSubmit={onSubmit}>
      <h1>{isNew ? "Create an account" : "Sign in"}</h1>
      {isNew && (
        <label>
          Name
          <input name="name" autoComplete="name" required maxLength={100} />
        </label>
      )}
      <label>
        Email
        <input name="email" type="email" autoComplete="email" required maxLength={254} />
      </label>
      <label>
        {isNew ? "Password (at least 8 characters)" : "Password"}
        <input
          name="password"
          type="password"
          autoComplete={isNew ? "new-password" : "current-password"}
          required
          minLength={isNew ? 8 : undefined}
          maxLength={200}
        />
      </label>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <button type="submit" disabled={busy}>
        {isNew ? "Create account" : "Sign in"}
      </button>
      <p>
        {isNew ? "Already have an account? " : "New here? "}
        <Link href={next === "/" ? other : `${other}?next=${encodeURIComponent(next)}`}>
          {isNew ? "Sign in" : "Create an account"}
        </Link>
      </p>
    </form>
  );
}
