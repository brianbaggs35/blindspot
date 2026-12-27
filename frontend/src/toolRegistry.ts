import { computed, ref } from "vue";
import { api, describe } from "./api/client";
import type { PlannedTool, ToolSummary } from "./api/types";

/** The tools Blindspot knows, for showing and choosing what a test uses. */
export function useToolRegistry() {
  const tools = ref<ToolSummary[] | null>(null);
  const planned = ref<PlannedTool[]>([]);
  const toolsFailure = ref("");
  const byId = computed(() => new Map((tools.value ?? []).map((tool) => [tool.id, tool])));
  const plannedById = computed(() => new Map(planned.value.map((tool) => [tool.id, tool])));

  async function loadPlanned(): Promise<void> {
    try {
      planned.value = await api<PlannedTool[]>("GET", "/api/tools/planned");
    } catch {
      // Only names are lost: a tool that is not there is then shown by its id.
    }
  }

  async function loadTools(): Promise<void> {
    toolsFailure.value = "";
    const names = loadPlanned();
    try {
      tools.value = await api<ToolSummary[]>("GET", "/api/tools");
    } catch (error) {
      toolsFailure.value = `The list of tools could not be read. ${describe(error)}`;
    }
    await names;
  }

  /** Whether the tool is known to be missing. Nothing is, until the list has been read. */
  function missing(id: string): boolean {
    return tools.value !== null && !byId.value.has(id);
  }

  /** The tool's name, or its id when nothing is known about it. */
  function toolName(id: string): string {
    return (byId.value.get(id) ?? plannedById.value.get(id))?.name ?? id;
  }

  /** "Nmap (c.nmap)", or just the id of a tool nothing is known about. */
  function toolTitle(id: string): string {
    const name = toolName(id);
    return name === id ? id : `${name} (${id})`;
  }

  /** What the tool does, in words, when that is known. */
  function toolAbout(id: string): string {
    return (byId.value.get(id) ?? plannedById.value.get(id))?.explain ?? "";
  }

  /** Why the tool cannot be used, when that is known. */
  function whyMissing(id: string): string {
    if (!missing(id)) return "";
    return plannedById.value.get(id)?.reason ?? "";
  }

  return {
    tools,
    toolsFailure,
    loadTools,
    missing,
    toolName,
    toolTitle,
    toolAbout,
    whyMissing,
  };
}
