<script setup lang="ts">
import { computed } from "vue";
import { RISK_COLORS, RISK_LABELS } from "../../agents";
import type { StudioAgent } from "../../api/types";
import { showValue, sourceWord } from "../../studio";

const props = defineProps<{ agent: StudioAgent }>();

const APPROVAL: Record<string, string> = {
  auto: "Runs on its own",
  ask: "Asks a person first",
  deny: "Never runs",
};

const prompt = computed(() => props.agent.prompts.find((one) => one.agent === "test-agent"));
const steps = computed(() => {
  const book = props.agent.playbook;
  if (book === null) return [];
  return [
    { title: "Safe steps", items: book.safe_steps },
    { title: "Active steps", items: book.active_steps },
    { title: "Intrusive steps", items: book.intrusive_steps },
  ].filter((group) => group.items.length > 0);
});
const schema = computed(() => JSON.stringify(props.agent.output_schema, null, 2));
const headers = [
  { title: "Tool", key: "name" },
  { title: "Risk", key: "risk" },
  { title: "Approval", key: "approval" },
  { title: "State", key: "state" },
];
const tools = computed(() =>
  props.agent.tools.map((tool) => ({
    ...tool,
    state: [
      tool.installed ? "Installed" : "Not installed",
      tool.allowed ? "allowed" : "switched off here",
    ].join(", "),
  })),
);
</script>

<template>
  <section aria-label="What this agent is programmed with">
    <v-card border class="mb-4">
      <v-card-item :title="agent.name" :subtitle="agent.id">
        <template #append>
          <v-chip size="small" :color="agent.model_driven ? 'primary' : undefined" variant="tonal">
            {{ agent.model_driven ? "Asks a model" : "Ordinary code" }}
          </v-chip>
        </template>
      </v-card-item>
      <v-card-text>
        <p class="text-body-1">{{ agent.about }}</p>
        <p v-if="!agent.model_driven" class="text-body-2 text-medium-emphasis mt-2">
          There is no prompt, model or tool list to show or change: its behaviour is the program
          itself.
        </p>
      </v-card-text>
    </v-card>

    <template v-if="agent.model_driven">
      <v-card border class="mb-4">
        <v-card-item
          title="Prompt"
          :subtitle="
            prompt ? `${prompt.label}, version ${String(prompt.version)}` : 'The built-in prompt'
          "
        />
        <v-card-text>
          <pre
            v-if="prompt"
            class="bs-pre"
            role="textbox"
            aria-readonly="true"
            aria-multiline="true"
            tabindex="0"
            aria-label="System prompt"
            >{{ prompt.text }}</pre>
          <template v-if="agent.prompt_parts.length > 0">
            <h3 class="text-subtitle-1 mt-4 mb-1">Instructions added by Agent Studio</h3>
            <ul class="bs-plain">
              <li v-for="(part, index) in agent.prompt_parts" :key="index">
                <v-chip size="x-small" class="mr-2">{{ sourceWord(part.source) }}</v-chip>
                {{ part.text }}
              </li>
            </ul>
          </template>
        </v-card-text>
      </v-card>

      <v-card border class="mb-4">
        <v-card-item
          title="Tools"
          subtitle="Every request for one is checked by the scope guard, the permission policy, the caps and the kill switch"
        />
        <v-data-table
          :headers="headers"
          :items="tools"
          item-value="id"
          density="comfortable"
          hide-default-footer
          :items-per-page="-1"
          aria-label="Tools this agent may ask for"
        >
          <template #[`item.name`]="{ item }">
            <div>{{ item.name }}</div>
            <div class="text-caption text-medium-emphasis">{{ item.id }}</div>
          </template>
          <template #[`item.risk`]="{ item }">
            <v-chip :color="RISK_COLORS[item.risk]" size="small" variant="tonal">
              {{ RISK_LABELS[item.risk] }}
            </v-chip>
          </template>
          <template #[`item.approval`]="{ item }">{{ APPROVAL[item.approval] }}</template>
          <template #no-data>This test has no tools of its own.</template>
        </v-data-table>
      </v-card>

      <div class="bs-two mb-4">
        <v-card border>
          <v-card-item title="Model and caps" />
          <v-card-text>
            <p v-if="agent.model" class="text-body-2 mb-3">
              <strong>Model:</strong>
              {{
                agent.model.model
                  ? `${agent.model.provider ?? ""} ${agent.model.model}`.trim()
                  : "None chosen yet"
              }}
              ({{ sourceWord(agent.model.source) }})
            </p>
            <dl class="bs-facts">
              <template v-for="field in agent.effective" :key="field.name">
                <dt>{{ field.label }}</dt>
                <dd>{{ showValue(field.value) }}</dd>
              </template>
            </dl>
          </v-card-text>
        </v-card>

        <v-card border>
          <v-card-item title="Memory" subtitle="What it can read and what it leaves behind" />
          <v-card-text>
            <h3 class="text-subtitle-2">Reads</h3>
            <ul class="bs-plain mb-3">
              <li v-for="line in agent.memory.reads" :key="line">{{ line }}</li>
            </ul>
            <h3 class="text-subtitle-2">Writes</h3>
            <ul class="bs-plain">
              <li v-for="line in agent.memory.writes" :key="line">{{ line }}</li>
            </ul>
          </v-card-text>
        </v-card>
      </div>

      <v-card v-if="agent.playbook" border class="mb-4">
        <v-card-item title="Playbook" :subtitle="`From ${sourceWord(agent.playbook.source)}`" />
        <v-card-text>
          <p class="mb-3">{{ agent.playbook.summary }}</p>
          <p v-if="agent.playbook.manual_review" class="text-body-2 mb-3">
            This test is reviewed by a person; the agent only gathers what they need.
          </p>
          <h3 class="text-subtitle-2">Objectives</h3>
          <ul class="bs-plain mb-3">
            <li v-for="line in agent.playbook.objectives" :key="line">{{ line }}</li>
          </ul>
          <template v-for="group in steps" :key="group.title">
            <h3 class="text-subtitle-2">{{ group.title }}</h3>
            <ul class="bs-plain mb-3">
              <li v-for="line in group.items" :key="line">{{ line }}</li>
            </ul>
          </template>
          <h3 class="text-subtitle-2">Evidence to keep</h3>
          <ul class="bs-plain mb-3">
            <li v-for="line in agent.playbook.evidence" :key="line">{{ line }}</li>
          </ul>
          <p class="text-body-2"><strong>Pass:</strong> {{ agent.playbook.success }}</p>
          <p class="text-body-2"><strong>Fail:</strong> {{ agent.playbook.failure }}</p>
        </v-card-text>
      </v-card>

      <v-card v-if="agent.output_schema" border>
        <v-card-item
          title="What it must answer with"
          subtitle="Each reply is checked against this shape; anything else is refused"
        />
        <v-card-text>
          <pre
            class="bs-pre"
            role="textbox"
            aria-readonly="true"
            aria-multiline="true"
            tabindex="0"
            aria-label="Output schema"
            >{{ schema }}</pre>
        </v-card-text>
      </v-card>
    </template>
  </section>
</template>

<style scoped>
.bs-two {
  display: grid;
  gap: 1rem;
  grid-template-columns: repeat(auto-fit, minmax(min(20rem, 100%), 1fr));
}
.bs-pre {
  max-height: 22rem;
  overflow: auto;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: 0.8125rem;
}
.bs-plain {
  padding-left: 1.25rem;
}
.bs-facts {
  display: grid;
  gap: 0.25rem 1rem;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
}
.bs-facts dt {
  font-weight: 500;
}
.bs-facts dd {
  margin: 0;
  overflow-wrap: anywhere;
}
</style>
