"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { sendApi } from "@/lib/api";
import styles from "./header.module.css";
import { useSession } from "./session";

export function AccountLinks() {
  const { user, cartCount, refresh } = useSession();
  const router = useRouter();
  const [failed, setFailed] = useState(false);

  async function signOut() {
    setFailed(false);
    try {
      await sendApi("DELETE", "/sessions");
    } catch {
      setFailed(true);
      return;
    }
    await refresh();
    router.push("/");
  }

  if (user === undefined) return null;
  return (
    <nav className={styles.links} aria-label="Account">
      {user ? (
        <>
          <span>{user.name}</span>
          <Link href="/cart">Cart ({cartCount})</Link>
          <Link href="/orders">Orders</Link>
          <button className="quiet" onClick={signOut}>
            Sign out
          </button>
          {failed && (
            <span className="error" role="alert">
              Couldn&apos;t sign out. Please try again.
            </span>
          )}
        </>
      ) : (
        <>
          <Link href="/sign-in">Sign in</Link>
          <Link href="/sign-up">Sign up</Link>
        </>
      )}
    </nav>
  );
}
