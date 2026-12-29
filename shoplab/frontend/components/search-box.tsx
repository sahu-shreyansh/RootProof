"use client";

import Form from "next/form";
import { useSearchParams } from "next/navigation";

import styles from "./header.module.css";

export function SearchBox() {
  const q = useSearchParams().get("q") ?? "";
  return (
    <Form action="/" role="search" className={styles.search}>
      {/* The key resets the box when the search changes some other way, such as Back. */}
      <input
        key={q}
        type="search"
        name="q"
        defaultValue={q}
        maxLength={100}
        aria-label="Search products"
        placeholder="Search products"
      />
      <button type="submit">Search</button>
    </Form>
  );
}
