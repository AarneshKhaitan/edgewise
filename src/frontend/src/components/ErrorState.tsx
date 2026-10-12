import { ApiError } from "../api/client";

/**
 * Every failure is a state the user can read, chosen by status and machine code. 401 and 403 are
 * first-class: 403 never says whether the thing exists (SEC-03).
 */
export function ErrorState({ error }: { error: unknown }) {
  const e = error instanceof ApiError ? error : new ApiError(0, "unexpected", "Something went wrong.");

  let title: string;
  let detail: string;
  switch (true) {
    case e.status === 401:
      title = "Sign in required";
      detail = "Your session is missing or has expired. Sign in to continue.";
      break;
    case e.status === 403:
      title = "You do not have access";
      detail = "Your account is not permitted to view this.";
      break;
    case e.status === 404:
      title = "Not found";
      detail = "There is nothing at this address.";
      break;
    case e.status === 422:
      title = "That request was not valid";
      detail = "Check the filters and try again.";
      break;
    case e.status === 501:
      title = "Not available yet";
      detail = "The server has not been configured for this, or the feature is not built yet.";
      break;
    case e.status === 503:
      title = "A service is unavailable";
      detail = "A system this page depends on is not responding. Try again shortly.";
      break;
    case e.code === "network":
      title = "Cannot reach the API";
      detail = "Check that the server is running and reachable.";
      break;
    default:
      title = "Something went wrong";
      detail = "The request failed unexpectedly.";
  }
  return (
    <section role="alert" className="state state-error" data-status={e.status} data-code={e.code}>
      <h2>{title}</h2>
      <p>{detail}</p>
      {e.requestId && <p className="muted">Reference: {e.requestId}</p>}
    </section>
  );
}

export function LoadingState({ what }: { what: string }) {
  return (
    <p role="status" className="state state-loading">
      Loading {what}…
    </p>
  );
}

export function EmptyState({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <section className="state state-empty" data-testid="empty">
      <h2>{title}</h2>
      {children && <p>{children}</p>}
    </section>
  );
}
