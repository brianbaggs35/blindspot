import type {
  StudioAgent,
  StudioConfig,
  StudioDryRun,
  StudioPlaybook,
  StudioTool,
  StudioVersion,
} from "../src/api/types";

export const TEST_ID = "WSTG-CONF-01";
export const QUERY = "?methodology=wstg";
export const AGENT = `/api/agents/studio/agent?kind=test&ref=${TEST_ID}&methodology=wstg`;
export const CONFIG = `/api/agents/studio/config/test/${TEST_ID}${QUERY}`;
export const CONFIG_BASE = `/api/agents/studio/config/test/${TEST_ID}`;

export function tool(changes: Partial<StudioTool> = {}): StudioTool {
  return {
    id: "c.nmap",
    name: "Nmap",
    risk: "active",
    approval: "ask",
    explain: "Scans ports",
    takes_targets: true,
    reads_source: false,
    allowed: true,
    installed: true,
    ...changes,
  };
}

export const playbook: StudioPlaybook = {
  summary: "Check how the network is set up",
  instructions: "Look at the open ports",
  source: "methodology",
  manual_review: false,
  objectives: ["Find open ports"],
  safe_steps: ["Read the banner"],
  active_steps: ["Scan the common ports"],
  intrusive_steps: [],
  evidence: ["The scan output"],
  success: "A port is open that should not be",
  failure: "Only expected ports are open",
  not_applicable: [],
};

export function agent(changes: Partial<StudioAgent> = {}): StudioAgent {
  return {
    kind: "test",
    id: TEST_ID,
    name: "Network configuration",
    about: "A model asked, one turn at a time.",
    model_driven: true,
    category: "WSTG-CONF",
    risk_class: "active",
    playbook,
    prompts: [{ agent: "test-agent", label: "Test agent", version: 0, text: "You are a tester." }],
    tools: [
      tool(),
      tool({ id: "b.http", name: "HTTP", approval: "auto", risk: "safe", installed: false }),
    ],
    model: { provider: "OpenAI", model: "gpt-6-luna", source: "role" },
    effective: [
      { name: "steps_per_test", label: "Steps for the test", value: 12, source: "defaults" },
      { name: "tools", label: "Tools it may ask for", value: ["c.nmap"], source: "built-in" },
      {
        name: "require_approval",
        label: "A person says yes to every step",
        value: false,
        source: "built-in",
      },
      { name: "model_ref", label: "Model", value: null, source: "built-in" },
    ],
    prompt_parts: [{ source: "all", text: "Tell the client first." }],
    layers: [
      { level: "all", key: "*", label: "All test agents", version: 2, config: {} },
      { level: "category", key: "WSTG-CONF", label: "The category", version: null, config: {} },
      { level: "test", key: TEST_ID, label: "The test", version: null, config: {} },
    ],
    memory: { reads: ["The brief"], writes: ["Facts"] },
    output_schema: { type: "object" },
    ...changes,
  };
}

export function commander(): StudioAgent {
  return agent({
    kind: "commander",
    id: "commander",
    name: "Mission Commander",
    about: "Plans the mission.",
    model_driven: false,
    category: null,
    risk_class: null,
    playbook: null,
    prompts: [],
    tools: [],
    model: null,
    effective: [],
    prompt_parts: [],
    layers: [],
    memory: { reads: [], writes: [] },
    output_schema: null,
  });
}

export function version(changes: Partial<StudioVersion> = {}): StudioVersion {
  return {
    version: 1,
    note: "First",
    created_at: "2026-11-25T10:00:00Z",
    created_by: "Ada Admin",
    rolled_back_from: null,
    active: false,
    config: { steps_per_test: 8 },
    ...changes,
  };
}

export function config(changes: Partial<StudioConfig> = {}): StudioConfig {
  return {
    level: "test",
    key: TEST_ID,
    label: "The test: Network configuration",
    active: 2,
    config: { steps_per_test: 6 },
    parent_tools: ["c.nmap", "b.http"],
    versions: [
      version({ version: 2, note: "", active: true, config: { steps_per_test: 6 } }),
      version({ version: 1 }),
    ],
    ...changes,
  };
}

export function dryRun(changes: Partial<StudioDryRun> = {}): StudioDryRun {
  return {
    system_prompt: "You are a tester.",
    system_prompt_version: 0,
    first_request: "Engagement: Shop.",
    model: { provider: "OpenAI", model: "gpt-6-luna", source: "role" },
    temperature: 0.3,
    tools: ["c.nmap"],
    steps_left: 6,
    note: "This is the first request of a fresh mission.",
    ...changes,
  };
}
