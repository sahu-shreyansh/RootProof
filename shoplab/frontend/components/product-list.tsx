"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import type { Product } from "@/lib/api";
import { formatPaise } from "@/lib/money";
import { useApi } from "@/lib/use-api";
import styles from "./product-list.module.css";
import { EmptyNote, ErrorNote, Loading } from "./status";

export function ProductList() {
  const q = (useSearchParams().get("q") ?? "").trim();
  const { data, error, retry } = useApi<Product[]>(`/products?q=${encodeURIComponent(q)}`);

  if (error) return <ErrorNote error={error} retry={retry} />;
  if (!data) return <Loading />;
  if (data.length === 0) {
    return (
      <EmptyNote title={`No products match “${q}”`}>
        <p>
          Try a shorter word, or <Link href="/">see all products</Link>.
        </p>
      </EmptyNote>
    );
  }
  return (
    <>
      <h1>{q ? `Results for “${q}”` : "All products"}</h1>
      <ul className={styles.grid}>
        {data.map((product) => (
          <li key={product.id}>
            <Link href={`/products/${product.id}`} className={styles.card}>
              <span className={styles.category}>{product.category}</span>
              <span className={styles.name}>{product.name}</span>
              <span className={styles.price}>{formatPaise(product.price)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}
