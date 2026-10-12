/** Path prefixes the API client calls.
 *
 * Shared by the client and the Vite dev-server proxy so the two cannot disagree: a path the
 * client calls but the proxy does not forward becomes a cross-origin request, which CORS blocks
 * and which surfaces in the UI as what looks like a backend fault.
 */
export const PROXIED = ["/api", "/health", "/ready"] as const;
