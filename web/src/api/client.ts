import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { components } from "./schema";

export type Schemas = components["schemas"];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export async function request<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const answer = await response.json().catch(() => null);
    const detail = answer?.detail;
    throw new ApiError(
      response.status,
      typeof detail === "string"
        ? detail
        : response.status === 422
          ? "Something in the form is missing or too long."
          : "The server didn't answer as expected. Try again in a moment.",
    );
  }
  return response.json();
}

/** Read an address, and read it again every `every` milliseconds while the page is open. */
export function useApi<T>(path: string, every?: number) {
  return useQuery<T, ApiError>({
    queryKey: [path],
    queryFn: () => request<T>("GET", path),
    refetchInterval: every ?? false,
    retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 2,
    placeholderData: (previous) => previous,
  });
}

/**
 * Send something, then read everything on the page again. `after` runs before that, so it also works when the
 * new data removes the component that sent it.
 */
export function useSend<Body = void, Answer = unknown>(
  path: string | ((body: Body) => string),
  after?: (answer: Answer) => void,
) {
  const client = useQueryClient();
  return useMutation<Answer, ApiError, Body>({
    mutationFn: (body) =>
      request<Answer>("POST", typeof path === "string" ? path : path(body), body === undefined ? {} : body),
    onSuccess: (answer) => {
      after?.(answer);
      return client.invalidateQueries();
    },
  });
}

export const useMe = () => useApi<Schemas["PersonOut"]>("/me");
