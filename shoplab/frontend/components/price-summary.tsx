import type { Cart, Order } from "@/lib/api";
import { formatPaise } from "@/lib/money";
import styles from "./price-summary.module.css";

/** The items and amounts of a cart or an order. */
export function PriceSummary({ of }: { of: Cart | Order }) {
  return (
    <div className={styles.summary}>
      <ul>
        {of.items.map((item) => (
          <li key={item.product_id}>
            <span>
              {item.name} × {item.quantity}
            </span>
            <span>{formatPaise(item.unit_price * item.quantity)}</span>
          </li>
        ))}
      </ul>
      <dl>
        <div>
          <dt>Subtotal</dt>
          <dd>{formatPaise(of.subtotal)}</dd>
        </div>
        {of.coupon_code && (
          <div>
            <dt>Coupon {of.coupon_code}</dt>
            <dd>−{formatPaise(of.discount)}</dd>
          </div>
        )}
        <div className={styles.total}>
          <dt>Total</dt>
          <dd>{formatPaise(of.total)}</dd>
        </div>
      </dl>
    </div>
  );
}
