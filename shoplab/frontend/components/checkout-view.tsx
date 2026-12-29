"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useState, useSyncExternalStore } from "react";

import { ApiError, callApi, type Cart, type Order, sendApi } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { useSubmit } from "@/lib/use-submit";
import styles from "./checkout-view.module.css";
import form from "./form.module.css";
import { PriceSummary } from "./price-summary";
import { useSession } from "./session";
import { EmptyNote, ErrorNote, Loading, SignInNote } from "./status";

async function placeOrder(body: object): Promise<Order> {
  try {
    return await sendApi<Order>("POST", "/orders", body);
  } catch (failure) {
    // No clear answer: the order may exist, so don't invite a second one.
    if (failure instanceof ApiError && (failure.status === 0 || failure.status === 500)) {
      throw new ApiError(
        failure.status,
        "We can't tell if your order went through. Please check your orders before trying again.",
      );
    }
    throw failure;
  }
}

/** Whether the window is narrower than `width` px. False while rendering on the server. */
function useNarrowerThan(width: number): boolean {
  const query = `(width < ${width}px)`;
  return useSyncExternalStore(
    (changed) => {
      const media = window.matchMedia(query);
      media.addEventListener("change", changed);
      return () => media.removeEventListener("change", changed);
    },
    () => window.matchMedia(query).matches,
    () => false,
  );
}

/** `minWidth` is the narrowest window, in px, that the order can be placed from. */
export function CheckoutView({ minWidth }: { minWidth: number }) {
  const narrow = useNarrowerThan(minWidth);
  const { data, error, retry } = useApi<Cart>("/cart");
  const { refresh } = useSession();
  const router = useRouter();
  const [priced, setPriced] = useState<Cart>();
  const [placed, setPlaced] = useState(false);
  const coupon = useSubmit();
  const order = useSubmit();
  const cart = priced ?? data;
  const busy = order.busy || coupon.busy || placed;

  function applyCoupon(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const code = String(new FormData(event.currentTarget).get("coupon")).trim();
    void coupon.submit(async () => {
      setPriced(await callApi<Cart>(`/cart?coupon=${encodeURIComponent(code)}`));
    });
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(event.currentTarget));
    void order.submit(async () => {
      const { id } = await placeOrder({ ...fields, coupon: cart?.coupon_code });
      // Keeps the button disabled until the order page replaces this one.
      setPlaced(true);
      void refresh();
      router.push(`/orders/${id}`);
    });
  }

  if (error?.status === 401) return <SignInNote next="/checkout" />;
  if (error) return <ErrorNote error={error} retry={retry} />;
  if (!cart) return <Loading />;
  if (cart.items.length === 0) {
    return (
      <EmptyNote title="Your cart is empty">
        <Link href="/">See all products</Link>
      </EmptyNote>
    );
  }
  return (
    <>
      <h1>Checkout</h1>
      <div className={styles.columns}>
        <form className={form.form} method="post" onSubmit={onSubmit}>
          <label>
            Full name
            <input name="shipping_name" autoComplete="name" required maxLength={100} />
          </label>
          <label>
            Address
            <textarea
              name="shipping_address"
              autoComplete="street-address"
              rows={3}
              required
              minLength={5}
              maxLength={500}
            />
          </label>
          {order.error && (
            <p className="error" role="alert">
              {order.error}
            </p>
          )}
          <button type="submit" disabled={busy || narrow}>
            {order.busy || placed ? "Placing your order…" : "Place order"}
          </button>
        </form>
        <section className={form.form} aria-label="Order summary">
          <PriceSummary of={cart} />
          <form className={styles.coupon} onSubmit={applyCoupon}>
            <label>
              Coupon
              <input name="coupon" autoComplete="off" required maxLength={40} />
            </label>
            <button type="submit" disabled={busy}>
              Apply
            </button>
          </form>
          {coupon.error && (
            <p className="error" role="alert">
              {coupon.error}
            </p>
          )}
        </section>
      </div>
    </>
  );
}
