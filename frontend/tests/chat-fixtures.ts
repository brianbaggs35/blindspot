import { vi } from "vitest";
import type { Done } from "../src/chat";

export type Scripted = [string, unknown];

/** A server-sent-events body made of these events, cut into pieces of `size` characters so the
 * reader meets events split across reads. */
export function sse(events: Scripted[], size = 7): Response {
  const text = events
    .map(([name, data]) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)
    .join("");
  const bytes = new TextEncoder().encode(text);
  let at = 0;
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (at >= bytes.length) {
        controller.close();
        return;
      }
      controller.enqueue(bytes.slice(at, at + size));
      at += size;
    },
  });
  return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

export const done: Done = {
  text: "One finding is open [F-1].",
  citations: [{ id: "F-1", label: "F-1 Missing HSTS", href: "/pentests/p1/findings/f1" }],
  action: null,
  tokens: 42,
  truncated: false,
};

export const offer = {
  kind: "pause_mission",
  label: "Pause Mission 1",
  reason: "You asked to pause it.",
  method: "POST" as const,
  path: "/api/pentests/p1/missions/m1/pause",
  body: {},
};

/** Replaces fetch: the chat call gets this answer, anything else is a failure. */
export function chatFetch(
  answer: (signal: AbortSignal | null | undefined) => Response | Promise<Response>,
  others: Record<string, Response> = {},
) {
  const calls: { path: string; body: unknown }[] = [];
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const path = input as string;
    const body = typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : undefined;
    calls.push({ path, body });
    if (path === "/api/chat") return Promise.resolve(answer(init?.signal));
    const other = others[`${init?.method ?? "GET"} ${path}`];
    return other === undefined
      ? Promise.reject(new Error(`no mock for ${path}`))
      : Promise.resolve(other);
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}
