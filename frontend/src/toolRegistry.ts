import { computed, ref } from "vue";
import { api, describe } from "./api/client";
import type { ToolSummary } from "./api/types";

/** The tools Blindspot knows, for showing and choosing what a test uses. */
export function useToolRegistry() {
  const tools = ref<ToolSummary[] | null>(null);
  const toolsFailure = ref("");
  const byId = computed(() => new Map((tools.value ?? []).map((tool) => [tool.id, tool])));

  async function loadTools(): Promise<void> {
    toolsFailure.value = "";
    try {
      tools.value = await api<ToolSummary[]>("GET", "/api/tools");
    } catch (error) {
      toolsFailure.value = `The list of tools could not be read. ${describe(error)}`;
    }
  }

  /** Whether the tool is known to be missing. Nothing is, until the list has been read. */
  function missing(id: string): boolean {
    return tools.value !== null && !byId.value.has(id);
  }

  /** "Nmap (c.nmap)", or just the id of a tool that is not there. */
  function toolTitle(id: string): string {
    const found = byId.value.get(id);
    return found ? `${found.name} (${id})` : id;
  }

  return { tools, toolsFailure, loadTools, missing, toolTitle };
}
