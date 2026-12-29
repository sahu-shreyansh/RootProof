"use client";

import Link from "next/link";

import { describeOrder, formatDate } from "@/lib/order-status";
import { useOrder } from "@/lib/use-order";
import styles from "./order-view.module.css";
import { PriceSummary } from "./price-summary";
import { EmptyNote, ErrorNote, Loading, SignInNote } from "./status";

export function OrderView({ id }: { id: string }) {
  const { order, error, slow, retry } = useOrder(id);

  if (error?.status === 401) return <SignInNote next={`/orders/${encodeURIComponent(id)}`} />;
  if (error?.status === 404) {
    return (
      <EmptyNote title={error.message}>
        <Link href="/orders">See your orders</Link>
      </EmptyNote>
    );
  }
  if (error) return <ErrorNote error={error} retry={retry} />;
  if (!order) return <Loading />;

  const { label, detail } = describeOrder(order);
  return (
    <article className={styles.order}>
      <Link href="/orders">Your orders</Link>
      <h1>Order {order.id}</h1>
      <div role="status">
        <strong>{label}</strong>
        <p>{detail}</p>
        {order.status === "pending" && slow && (
          <p>This is taking longer than usual. You don&apos;t need to order again.</p>
        )}
      </div>
      <PriceSummary of={order} />
      <p className={styles.address}>
        Placed {formatDate(order.created_at)}, delivering to {order.shipping_name}
        {"\n"}
        {order.shipping_address}
      </p>
    </article>
  );
}
