"use client";

import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";

import { ApiError, type Cart, callApi, type User } from "@/lib/api";

type Session = {
  /** Undefined until we know; null when signed out. */
  user: User | null | undefined;
  cartCount: number;
  /** Ask the API again who is signed in and what is in the cart. */
  refresh: () => Promise<void>;
  cartChanged: (cart: Cart) => void;
};

const SessionContext = createContext<Session | null>(null);

function countItems(cart: Cart): number {
  return cart.items.reduce((sum, item) => sum + item.quantity, 0);
}

/** What the header shows. Pages rely on the API's own 401, never on this. */
export function SessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>();
  const [cartCount, setCartCount] = useState(0);

  const cartChanged = useCallback((cart: Cart) => setCartCount(countItems(cart)), []);
  const refresh = useCallback(async () => {
    try {
      const me = await callApi<User>("/users/me");
      setUser(me);
      cartChanged(await callApi<Cart>("/cart"));
    } catch (error) {
      const signedOut = error instanceof ApiError && error.status === 401;
      // Any other failure says nothing about who is signed in, so keep what we had.
      setUser((current) => (signedOut ? null : (current ?? null)));
      if (signedOut) setCartCount(0);
    }
  }, [cartChanged]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- it sets state after a request
    void refresh();
  }, [refresh]);

  return (
    <SessionContext value={{ user, cartCount, refresh, cartChanged }}>{children}</SessionContext>
  );
}

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession needs a SessionProvider");
  return session;
}
