/** Where to go after signing in. Only paths on this site, so a link can't send people away. */
export function safeNextPath(next: string | null): string {
  const base = "http://shop.invalid";
  if (!next?.startsWith("/") || !URL.canParse(next, base)) return "/";
  const url = new URL(next, base);
  return url.origin === base ? url.pathname + url.search : "/";
}
