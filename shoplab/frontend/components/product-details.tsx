"use client";

import Link from "next/link";

import type { Product } from "@/lib/api";
import { formatPaise } from "@/lib/money";
import { useApi } from "@/lib/use-api";
import { AddToCart } from "./add-to-cart";
import styles from "./product-details.module.css";
import { EmptyNote, ErrorNote, Loading } from "./status";

function stockLabel(stock: number): string {
  if (stock === 0) return "Out of stock";
  return stock < 10 ? `Only ${stock} left` : "In stock";
}

export function ProductDetails({ id }: { id: string }) {
  const { data, error, retry } = useApi<Product>(`/products/${encodeURIComponent(id)}`);

  if (error?.status === 404) {
    return (
      <EmptyNote title={error.message}>
        <Link href="/">See all products</Link>
      </EmptyNote>
    );
  }
  if (error) return <ErrorNote error={error} retry={retry} />;
  if (!data) return <Loading />;
  return (
    <article className={styles.product}>
      <Link href="/">All products</Link>
      <h1>{data.name}</h1>
      <p className={styles.price}>{formatPaise(data.price)}</p>
      <p>{data.description}</p>
      <p className={styles.stock}>{stockLabel(data.stock)}</p>
      {data.stock > 0 && <AddToCart product={data} />}
    </article>
  );
}
