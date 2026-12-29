import { connection } from "next/server";

import { CheckoutView } from "@/components/checkout-view";
import { isOn } from "@/lib/flags";

export default async function CheckoutPage() {
  // Render on each request, never at build time.
  await connection();
  let minWidth: number;
  if (await isOn("B002")) {
    minWidth = 400;
  } else {
    minWidth = 0;
  }
  return <CheckoutView minWidth={minWidth} />;
}
