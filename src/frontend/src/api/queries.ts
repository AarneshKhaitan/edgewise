import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { ApiError, apiGet } from "./client";
import type {
  DiscrepancyDetail,
  DiscrepancyPage,
  FeedsHealth,
  Me,
  SessionDetail,
  SessionPage,
} from "./types";

export interface FeedFilters {
  event?: string;
  market?: string;
}

/**
 * The retry policy, installed on the QueryClient in main.tsx (tests install none, so a failing
 * request shows its error state at once). Retry transient failures only. A 4xx is an answer, not a glitch, and retrying it hides it. */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false;
  if (error instanceof ApiError && error.status === 501) return false;
  return failureCount < 2;
}

const POLL_MS = 15_000;

export const useMe = () =>
  useQuery({ queryKey: ["me"], queryFn: () => apiGet<Me>("/api/me") });

export const useFeed = (filters: FeedFilters) =>
  useInfiniteQuery({
    queryKey: ["feed", filters],
    queryFn: ({ pageParam }) =>
      apiGet<DiscrepancyPage>("/api/discrepancies", { ...filters, cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    refetchInterval: POLL_MS, // the feed is polled; in-flight explanations show as themselves
  });

export const useDiscrepancy = (id: string) =>
  useQuery({
    queryKey: ["discrepancy", id],
    queryFn: () => apiGet<DiscrepancyDetail>(`/api/discrepancies/${encodeURIComponent(id)}`),
    // An explanation still in flight is re-read until it lands.
    refetchInterval: (query) =>
      ["queued", "running"].includes(query.state.data?.explanation_state ?? "") ? 5_000 : false,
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
