<script setup lang="ts">
import { mdiChatPlusOutline, mdiClose, mdiSend, mdiStop } from "@mdi/js";
import { computed, nextTick, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { MAX_TURN, piecesOf, type ChatMessage } from "../chat";
import { useChatStore } from "../stores/chat";

// The chat side panel, on every page. It is about the pentest in the address, or about all of
// them when none is open. What a model says is shown as plain text: never as HTML.
const chat = useChatStore();
const route = useRoute();
const question = ref("");
const log = ref<HTMLElement | null>(null);
const field = ref<{ focus: () => void } | null>(null);

const scopeId = computed(() => {
  const id = route.params["id"];
  return typeof id === "string" && route.path.startsWith("/pentests/") ? id : null;
});
watch(
  scopeId,
  (id) => {
    chat.scope(id);
  },
  { immediate: true },
);

const heading = computed(() =>
  scopeId.value === null ? "Ask about your pentests" : "Ask about this pentest",
);
const tooLong = computed(() => question.value.length > MAX_TURN);
const canSend = computed(() => !chat.busy && question.value.trim() !== "" && !tooLong.value);

watch(
  () => chat.open,
  async (open) => {
    if (!open) return;
    await nextTick();
    field.value?.focus();
  },
);
// Keep the newest words in view while an answer streams in.
watch(
  () => chat.messages.map((one) => one.text.length).join(","),
  async () => {
    await nextTick();
    // The log is always drawn (a closed drawer only hides it) and this watcher goes with the panel.
    const element = log.value as HTMLElement;
    element.scrollTop = element.scrollHeight;
  },
);

async function send() {
  if (!canSend.value) return;
  const text = question.value;
  question.value = "";
  await chat.ask(text);
}

function onEnter(event: KeyboardEvent) {
  if (event.shiftKey) return;
  event.preventDefault();
  void send();
}

function who(message: ChatMessage): string {
  return message.role === "user" ? "You" : "Assistant";
}
</script>

<template>
  <v-navigation-drawer
    id="chat-panel"
    :model-value="chat.open"
    location="end"
    temporary
    width="420"
    aria-label="Chat"
    class="bs-glass bs-chat"
    @update:model-value="chat.open = $event"
  >
    <div class="bs-chat-body" :inert="chat.open ? undefined : true">
      <header class="bs-chat-head">
        <h2 class="text-subtitle-1 font-weight-bold">{{ heading }}</h2>
        <v-btn
          :icon="mdiChatPlusOutline"
          size="small"
          variant="text"
          aria-label="New conversation"
          :disabled="chat.messages.length === 0"
          @click="chat.clear()"
        />
        <v-btn
          :icon="mdiClose"
          size="small"
          variant="text"
          aria-label="Close the chat"
          @click="chat.open = false"
        />
      </header>

      <div ref="log" class="bs-chat-log" role="log" aria-live="polite" aria-label="Conversation">
        <p v-if="chat.messages.length === 0" class="text-body-2 text-medium-emphasis">
          {{
            scopeId === null
              ? "Ask which pentests exist and how they are doing."
              : "Ask about its findings, results, missions and plan. Try “What is the worst open finding?”"
          }}
          Answers come from the records and can be wrong: check the rows they cite.
        </p>
        <div
          v-for="message in chat.messages"
          :key="message.id"
          class="bs-chat-message"
          :class="message.role"
        >
          <p class="text-caption text-medium-emphasis">{{ who(message) }}</p>
          <p class="bs-chat-text">
            <template
              v-for="(piece, index) in piecesOf(message.text, message.citations)"
              :key="index"
            >
              <router-link
                v-if="piece.citation"
                :to="piece.citation.href"
                :title="piece.citation.label"
                >{{ piece.text }}</router-link
              >
              <template v-else>{{ piece.text }}</template>
            </template>
            <v-progress-circular
              v-if="message.state === 'streaming'"
              indeterminate
              size="14"
              width="2"
              class="ml-1"
              aria-label="Waiting for the answer"
            />
          </p>
          <p v-if="message.truncated" class="text-caption text-medium-emphasis">
            The answer was cut at its length limit.
          </p>
          <p v-if="message.state === 'stopped'" class="text-caption text-medium-emphasis">
            Stopped.
          </p>
          <v-alert
            v-if="message.state === 'failed'"
            type="error"
            variant="tonal"
            density="compact"
            role="alert"
          >
            {{ message.note }}
          </v-alert>
          <v-card
            v-if="message.action && message.actionState !== 'dismissed'"
            variant="outlined"
            class="mt-2 pa-3"
            data-test="action"
          >
            <p class="text-body-2 font-weight-medium">{{ message.action.label }}</p>
            <p class="text-body-2 text-medium-emphasis">{{ message.action.reason }}</p>
            <output v-if="message.note" aria-label="Result" class="text-body-2 mt-1 d-block">{{
              message.note
            }}</output>
            <div
              v-if="message.actionState === 'offered' || message.actionState === 'running'"
              class="mt-2 d-flex ga-2"
            >
              <v-btn
                color="primary"
                size="small"
                :loading="message.actionState === 'running'"
                @click="chat.confirm(message)"
              >
                Confirm
              </v-btn>
              <v-btn
                size="small"
                variant="text"
                :disabled="message.actionState === 'running'"
                @click="chat.dismiss(message)"
              >
                Not now
              </v-btn>
            </div>
          </v-card>
        </div>
      </div>

      <form class="bs-chat-form" @submit.prevent="send">
        <v-textarea
          ref="field"
          v-model="question"
          label="Your question"
          rows="2"
          auto-grow
          max-rows="6"
          hide-details="auto"
          :error-messages="tooLong ? `Keep it under ${MAX_TURN} characters.` : ''"
          @keydown.enter="onEnter"
        />
        <v-btn v-if="chat.busy" :prepend-icon="mdiStop" variant="tonal" @click="chat.stop()">
          Stop
        </v-btn>
        <v-btn v-else type="submit" color="primary" :prepend-icon="mdiSend" :disabled="!canSend">
          Send
        </v-btn>
      </form>
    </div>
  </v-navigation-drawer>
</template>
