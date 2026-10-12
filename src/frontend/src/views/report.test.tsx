import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import detail from "@fixtures/discrepancy.detail.json";
import { fail, mockApi, ok, renderAt } from "../test/harness";

const at = (id: string) => `/api/discrepancies/${id}`;

describe("report (UC2)", () => {
  it("renders prices, divergence, threshold provenance and no fabricated explanation", async () => {
    mockApi({ [at("d-1006")]: ok(detail) });
    renderAt("/d/d-1006");

    const prices = await screen.findByRole("table", { name: "Compared prices" });
    expect(within(prices).getByText("venue-a")).toBeInTheDocument();
    expect(within(prices).getByText("62.0%")).toBeInTheDocument();
    expect(screen.getByText("Divergence: 7.0 pts")).toBeInTheDocument();

    expect(screen.getByText("Experimental screening")).toBeInTheDocument();
    expect(screen.getByText(/Threshold: synthetic-wave2-v1/)).toBeInTheDocument();
    expect(screen.getByText(/Explanation not requested/)).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Evidence" })).toBeNull();
  });

  it("shows the episode, its revision and the live mode (B18)", async () => {
    mockApi({ [at("d-1006")]: ok(detail) });
    renderAt("/d/d-1006");
    const episode = await screen.findByTestId("episode");
    expect(episode).toHaveTextContent("Episode e-11 open");
    expect(episode).toHaveTextContent("revision 1 of 1");
    expect(episode).toHaveTextContent("Live");
  });

  it("still shows price data when explanations are not requested", async () => {
    mockApi({ [at("d-1006")]: ok(detail) });
    renderAt("/d/d-1006");
    expect(await screen.findByRole("table", { name: "Compared prices" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("renders not found as a state with a way back", async () => {
    mockApi({ [at("nope")]: fail(404) });
    renderAt("/d/nope");
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
    expect(screen.getByRole("link", { name: "← Feed" })).toHaveAttribute("href", "/");
  });

  it("renders 403 as an access state", async () => {
    mockApi({ [at("d-1006")]: fail(403) });
    renderAt("/d/d-1006");
    expect(await screen.findByRole("alert")).toHaveTextContent("You do not have access");
  });
});
