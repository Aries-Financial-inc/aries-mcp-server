// Mirrors `_validate_client_id` in internal/transport/mcp/middleware.py.
// The server stays the source of truth; this is only to avoid a round trip.
const PATTERN = /^[a-zA-Z0-9_\-.]+$/;
const MIN_LENGTH = 3;
const MAX_LENGTH = 256;

/** The query param the middleware reads the entered client ID from. */
export const CLIENT_ID_PARAM = "_aries_cid";

export function validateClientId(value: string): string | null {
  if (!value) {
    return "Client ID is required.";
  }
  if (value.length < MIN_LENGTH) {
    return "Client ID must be at least 3 characters.";
  }
  if (value.length > MAX_LENGTH) {
    return `Client ID must be at most ${MAX_LENGTH} characters.`;
  }
  if (!PATTERN.test(value)) {
    return (
      "Client ID contains invalid characters. " +
      "Only letters, numbers, hyphens (-), underscores (_), and dots (.) are allowed."
    );
  }
  return null;
}

/**
 * Re-send every OAuth param we were called with, plus the entered client ID.
 * Order and duplicates are preserved; any inbound `_aries_cid` is replaced.
 */
export function buildAuthorizeUrl(search: string, clientId: string): string {
  const params = new URLSearchParams(search);
  params.delete(CLIENT_ID_PARAM);
  params.append(CLIENT_ID_PARAM, clientId);
  return `/authorize?${params.toString()}`;
}
