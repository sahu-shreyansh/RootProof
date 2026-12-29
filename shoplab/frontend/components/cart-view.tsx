"use client";

import Link from "next/link";
import { type FormEvent, useState } from "react";

import { type Cart, type CartLine, MAX_QUANTITY, sendApi } from "@/lib/api";
import { formatPaise } from "@/lib/money";
import { useApi } from "@/lib/use-api";
import { useSubmit } from "@/lib/use-submit";
import styles from "./cart-view.module.css";
import { useSession } from "./session";
import { EmptyNote, ErrorNote, Loading, SignInNote } from "./status";

export function CartView() {
  const { data, error, retry } = useApi<Cart>("/cart");
  const { cartChanged } = useSession();
  // Each change returns the whole cart, priced by the API.
  const [changed, setChanged] = useState<Cart>();
  const cart = changed ?? data;

  function onChange(next: Cart) {
    setChanged(next);
    cartChanged(next);
  }

  if (error?.status === 401) return <SignInNote next="/cart" />;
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
      <h1>Your cart</h1>
      <ul className={styles.lines}>
        {cart.items.map((line) => (
          <Line key={line.product_id} line={line} onChange={onChange} />
        ))}
      </ul>
      <p className={styles.total}>
        Total <strong>{formatPaise(cart.total)}</strong>
      </p>
      <p className={styles.total}>
        <Link href="/checkout" className="button">
          Checkout
        </Link>
      </p>
    </>
  );
}

function Line({ line, onChange }: { line: CartLine; onChange: (cart: Cart) => void }) {
  const { busy, error, submit } = useSubmit();
  const path = `/cart/items/${encodeURIComponent(line.product_id)}`;

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const quantity = Number(new FormData(event.currentTarget).get("quantity"));
    void submit(async () => onChange(await sendApi<Cart>("PUT", path, { quantity })));
  }

  return (
    <li className={styles.line}>
      <div>
        <Link href={`/products/${line.product_id}`}>{line.name}</Link>
        <div className={styles.unit}>{formatPaise(line.unit_price)} each</div>
      </div>
      <form className={styles.quantity} onSubmit={onSubmit}>
        <input
          // The key shows the saved quantity again after each change.
          key={line.quantity}
          name="quantity"
          type="number"
          min={1}
          max={MAX_QUANTITY}
          defaultValue={line.quantity}
          required
          aria-label={`Quantity of ${line.name}`}
        />
        <button type="submit" disabled={busy}>
          Update
        </button>
        <button
          type="button"
          className="quiet"
          disabled={busy}
          aria-label={`Remove ${line.name}`}
          onClick={() => submit(async () => onChange(await sendApi<Cart>("DELETE", path)))}
        >
          Remove
        </button>
      </form>
      <span className={styles.amount}>{formatPaise(line.line_total)}</span>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </li>
  );
}
