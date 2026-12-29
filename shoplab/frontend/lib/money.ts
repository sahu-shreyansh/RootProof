const whole = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 0,
});
const exact = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });

/** Format an integer number of paise as rupees. Paise are shown only when there are any. */
export function formatPaise(paise: number): string {
  return (paise % 100 === 0 ? whole : exact).format(paise / 100);
}
