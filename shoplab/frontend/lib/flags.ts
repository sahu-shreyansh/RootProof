// Reads configuration switches from the server side of the frontend. Never import it from a
// client component: the browser must not learn of them.

/** A switch could not be read. The message names none, because it reaches the logs. */
export class ConfigUnavailable extends Error {}

const FLAGS_URL = process.env.FLAGS_URL || "http://localhost:8002";

export async function isOn(id: string): Promise<boolean> {
  let enabled: unknown;
  try {
    const response = await fetch(`${FLAGS_URL}/flags/${id}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(2_000),
    });
    if (response.ok) enabled = (await response.json()).enabled;
  } catch {
    enabled = undefined;
  }
  // Thrown outside the catch, with no cause: the original error names the address.
  if (typeof enabled !== "boolean") throw new ConfigUnavailable("configuration service unavailable");
  return enabled;
}
