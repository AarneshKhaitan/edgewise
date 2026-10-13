import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { IN_FLIGHT_POLL_SECONDS, POLL_SECONDS } from "../lib/dataSource";
import { ApiError, apiGet, apiPost } from "./client";
import { fetchHealth, fetchReady } from "./health";
import type {
  Analytics,
  BacktestDetail,
  BacktestPage,
  BacktestRequest,
  BacktestState,
  BacktestSummary,
  CaptureRequest,
  CaptureRequestCreate,
  CaptureRequestList,
  CaptureRequestState,
  EvalDataset,
  EvalDatasetCreate,
  EvalDatasetDetail,
  EvalDatasetPage,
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

/** `poll` while a capture session is open, so its row appears and moves without a reload. */
export const useSessions = (poll = false) =>
  useInfiniteQuery({
    queryKey: ["sessions"],
    queryFn: ({ pageParam }) => apiGet<SessionPage>("/api/sessions", { cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    refetchInterval: poll ? IN_FLIGHT_POLL_SECONDS * 1000 : false,
  });

export const useSession = (id: string) =>
  useQuery({
    queryKey: ["session", id],
    queryFn: () => apiGet<SessionDetail>(`/api/sessions/${encodeURIComponent(id)}`),
    refetchInterval: (query) =>
      query.state.data && !["sealed", "failed"].includes(query.state.data.session.state)
        ? IN_FLIGHT_POLL_SECONDS * 1000
        : false,
  });

// --- capture sessions requested from the dashboard (revision 2.14 row 5) ---------------------------

/** Requests the capture worker has yet to finish. */
export const CAPTURE_OPEN: ReadonlySet<CaptureRequestState> = new Set(["requested", "running"]);

export const useCaptureRequests = () =>
  useQuery({
    queryKey: ["capture-requests"],
    queryFn: () => apiGet<CaptureRequestList>("/api/capture-requests"),
    refetchInterval: (query) =>
      query.state.data?.items.some((r) => CAPTURE_OPEN.has(r.state)) ? IN_FLIGHT_POLL_SECONDS * 1000 : POLL_MS,
  });

export function useRequestCapture() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: CaptureRequestCreate) => apiPost<CaptureRequest>("/api/capture-requests", body),
    onSuccess: () => client.invalidateQueries({ queryKey: ["capture-requests"] }),
  });
}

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

// --- evaluation (Wave 4 MR-C; revision 2.14 puts it on the dashboard) ---------------------------------

/** Runs that will move on their own: the controlled worker picks them up, so keep asking. */
export const RUN_IN_FLIGHT: ReadonlySet<BacktestState> = new Set(["queued", "running"]);

export const useBacktests = () =>
  useInfiniteQuery({
    queryKey: ["backtests"],
    queryFn: ({ pageParam }) => apiGet<BacktestPage>("/api/backtests", { cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    refetchInterval: (query) =>
      query.state.data?.pages.some((p) => p.items.some((r) => RUN_IN_FLIGHT.has(r.state)))
        ? IN_FLIGHT_POLL_SECONDS * 1000
        : POLL_MS,
  });

export const useBacktest = (id: string) =>
  useQuery({
    queryKey: ["backtest", id],
    queryFn: () => apiGet<BacktestDetail>(`/api/backtests/${encodeURIComponent(id)}`),
    refetchInterval: (query) =>
      query.state.data && RUN_IN_FLIGHT.has(query.state.data.backtest.state)
        ? IN_FLIGHT_POLL_SECONDS * 1000
        : false,
  });

export const useAnalytics = () =>
  useQuery({
    queryKey: ["analytics"],
    queryFn: () => apiGet<Analytics>("/api/analytics"),
    refetchInterval: POLL_MS,
  });

export const useDatasets = () =>
  useInfiniteQuery({
    queryKey: ["datasets"],
    queryFn: ({ pageParam }) => apiGet<EvalDatasetPage>("/api/eval-datasets", { cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });

export const useDataset = (id: string) =>
  useQuery({
    queryKey: ["dataset", id],
    queryFn: () => apiGet<EvalDatasetDetail>(`/api/eval-datasets/${encodeURIComponent(id)}`),
  });

export function useCreateDataset() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: EvalDatasetCreate) => apiPost<EvalDataset>("/api/eval-datasets", body),
    onSuccess: () => client.invalidateQueries({ queryKey: ["datasets"] }),
  });
}

export function useFreezeDataset(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (expectedCaseCount: number) =>
      apiPost<EvalDataset>(`/api/eval-datasets/${encodeURIComponent(id)}/freeze`, {
        confirm: true,
        expected_case_count: expectedCaseCount,
      }),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: ["datasets"] }),
        client.invalidateQueries({ queryKey: ["dataset", id] }),
      ]),
  });
}

export function useStartBacktest() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: BacktestRequest) => apiPost<BacktestSummary>("/api/backtests", body),
    onSuccess: () => client.invalidateQueries({ queryKey: ["backtests"] }),
  });
}
