/**
 * Server-side AI service URL and service-to-service auth helpers.
 *
 * Accepts either AI_SERVICE_URL (canonical) or BACKEND_URL (common PaaS alias)
 * and strips trailing slashes so paths never become `//ask`.
 */
export function getAiServiceUrl(): string {
  const raw = process.env.AI_SERVICE_URL || process.env.BACKEND_URL || "http://localhost:8000";
  return raw.trim().replace(/\/+$/, "");
}

export function aiServiceHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const headers: Record<string, string> = { ...extra };
  const secret = process.env.INTERNAL_API_KEY?.trim();
  if (secret) {
    headers.Authorization = `Bearer ${secret}`;
  }
  return headers;
}
