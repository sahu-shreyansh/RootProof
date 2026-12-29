"use client";

import type { Storefront } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import styles from "./header.module.css";

export function Notice() {
  const { data } = useApi<Storefront>("/storefront");
  return data?.notice ? <p className={styles.notice}>{data.notice}</p> : null;
}
