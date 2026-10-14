import type { ReactNode } from "react";
import { ApiError } from "../api/client";
import { FIXTURE_API } from "../lib/dataSource";
import { Alert, AlertDescription, AlertTitle } from "./ui/alert";
import { Button } from "./ui/button";

interface Described {
  title: string;
  detail: string;
  /** Shown only in development: what to change locally. Never shown in a build. */
  devHint?: string;
  /** Whether trying again could help. A 4xx is an answer; retrying it hides it. */
  retryable: boolean;
  /** Show the server's message (fixed text, never a host or driver detail) as the specifics. */
  showMessage?: boolean;
}

const START_API = FIXTURE_API
  ? "The fixture API is answering; pick another scenario in the panel."
  : "Start the API from src/backend with `python -m app.workers.api`, or run the dashboard alone with `npm run dev:fixtures`.";

/** Copy per status and machine code. Clients switch on `code`, never on the prose (Record 2.3). */
export function describeError(error: unknown): Described & { e: ApiError } {
  const e = error instanceof ApiError ? error : new ApiError(0, "unexpected", "Something went wrong.");
  const d = ((): Described => {
    switch (true) {
      case e.status === 401:
        return {
          title: "Sign in required",
          detail: "Your session is missing or has expired. Sign in to continue.",
          devHint:
            "Sign-in is not built yet (Clerk arrives later). Run the API with EDGEWISE_AUTH_MODE=disabled to work locally.",
          retryable: false,
        };
      case e.status === 403:
        // SEC-03: nothing here may hint at whether the thing asked for is real.
        return {
          title: "You do not have access",
          detail: "Your account is not permitted to view this.",
          devHint: "In development, EDGEWISE_DEV_IDENTITY chooses who you are: analyst, privileged or pending.",
          retryable: false,
        };
      case e.status === 404:
        return { title: "Not found", detail: "There is nothing at this address.", retryable: false };
      case e.code === "invalid_cursor":
        return {
          title: "The list changed since it was loaded",
          detail: "The page position no longer matches this list. Reload it from the newest entry.",
          retryable: true,
        };
      case e.code === "unknown_filter":
        return { title: "That filter is not supported", detail: "Remove it and try again.", retryable: false, showMessage: true };
      case e.code === "limit_too_large":
        return { title: "Too many rows requested", detail: "Ask for 200 rows or fewer.", retryable: false, showMessage: true };
      case e.status === 422:
        return { title: "That request was not valid", detail: "Check the filters and try again.", retryable: false, showMessage: true };
      case e.status === 501:
        return {
          title: "Not available yet",
          detail: "The server has not been configured for this, or the feature is not built yet.",
          devHint:
            "With EDGEWISE_AUTH_MODE=required and no verifier, every /api route answers 501. Set EDGEWISE_AUTH_MODE=disabled in src/backend/.env (development only).",
          retryable: false,
        };
      case e.status === 503:
        return {
          title: "A service is unavailable",
          detail: "A system this page depends on is not responding. Try again shortly.",
          retryable: true,
        };
      case e.code === "network":
        return {
          title: "Cannot reach the API",
          detail: "Check that the server is running and reachable.",
          devHint: START_API,
          retryable: true,
        };
      default:
        return { title: "Something went wrong", detail: "The request failed unexpectedly.", retryable: true };
    }
  })();
  return { ...d, e };
}

/**
 * Every failure is a state the user can read, chosen by status and machine code. 401 and 403 are
 * first-class: 403 never says whether the thing exists (SEC-03).
 */
export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { e, title, detail, devHint, retryable, showMessage } = describeError(error);
  return (
    <Alert className="state state-error" data-status={e.status} data-code={e.code}>
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>{detail}</AlertDescription>
      {showMessage && e.message && <p className="state-specifics">{e.message}</p>}
      {import.meta.env.DEV && devHint && <p className="dev-hint">{devHint}</p>}
      <div className="state-footer">
        {retryable && onRetry && (
          <Button type="button" onClick={onRetry}>
            {e.code === "invalid_cursor" ? "Reload from the newest" : "Try again"}
          </Button>
        )}
        {e.requestId && <span className="muted">Reference: {e.requestId}</span>}
      </div>
    </Alert>
  );
}

/**
 * A refresh failed while earlier data is still on screen. The data is kept, and labelled as no
 * longer current, rather than replaced by an error or silently presented as fresh (BR-08).
 */
export function StaleNotice({
  error,
  updatedAt,
  onRetry,
}: {
  error: unknown;
  updatedAt: string;
  onRetry?: () => void;
}) {
  const { e, title } = describeError(error);
  return (
    <Alert className="stale-notice border-[var(--caution-rule)] bg-[var(--caution-bg)] text-[var(--caution-ink)] flex-row flex-wrap items-center justify-between" data-testid="stale" data-code={e.code}>
      <p>
        <strong>Showing data from {updatedAt}.</strong> The latest refresh failed ({title.toLowerCase()}), so
        this may no longer be current.
      </p>
      {onRetry && (
        <Button type="button" variant="outline" size="sm" onClick={onRetry}>
          {e.code === "invalid_cursor" ? "Reload from the newest" : "Try again"}
        </Button>
      )}
    </Alert>
  );
}

export function LoadingState({ what }: { what: string }) {
  return (
    <p role="status" className="state state-loading">
      <span className="spinner" aria-hidden="true" />
      Loading {what}…
    </p>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <section className="state state-empty" data-testid="empty">
      <h2>{title}</h2>
      {children && <p>{children}</p>}
    </section>
  );
}
