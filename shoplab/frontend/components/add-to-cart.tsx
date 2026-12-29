"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";

import { ApiError, callApi, type Cart, MAX_QUANTITY, type Product, sendApi } from "@/lib/api";
import { useSubmit } from "@/lib/use-submit";
import styles from "./add-to-cart.module.css";
import { useSession } from "./session";

export function AddToCart({ product }: { product: Product }) {
  const router = useRouter();
  const { cartChanged } = useSession();
  const { busy, error, submit } = useSubmit();
  const [added, setAdded] = useState(false);

  async function add(quantity: number) {
    // The API sets a quantity rather than adding to it, so start from what is in the cart.
    const cart = await callApi<Cart>("/cart");
    const already = cart.items.find((item) => item.product_id === product.id)?.quantity ?? 0;
    if (already + quantity > MAX_QUANTITY) {
      throw new ApiError(422, `You can buy up to ${MAX_QUANTITY}. Your cart has ${already}.`);
    }
    const path = `/cart/items/${encodeURIComponent(product.id)}`;
    cartChanged(await sendApi<Cart>("PUT", path, { quantity: already + quantity }));
    setAdded(true);
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const quantity = Number(new FormData(event.currentTarget).get("quantity"));
    setAdded(false);
    void submit(async () => {
      try {
        await add(quantity);
      } catch (failure) {
        if (!(failure instanceof ApiError) || failure.status !== 401) throw failure;
        router.push(`/sign-in?next=${encodeURIComponent(`/products/${product.id}`)}`);
      }
    });
  }

  return (
    <form className={styles.add} onSubmit={onSubmit}>
      <label>
        Quantity{" "}
        <input
          name="quantity"
          type="number"
          min={1}
          max={MAX_QUANTITY}
          defaultValue={1}
          required
        />
      </label>
      <button type="submit" disabled={busy}>
        Add to cart
      </button>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {added && (
        <p role="status">
          Added. <Link href="/cart">View cart</Link>
        </p>
      )}
    </form>
  );
}
