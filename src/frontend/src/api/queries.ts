import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { IN_FLIGHT_POLL_SECONDS, POLL_SECONDS } from "../lib/dataSource";
import { ApiError, apiGet } from "./client";
import { fetchHealth, fetchReady } from "./health";
import type {
  DiscrepancyDetail,
  DiscrepancyPage,
  ExplanationState,
  FeedsHealth,
  Me,
  SessionDetail,
  SessionPage,
} from "./types";

/** The feed's query parameters, exactly as the contract names them. `from`/`to` are RFC 3339. */
export interface FeedFilters {
  event?: string;
  market?: string;
  from?: string;
  to?: string;
}

/**
 * The retry policy, installed on the QueryClient in main.tsx (tests install none, so a failing
 * request shows its error state at once). Retry transient failures only. A 4xx is an answer, not a glitch, and retrying it hides it. */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false;
  if (error instanceof ApiError && error.status === 501) return false;
  return failureCount < 2;
}

const POLL_MS = POLL_SECONDS * 1000;

/** Explanation states that will change on their own, so the report keeps asking. */
export const IN_FLIGHT: ReadonlySet<ExplanationState> = new Set(["queued", "running"]);

export const useMe = () =>
  useQuery({ queryKey: ["me"], queryFn: () => apiGet<Me>("/api/me") });

export const useFeed = (filters: FeedFilters) =>
  useInfiniteQuery({
    queryKey: ["feed", filters],
    queryFn: ({ pageParam }) =>
      apiGet<DiscrepancyPage>("/api/discrepancies", { ...filters, cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    refetchInterval: POLL_MS,
  });

export const useDiscrepancy = (id: string) =>
  useQuery({
    queryKey: ["discrepancy", id],
    queryFn: () => apiGet<DiscrepancyDetail>(`/api/discrepancies/${encodeURIComponent(id)}`),
    // A queued or running explanation is about to change: keep asking until it settles, so a
    // committed result (or a failure) appears without a reload. Settled states are not polled.
    refetchInterval: (query) =>
      query.state.data && IN_FLIGHT.has(query.state.data.explanation_state)
        ? IN_FLIGHT_POLL_SECONDS * 1000
        : false,
  });

export const useFeedHealth = () =>
  useQuery({
    queryKey: ["feed-health"],
    queryFn: () => apiGet<FeedsHealth>("/api/feeds/health"),
    refetchInterval: POLL_MS,
  });

export const useSessions = () =>
  useInfiniteQuery({
    queryKey: ["sessions"],
    queryFn: ({ pageParam }) => apiGet<SessionPage>("/api/sessions", { cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });

export const useSession = (id: string) =>
  useQuery({
    queryKey: ["session", id],
    queryFn: () => apiGet<SessionDetail>(`/api/sessions/${encodeURIComponent(id)}`),
  });

/** /health and /ready: unauthenticated liveness and readiness of the API process itself. */
export const useApiStatus = () =>
  useQuery({
    queryKey: ["api-status"],
    queryFn: async () => {
      const [health, ready] = await Promise.all([fetchHealth(), fetchReady()]);
      return { health, ready };
    },
    refetchInterval: POLL_MS,
  });
