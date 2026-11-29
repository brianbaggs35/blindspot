// The chat: what it sends, how an answer arrives and what the page keeps of a conversation.
// An answer is server-sent events (see backend/app/chat/service.py): `delta` with new text, then
// `done` with the checked answer, or `error`.

export const MAX_TURN = 4000;
const MAX_TURNS = 19; // the API takes 20, and the new question is one of them
const MAX_HISTORY_CHARS = 12_000;

export interface Citation {
  id: string;
  label: string;
  href: string;
}

export interface ActionOffer {
  kind: string;
  label: string;
  reason: string;
  method: "POST";
  path: string;
  body: Record<string, unknown>;
}

export interface Done {
  text: string;
  citations: Citation[];
  action: ActionOffer | null;
  tokens: number;
  truncated: boolean;
}

export type ChatEvent =
  | { name: "delta"; text: string }
  | { name: "done"; done: Done }
  | { name: "error"; message: string };

export type ActionState = "offered" | "running" | "done" | "failed" | "dismissed";

export interface ChatMessage {
  id: number;
  role: "user" | "assistant";
  text: string;
  state: "streaming" | "done" | "stopped" | "failed";
  citations: Citation[];
  action: ActionOffer | null;
  actionState: ActionState;
  /** What came of the action, or what went wrong. */
  note: string;
  truncated: boolean;
}

/** One server-sent event as the page understands it, or nothing for a block it does not know. */
export function parseBlock(block: string): ChatEvent | null {
  const lines = block.split("\n");
  const name = lines.find((line) => line.startsWith("event: "))?.slice("event: ".length);
  const data = lines.find((line) => line.startsWith("data: "))?.slice("data: ".length);
  if (name === undefined || data === undefined) return null;
  let body: unknown;
  try {
    body = JSON.parse(data);
  } catch {
    return null;
  }
  if (typeof body !== "object" || body === null) return null;
  const fields = body as Record<string, unknown>;
  if (name === "delta" && typeof fields["text"] === "string") {
    return { name, text: fields["text"] };
  }
  if (name === "done" && typeof fields["text"] === "string") {
    return { name, done: body as Done };
  }
  if (name === "error") {
    const message = fields["message"];
    return { name, message: typeof message === "string" ? message : "The model did not answer." };
  }
  return null;
}

/** The events of a stream, whole blocks only: a block can arrive split across reads. */
export async function* eventsOf(stream: ReadableStream<Uint8Array>): AsyncGenerator<ChatEvent> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let pending = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      pending += decoder.decode(value, { stream: true });
      const cut = pending.lastIndexOf("\n\n");
      if (cut < 0) continue;
      const whole = pending.slice(0, cut);
      pending = pending.slice(cut + 2);
      for (const block of whole.split("\n\n")) {
        const found = parseBlock(block);
        if (found !== null) yield found;
      }
    }
    const last = parseBlock(pending + decoder.decode());
    if (last !== null) yield last;
  } finally {
    reader.releaseLock();
  }
}

/** The conversation to send: the turns that made an answer, newest last, within what the API takes. */
export function historyOf(
  messages: ChatMessage[],
): { role: "user" | "assistant"; content: string }[] {
  const turns: { role: "user" | "assistant"; content: string }[] = [];
  let used = 0;
  for (const one of messages.toReversed()) {
    const content = one.text.slice(0, MAX_TURN);
    if (content === "" || one.state === "failed") continue;
    if (turns.length >= MAX_TURNS || used + content.length > MAX_HISTORY_CHARS) break;
    turns.unshift({ role: one.role, content });
    used += content.length;
  }
  while (turns[0]?.role === "assistant") turns.shift();
  return turns;
}

const MARKER = /\[([PFRM]-\d{1,6})\]/g;

export interface Piece {
  text: string;
  citation: Citation | null;
}

/** An answer cut into plain text and the places it cites a row; only rows the server confirmed are links. */
export function piecesOf(text: string, citations: Citation[]): Piece[] {
  const pieces: Piece[] = [];
  let from = 0;
  for (const found of text.matchAll(MARKER)) {
    const citation = citations.find((one) => one.id === found[1]) ?? null;
    if (citation === null) continue;
    if (found.index > from) pieces.push({ text: text.slice(from, found.index), citation: null });
    pieces.push({ text: found[0], citation });
    from = found.index + found[0].length;
  }
  if (from < text.length) pieces.push({ text: text.slice(from), citation: null });
  return pieces;
}
