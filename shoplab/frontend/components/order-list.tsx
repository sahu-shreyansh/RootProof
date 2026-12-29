"use client";

import Link from "next/link";

import type { OrderSummary } from "@/lib/api";
import { formatPaise } from "@/lib/money";
import { describeOrder, formatDate } from "@/lib/order-status";
import { useApi } from "@/lib/use-api";
import styles from "./order-list.module.css";
import { EmptyNote, ErrorNote, Loading, SignInNote } from "./status";

export function OrderList() {
  const { data, error, retry } = useApi<OrderSummary[]>("/orders");

  if (error?.status === 401) return <SignInNote next="/orders" />;
  if (error) return <ErrorNote error={error} retry={retry} />;
  if (!data) return <Loading />;
  if (data.length === 0) {
    return (
      <EmptyNote title="No orders yet">
        <Link href="/">See all products</Link>
      </EmptyNote>
    );
  }
  return (
    <>
      <h1>Your orders</h1>
      <ul className={styles.orders}>
        {data.map((order) => (
          <li key={order.id}>
            <Link href={`/orders/${order.id}`}>{order.id}</Link>
            <span>{formatDate(order.created_at)}</span>
            <span>{describeOrder(order).label}</span>
            <span className={styles.total}>{formatPaise(order.total)}</span>
          </li>
        ))}
      </ul>
    </>
  );
}
