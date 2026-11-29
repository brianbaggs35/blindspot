import { flushPromises } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  eventsOf,
  historyOf,
  parseBlock,
  piecesOf,
  type ChatEvent,
  type ChatMessage,
} from "../src/chat";
import { useChatStore } from "../src/stores/chat";
import { chatFetch, done, offer, sse } from "./chat-fixtures";

function message(role: "user" | "assistant", text: string, state: ChatMessage["state"] = "done") {
  return {
    id: 1,
    role,
    text,
    state,
    citations: [],
    action: null,
    actionState: "offered",
    note: "",
    truncated: false,
  } satisfies ChatMessage;
}

async function all(response: Response): Promise<ChatEvent[]> {
  const found: ChatEvent[] = [];
  for await (const one of eventsOf(response.body as ReadableStream<Uint8Array>)) found.push(one);
  return found;
}

describe("reading events", () => {
  it("understands each kind of event", () => {
    expect(parseBlock('event: delta\ndata: {"text":"hi"}')).toEqual({ name: "delta", text: "hi" });
    expect(parseBlock(`event: done\ndata: ${JSON.stringify(done)}`)).toEqual({
      name: "done",
      done,
    });
    expect(parseBlock('event: error\ndata: {"message":"No."}')).toEqual({
      name: "error",
      message: "No.",
    });
    expect(parseBlock('event: error\ndata: {"code":"x"}')).toEqual({
      name: "error",
      message: "The model did not answer.",
    });
  });

  it("skips a block it does not understand between two it does", async () => {
    const response = new Response(
      'event: delta\ndata: {"text":"a"}\n\n: keep-alive\n\nevent: delta\ndata: {"text":"b"}\n\n',
    );
    expect(await all(response)).toEqual([
      { name: "delta", text: "a" },
      { name: "delta", text: "b" },
    ]);
  });

  it("leaves out what it does not understand", () => {
    expect(parseBlock("")).toBeNull();
    expect(parseBlock("event: delta")).toBeNull();
    expect(parseBlock("data: {}")).toBeNull();
    expect(parseBlock("event: delta\ndata: nonsense")).toBeNull();
    expect(parseBlock("event: delta\ndata: 5")).toBeNull();
    expect(parseBlock("event: delta\ndata: null")).toBeNull();
    expect(parseBlock('event: delta\ndata: {"text":5}')).toBeNull();
    expect(parseBlock('event: done\ndata: {"text":5}')).toBeNull();
    expect(parseBlock('event: other\ndata: {"text":"x"}')).toBeNull();
  });

  it("puts together events that arrive in pieces, and one with no blank line after it", async () => {
    const found = await all(
      sse([
        ["delta", { text: "Hello " }],
        ["delta", { text: "world" }],
        ["done", done],
      ]),
    );
    expect(found.map((one) => one.name)).toEqual(["delta", "delta", "done"]);
    const bare = new Response('event: delta\ndata: {"text":"x"}');
    expect(await all(bare)).toEqual([{ name: "delta", text: "x" }]);
    expect(await all(new Response(""))).toEqual([]);
  });
});

describe("the conversation sent", () => {
  it("sends what was said, newest last, starting with a person", () => {
    const sent = historyOf([
      message("assistant", "Welcome"),
      message("user", "one"),
      message("assistant", "two"),
      message("user", "broken", "failed"),
      message("assistant", "", "streaming"),
    ]);
    expect(sent).toEqual([
      { role: "user", content: "one" },
      { role: "assistant", content: "two" },
    ]);
  });

  it("keeps the length and the number of turns inside what the API takes", () => {
    expect(historyOf([message("user", "x".repeat(5000))])[0]?.content).toHaveLength(4000);
    const many = Array.from({ length: 30 }, (_, number) =>
      message(number % 2 === 0 ? "user" : "assistant", `turn ${String(number)}`),
    );
    const sent = historyOf(many);
    expect(sent.length).toBeLessThanOrEqual(19);
    expect(sent.at(-1)?.content).toBe("turn 29");
    expect(sent[0]?.role).toBe("user");
    const long = Array.from({ length: 6 }, (_, number) =>
      message(number % 2 === 0 ? "user" : "assistant", "y".repeat(3900)),
    );
    expect(historyOf(long).length).toBeLessThanOrEqual(3);
  });
});

describe("citations in the text", () => {
  const citations = [{ id: "F-1", label: "F-1 x", href: "/x" }];

  it("links only the rows the server confirmed", () => {
    expect(piecesOf("See [F-1] and [F-2].", citations)).toEqual([
      { text: "See ", citation: null },
      { text: "[F-1]", citation: citations[0] },
      { text: " and [F-2].", citation: null },
    ]);
    expect(piecesOf("[F-1]", citations)).toEqual([{ text: "[F-1]", citation: citations[0] }]);
    expect(piecesOf("", citations)).toEqual([]);
  });
});

describe("the chat store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("streams an answer, then shows it as checked", async () => {
    const { calls } = chatFetch(() =>
      sse([
        ["delta", { text: "One finding is " }],
        ["delta", { text: "open [F-1]." }],
        ["done", { ...done, action: offer }],
      ]),
    );
    const chat = useChatStore();
    chat.scope("p1");
    await chat.ask("  What is open?  ");
    expect(calls[0]).toEqual({
      path: "/api/chat",
      body: { pentest_id: "p1", messages: [{ role: "user", content: "What is open?" }] },
    });
    const [question, answer] = chat.messages;
    expect(question?.text).toBe("What is open?");
    expect(answer).toMatchObject({
      text: done.text,
      state: "done",
      citations: done.citations,
      action: offer,
      actionState: "offered",
    });
    expect(chat.busy).toBe(false);
    await chat.ask("And then?");
    expect((calls[1]?.body as { messages: unknown[] }).messages).toHaveLength(3);
  });

  it("does not ask for nothing, twice at once, or too much", async () => {
    const { calls } = chatFetch(() => sse([["done", done]]));
    const chat = useChatStore();
    await chat.ask("   ");
    await chat.ask("x".repeat(4001));
    expect(calls).toHaveLength(0);
    const first = chat.ask("one");
    await chat.ask("two");
    await first;
    expect(calls).toHaveLength(1);
  });

  it("shows what went wrong in each way it can", async () => {
    const chat = useChatStore();
    chatFetch(() => sse([["error", { message: "The model did not answer. Try again." }]]));
    await chat.ask("a");
    expect(chat.messages[1]).toMatchObject({
      state: "failed",
      note: "The model did not answer. Try again.",
    });

    chatFetch(() => sse([["delta", { text: "Half an" }]]));
    await chat.ask("b");
    expect(chat.messages[3]).toMatchObject({
      state: "failed",
      note: "The answer ended before it was complete.",
    });

    chatFetch(
      () =>
        new Response(JSON.stringify({ code: "no_model", title: "No model" }), {
          status: 409,
          headers: { "Content-Type": "application/json" },
        }),
    );
    await chat.ask("c");
    expect(chat.messages[5]?.state).toBe("failed");
    expect(chat.messages[5]?.note).toContain("No model");
    expect(chat.busy).toBe(false);
  });

  it("stops when asked and keeps what had come", async () => {
    let release: () => void = () => undefined;
    chatFetch(() => {
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          controller.enqueue(new TextEncoder().encode('event: delta\ndata: {"text":"Part"}\n\n'));
          release = () => {
            controller.error(new DOMException("aborted", "AbortError"));
          };
        },
      });
      return new Response(body);
    });
    const chat = useChatStore();
    const asking = chat.ask("long one");
    await vi.waitFor(() => {
      expect(chat.messages[1]?.text).toBe("Part");
    });
    chat.stop();
    release();
    await asking;
    expect(chat.messages[1]).toMatchObject({ state: "stopped", text: "Part" });
    expect(chat.busy).toBe(false);
  });

  it("drops an answer that arrives after the conversation was cleared", async () => {
    let release: () => void = () => undefined;
    chatFetch(
      () =>
        new Response(
          new ReadableStream<Uint8Array>({
            start(controller) {
              release = () => {
                controller.enqueue(
                  new TextEncoder().encode(`event: done\ndata: ${JSON.stringify(done)}\n\n`),
                );
                controller.close();
              };
            },
          }),
        ),
    );
    const chat = useChatStore();
    const asking = chat.ask("question");
    await flushPromises();
    chat.clear();
    release();
    await asking;
    expect(chat.messages).toEqual([]);
    expect(chat.busy).toBe(false);
  });

  it("drops a failure that arrives after the conversation was cleared", async () => {
    let fail: () => void = () => undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn(
        () =>
          new Promise<Response>((_resolve, reject) => {
            fail = () => {
              reject(new Error("late"));
            };
          }),
      ),
    );
    const chat = useChatStore();
    const asking = chat.ask("question");
    chat.clear();
    fail();
    await asking;
    expect(chat.messages).toEqual([]);
  });

  it("starts a new conversation for another pentest, and keeps it for the same one", async () => {
    chatFetch(() => sse([["done", done]]));
    const chat = useChatStore();
    chat.scope("p1");
    await chat.ask("hello");
    chat.scope("p1");
    expect(chat.messages).toHaveLength(2);
    chat.scope("p2");
    expect(chat.messages).toEqual([]);
    chat.scope(null);
    expect(chat.pentestId).toBeNull();
  });

  it("opens and closes", () => {
    const chat = useChatStore();
    chat.toggle();
    expect(chat.open).toBe(true);
    chat.toggle();
    expect(chat.open).toBe(false);
  });

  it("does an offered action once the person confirms, and says how it went", async () => {
    chatFetch(() => sse([["done", { ...done, action: offer }]]), {
      "POST /api/pentests/p1/missions/m1/pause": new Response("{}", {
        headers: { "Content-Type": "application/json" },
      }),
    });
    const chat = useChatStore();
    await chat.ask("pause it");
    const answer = chat.messages[1] as ChatMessage;
    await chat.confirm(answer);
    expect(answer).toMatchObject({ actionState: "done", note: "Done." });
    await chat.confirm(answer); // nothing more to do
    expect(answer.actionState).toBe("done");
  });

  it("says why an action did not go through", async () => {
    chatFetch(() => sse([["done", { ...done, action: offer }]]), {
      "POST /api/pentests/p1/missions/m1/pause": new Response(
        JSON.stringify({ code: "not_running", title: "This mission is not running" }),
        { status: 409, headers: { "Content-Type": "application/json" } },
      ),
    });
    const chat = useChatStore();
    await chat.ask("pause it");
    const answer = chat.messages[1] as ChatMessage;
    await chat.confirm(answer);
    expect(answer.actionState).toBe("failed");
    expect(answer.note).toContain("not running");
  });

  it("does nothing for an answer that offered nothing, and lets an offer be put aside", async () => {
    chatFetch(() => sse([["done", { ...done, action: offer }]]));
    const chat = useChatStore();
    await chat.ask("pause it");
    const none = message("assistant", "plain");
    await chat.confirm(none);
    expect(none.actionState).toBe("offered");
    const answer = chat.messages[1] as ChatMessage;
    chat.dismiss(answer);
    expect(answer.actionState).toBe("dismissed");
    chat.dismiss(answer);
    expect(answer.actionState).toBe("dismissed");
  });
});
