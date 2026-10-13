import { createContext, useContext, type ReactNode } from "react";
import { useMe } from "../api/queries";
import type { Me } from "../api/types";
import { ErrorState, LoadingState } from "../components/ErrorState";

const MeContext = createContext<Me | null>(null);

/** The signed-in analyst, as the server sees it. Privilege is never decided on the client. */
export function useCurrentUser(): Me {
  const me = useContext(MeContext);
  if (!me) throw new Error("useCurrentUser outside an authenticated session");
  return me;
}

/** The frame for screens shown before there is a session: no navigation, nothing to browse. */
function GateFrame({ children }: { children: ReactNode }) {
  return (
    <div className="gate">
      <div className="gate-panel">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">EDGEWISE</span>
        </div>
        {children}
        <p className="muted gate-foot">Research and analytics only.</p>
      </div>
    </div>
  );
}

/**
 * The auth boundary (Wave 1 record 2.4 and 9.4). GET /api/me is the source of identity and has
 * three outcomes, none of them an error: a provisioned analyst, a provisioned privileged analyst,
 * and `pending` -- a valid token whose profile does not exist or is not usable yet, which is shown
 * as its own view and is denied protected data rather than retried (PROC-04, SEC-08).
 *
 * Sign-in itself (Clerk) is a later phase; a 401 is shown as a state, with no sign-in form.
 */
export function AuthGate({ children }: { children: ReactNode }) {
  const me = useMe();

  if (me.isPending)
    return (
      <GateFrame>
        <LoadingState what="your session" />
      </GateFrame>
    );
  if (me.isError)
    return (
      <GateFrame>
        <ErrorState error={me.error} onRetry={() => void me.refetch()} />
      </GateFrame>
    );
  if (me.data.state === "pending") return <PendingView />;
  return <MeContext.Provider value={me.data}>{children}</MeContext.Provider>;
}

export function PendingView() {
  return (
    <GateFrame>
      <section role="status" className="state state-pending" data-testid="pending">
        <h1>Your account is awaiting access</h1>
        <p>
          You are signed in, but your analyst profile has not been set up or approved yet. Until it
          is, no data can be shown. Contact an administrator; there is nothing to retry.
        </p>
      </section>
    </GateFrame>
  );
}

/** For views only a privileged analyst may see. The server decides; this only reflects it. */
export function PrivilegeRequired({ children }: { children: ReactNode }) {
  const me = useCurrentUser();
  if (!me.privileged) {
    return (
      <section role="alert" className="state state-error" data-testid="privilege-required">
        <h2>Administrator access required</h2>
        <p>Your account is not permitted to view this page.</p>
      </section>
    );
  }
  return <>{children}</>;
}
