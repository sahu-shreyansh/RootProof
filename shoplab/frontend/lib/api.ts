/** The one place that calls the ShopLab API. */

export type Product = {
  id: string;
  name: string;
  description: string;
  category: string;
  price: number;
  stock: number;
};

export type Storefront = { notice: string | null };

export type User = { id: string; email: string; name: string };

export type CartLine = {
  product_id: string;
  name: string;
  unit_price: number;
  quantity: number;
  line_total: number;
};

export type Cart = {
  items: CartLine[];
  coupon_code: string | null;
  subtotal: number;
  discount: number;
  total: number;
};

export type OrderSummary = {
  id: string;
  status: "pending" | "confirmed" | "payment_failed" | "cancelled";
  payment_status: "unpaid" | "paid" | "failed" | "refunded";
  total: number;
  created_at: string;
};

export type Order = OrderSummary & {
  shipping_name: string;
  shipping_address: string;
  coupon_code: string | null;
  subtotal: number;
  discount: number;
  items: Omit<CartLine, "line_total">[];
};

/** The most of one product the API lets a cart hold. */
export const MAX_QUANTITY = 99;

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** The API's own message, when it sent one meant for people. */
function messageFrom(status: number, body: unknown): string {
  if (body && typeof body === "object" && "detail" in body && typeof body.detail === "string") {
    return body.detail;
  }
  // The API's field errors are a list written for developers.
  if (status === 422) return "Please check what you entered and try again.";
  return "Something went wrong. Please try again.";
}

export function sendApi<T>(method: "POST" | "PUT" | "DELETE", path: string, body?: object) {
  return callApi<T>(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
  });
}

export async function callApi<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new ApiError(0, "We couldn't reach the shop. Check your connection and try again.");
  }
  // A proxy error is plain text, not JSON.
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, messageFrom(response.status, body));
  return body as T;
}
