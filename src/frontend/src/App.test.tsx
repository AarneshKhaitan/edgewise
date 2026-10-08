import { render, screen } from "@testing-library/react";
import { HealthView } from "./HealthView";
import health from "@fixtures/health.ok.json";
import readyOk from "@fixtures/ready.ok.json";
import readyDegraded from "@fixtures/ready.degraded.json";
import type { Health, Ready } from "./api/health";

// Check 11: the health view renders from the published fixtures. No API is involved.
describe("health view from contract fixtures", () => {
  it("renders the ok state", () => {
    render(<HealthView health={health as Health} ready={readyOk as Ready} />);
    expect(screen.getByRole("status")).toHaveAttribute("data-status", "ok");
    expect(screen.getByText(/All systems operational/)).toBeInTheDocument();
    expect(screen.getByText(/redis \(optional\): up/)).toBeInTheDocument();
  });

  it("renders the degraded state when the optional dependency is down", () => {
    render(<HealthView health={health as Health} ready={readyDegraded as Ready} />);
    expect(screen.getByRole("status")).toHaveAttribute("data-status", "degraded");
    expect(screen.getByText(/redis \(optional\): down/)).toBeInTheDocument();
    expect(screen.getByText(/postgres \(required\): up/)).toBeInTheDocument();
  });
});
