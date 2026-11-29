import { defineStore } from "pinia";
import { ref } from "vue";
import { api, describe, openStream } from "../api/client";
import { MAX_TURN, eventsOf, historyOf, type ChatEvent, type ChatMessage } from "../chat";

function blank(id: number, role: ChatMessage["role"], text: string): ChatMessage {
  return {
    id,
    role,
    text,
    state: role === "user" ? "done" : "streaming",
    citations: [],
    action: null,
    actionState: "offered",
    note: "",
    truncated: false,
  };
}

// The chat panel's conversation. It is kept in the page only: a conversation is not stored by the
// server, so closing the page ends it.
export const useChatStore = defineStore("chat", () => {
  const open = ref(false);
  const messages = ref<ChatMessage[]>([]);
  const busy = ref(false);
  const pentestId = ref<string | null>(null);
  let counter = 0;
  let generation = 0;
  let controller: AbortController | undefined;

  function toggle(): void {
    open.value = !open.value;
  }

  function clear(): void {
    controller?.abort();
    generation += 1;
    messages.value = [];
    busy.value = false;
  }

  /** The conversation belongs to one pentest; another one starts a new conversation. */
  function scope(id: string | null): void {
    if (id === pentestId.value) return;
    pentestId.value = id;
    clear();
  }

  /** What one event of the answer changes in the message that shows it. */
  function apply(shown: ChatMessage, event: ChatEvent): void {
    if (event.name === "delta") {
      shown.text += event.text;
    } else if (event.name === "done") {
      Object.assign(shown, {
        text: event.done.text,
        citations: event.done.citations,
        action: event.done.action,
        truncated: event.done.truncated,
        state: "done",
      });
    } else {
      shown.state = "failed";
      shown.note = event.message;
    }
  }

  function stop(): void {
    controller?.abort();
  }

  async function ask(question: string): Promise<void> {
    const text = question.trim();
    if (busy.value || text === "" || text.length > MAX_TURN) return;
    const mine = ++generation;
    const history = historyOf(messages.value);
    messages.value.push(blank(++counter, "user", text));
    const answer = blank(++counter, "assistant", "");
    messages.value.push(answer);
    // The pushed message is reactive; work on that one so changes are seen.
    const shown = messages.value.at(-1) as ChatMessage;
    busy.value = true;
    controller = new AbortController();
    try {
      const stream = await openStream(
        "/api/chat",
        {
          pentest_id: pentestId.value,
          messages: [...history, { role: "user", content: text }],
        },
        controller.signal,
      );
      for await (const event of eventsOf(stream)) {
        if (mine !== generation) return;
        apply(shown, event);
      }
      if (shown.state === "streaming") {
        shown.state = "failed";
        shown.note = "The answer ended before it was complete.";
      }
    } catch (error) {
      if (mine !== generation) return;
      if (error instanceof DOMException && error.name === "AbortError") {
        shown.state = "stopped";
      } else {
        shown.state = "failed";
        shown.note = describe(error);
      }
    } finally {
      if (mine === generation) busy.value = false;
    }
  }

  /** Do what an answer offered, after the person confirmed: the same request their own button sends. */
  async function confirm(message: ChatMessage): Promise<void> {
    const action = message.action;
    if (action === null || message.actionState !== "offered") return;
    message.actionState = "running";
    try {
      await api(action.method, action.path, action.body);
      message.actionState = "done";
      message.note = "Done.";
    } catch (error) {
      message.actionState = "failed";
      message.note = describe(error);
    }
  }

  function dismiss(message: ChatMessage): void {
    if (message.actionState === "offered") message.actionState = "dismissed";
  }

  return { open, messages, busy, pentestId, toggle, clear, scope, stop, ask, confirm, dismiss };
});
