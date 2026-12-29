import type { OrderSummary } from "./api";

const STATUS: Record<OrderSummary["status"], { label: string; detail: string }> = {
  pending: { label: "Pending", detail: "We're confirming your order. This page updates itself." },
  confirmed: { label: "Confirmed", detail: "Thank you. Your order is confirmed." },
  payment_failed: {
    label: "Payment failed",
    detail: "This order wasn't paid for. Its items went back to your cart.",
  },
  cancelled: { label: "Cancelled", detail: "An item sold out, so we cancelled this order." },
};

export function describeOrder(order: Pick<OrderSummary, "status" | "payment_status">) {
  const { label, detail } = STATUS[order.status];
  return order.payment_status === "refunded"
    ? { label: `${label}, refunded`, detail: `${detail} Your payment has been refunded.` }
    : { label, detail };
}

const dateFormat = new Intl.DateTimeFormat("en-IN", { dateStyle: "medium", timeStyle: "short" });

export function formatDate(iso: string): string {
  return dateFormat.format(new Date(iso));
}
