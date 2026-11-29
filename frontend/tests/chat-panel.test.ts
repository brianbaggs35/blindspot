import { flushPromises } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defineComponent, h } from "vue";
import { VApp } from "vuetify/components";
import App from "../src/App.vue";
import ChatPanel from "../src/components/ChatPanel.vue";
import { useChatStore } from "../src/stores/chat";
import { chatFetch, done, offer, sse } from "./chat-fixtures";
import { empty } from "../e2e/data/dashboard";
import { mockApi, mountWithApp, setWidth } from "./helpers";

const Panel = defineComponent({ render: () => h(VApp, () => h(ChatPanel)) });

function panelText(): string {
  return document.body.querySelector("#chat-panel")?.textContent ?? "";
}

async function type(text: string) {
  const area = document.body.querySelector<HTMLTextAreaElement>("#chat-panel textarea");
  if (area === null) throw new Error("no text box");
  area.value = text;
  area.dispatchEvent(new Event("input"));
  await flushPromises();
  return area;
}

describe("the chat panel", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
    setWidth(1280);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    document.body.innerHTML = "";
  });

  it("is about all the pentests when none is open, and says what to do", async () => {
    await mountWithApp(Panel, "/");
    useChatStore().open = true;
    await flushPromises();
    expect(panelText()).toContain("Ask about your pentests");
    expect(panelText()).toContain("Ask which pentests exist");
    expect(panelText()).toContain("can be wrong");
  });

  it("cannot be reached while it is closed, and can once it is open", async () => {
    await mountWithApp(Panel, "/");
    const body = () => document.body.querySelector(".bs-chat-body");
    expect(body()?.hasAttribute("inert")).toBe(true);
    useChatStore().open = true;
    await flushPromises();
    expect(body()?.hasAttribute("inert")).toBe(false);
  });

  it("copes with a message arriving while it is closed", async () => {
    await mountWithApp(Panel, "/");
    const chat = useChatStore();
    chat.messages.push({
      id: 1,
      role: "user",
      text: "hi",
      state: "done",
      citations: [],
      action: null,
      actionState: "offered",
      note: "",
      truncated: false,
    });
    await flushPromises();
    expect(chat.open).toBe(false);
  });

  it("is about the open pentest, and starts over for another", async () => {
    const { router } = await mountWithApp(Panel, "/pentests/p1/findings");
    const chat = useChatStore();
    chat.open = true;
    await flushPromises();
    expect(panelText()).toContain("Ask about this pentest");
    expect(panelText()).toContain("worst open finding");
    expect(chat.pentestId).toBe("p1");
    chat.messages.push({
      id: 1,
      role: "user",
      text: "hi",
      state: "done",
      citations: [],
      action: null,
      actionState: "offered",
      note: "",
      truncated: false,
    });
    await router.push("/pentests/p2");
    await flushPromises();
    expect(chat.pentestId).toBe("p2");
    expect(chat.messages).toEqual([]);
    await router.push("/pentests");
    await flushPromises();
    expect(chat.pentestId).toBeNull();
  });

  it("sends a question with the button or Enter, and shows the answer with links to its rows", async () => {
    const { calls } = chatFetch(() =>
      sse([
        ["delta", { text: "One finding is open [F-1]." }],
        ["done", { ...done, truncated: true }],
      ]),
    );
    await mountWithApp(Panel, "/pentests/p1");
    useChatStore().open = true;
    await flushPromises();
    const area = await type("What is open?");
    area.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", shiftKey: true, bubbles: true }),
    );
    await flushPromises();
    expect(calls).toHaveLength(0);
    area.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }),
    );
    await vi.waitFor(() => {
      expect(panelText()).toContain("One finding is open");
    });
    await flushPromises();
    expect(calls[0]?.path).toBe("/api/chat");
    const link = document.body.querySelector<HTMLAnchorElement>("#chat-panel .bs-chat-text a");
    expect(link?.getAttribute("href")).toBe("/pentests/p1/findings/f1");
    expect(link?.textContent).toBe("[F-1]");
    expect(panelText()).toContain("cut at its length limit");
    expect(document.body.querySelector("#chat-panel .bs-chat-text")?.innerHTML).not.toContain(
      "<b>",
    );
    expect(area.value).toBe("");
    // The button does the same.
    await type("And now?");
    document.body.querySelector<HTMLButtonElement>("#chat-panel button[type=submit]")?.click();
    await vi.waitFor(() => {
      expect(calls).toHaveLength(2);
    });
    await flushPromises();
  });

  it("shows what a model wrote as text, never as markup", async () => {
    chatFetch(() =>
      sse([["done", { ...done, text: "<img src=x onerror=alert(1)> [F-9]", citations: [] }]]),
    );
    await mountWithApp(Panel, "/pentests/p1");
    useChatStore().open = true;
    await flushPromises();
    await type("hi");
    document.body.querySelector<HTMLButtonElement>("#chat-panel button[type=submit]")?.click();
    await vi.waitFor(() => {
      expect(panelText()).toContain("<img src=x onerror=alert(1)> [F-9]");
    });
    expect(document.body.querySelector("#chat-panel img")).toBeNull();
  });

  it("does not send an empty or over-long question", async () => {
    const { calls } = chatFetch(() => sse([["done", done]]));
    await mountWithApp(Panel, "/pentests/p1");
    useChatStore().open = true;
    await flushPromises();
    const submit = () =>
      document.body.querySelector<HTMLButtonElement>("#chat-panel button[type=submit]");
    expect(submit()?.disabled).toBe(true);
    const area = await type("x".repeat(4001));
    expect(panelText()).toContain("Keep it under 4000 characters.");
    expect(submit()?.disabled).toBe(true);
    area.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }),
    );
    await flushPromises();
    expect(calls).toHaveLength(0);
  });

  it("offers a stop while an answer comes, and a new conversation afterwards", async () => {
    chatFetch(
      (signal) =>
        new Response(
          new ReadableStream<Uint8Array>({
            start(controller) {
              signal?.addEventListener("abort", () => {
                controller.error(new DOMException("aborted", "AbortError"));
              });
            },
          }),
        ),
    );
    await mountWithApp(Panel, "/pentests/p1");
    const chat = useChatStore();
    chat.open = true;
    await flushPromises();
    await type("hi");
    document.body.querySelector<HTMLButtonElement>("#chat-panel button[type=submit]")?.click();
    await vi.waitFor(() => {
      expect(chat.busy).toBe(true);
    });
    await flushPromises();
    expect(document.body.querySelector("#chat-panel [role=progressbar]")).not.toBeNull();
    const stop = Array.from(
      document.body.querySelectorAll<HTMLButtonElement>("#chat-panel button"),
    ).find((one) => one.textContent.trim() === "Stop");
    stop?.click();
    await vi.waitFor(() => {
      expect(chat.busy).toBe(false);
    });
    await flushPromises();
    expect(panelText()).toContain("Stopped.");
    document.body
      .querySelector<HTMLButtonElement>("button[aria-label='New conversation']")
      ?.click();
    await flushPromises();
    expect(chat.messages).toEqual([]);
  });

  it("shows an error as an alert", async () => {
    chatFetch(() => sse([["error", { message: "The model did not answer. Try again." }]]));
    await mountWithApp(Panel, "/pentests/p1");
    useChatStore().open = true;
    await flushPromises();
    await type("hi");
    document.body.querySelector<HTMLButtonElement>("#chat-panel button[type=submit]")?.click();
    await vi.waitFor(() => {
      expect(document.body.querySelector("#chat-panel [role=alert]")?.textContent).toContain(
        "did not answer",
      );
    });
  });

  it("asks before it does what an answer offered, and can be told no", async () => {
    chatFetch(() => sse([["done", { ...done, action: offer }]]), {
      "POST /api/pentests/p1/missions/m1/pause": new Response("{}", {
        headers: { "Content-Type": "application/json" },
      }),
    });
    await mountWithApp(Panel, "/pentests/p1");
    const chat = useChatStore();
    chat.open = true;
    await flushPromises();
    await type("pause it");
    document.body.querySelector<HTMLButtonElement>("#chat-panel button[type=submit]")?.click();
    await vi.waitFor(() => {
      expect(panelText()).toContain("Pause Mission 1");
    });
    await flushPromises();
    expect(panelText()).toContain("You asked to pause it.");
    const button = (label: string) =>
      Array.from(
        document.body.querySelectorAll<HTMLButtonElement>("#chat-panel [data-test=action] button"),
      ).find((one) => one.textContent.trim() === label);
    button("Confirm")?.click();
    await vi.waitFor(() => {
      expect(panelText()).toContain("Done.");
    });
    expect(button("Confirm")).toBeUndefined();

    chat.messages.push({
      ...(chat.messages[1] as object),
      id: 99,
      actionState: "offered",
      note: "",
    } as never);
    await flushPromises();
    button("Not now")?.click();
    await flushPromises();
    expect(chat.messages.at(-1)?.actionState).toBe("dismissed");
  });
});

describe("the chat button in the app bar", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
    setWidth(1280);
    mockApi({ "GET /api/dashboard": { json: empty } });
  });
  afterEach(() => {
    document.body.innerHTML = "";
  });

  it("opens and closes the panel, and says so", async () => {
    const { wrapper } = await mountWithApp(App);
    await flushPromises();
    const button = wrapper.get("button[aria-label='Ask the assistant']");
    expect(button.attributes("aria-expanded")).toBe("false");
    await button.trigger("click");
    await flushPromises();
    expect(useChatStore().open).toBe(true);
    expect(button.attributes("aria-expanded")).toBe("true");
    document.body.querySelector<HTMLButtonElement>("button[aria-label='Close the chat']")?.click();
    await flushPromises();
    expect(useChatStore().open).toBe(false);
  });

  it("is not there before sign-in", async () => {
    const { wrapper } = await mountWithApp(App, "/sign-in", {}, { user: null });
    await flushPromises();
    expect(wrapper.find("button[aria-label='Ask the assistant']").exists()).toBe(false);
  });
});
