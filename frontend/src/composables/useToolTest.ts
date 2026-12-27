import { ref } from "vue";
import { api, describe } from "../api/client";
import type { ToolTestResult } from "../api/types";

/** The state of the dialog that runs a tool's version check, and the run itself. */
export function useToolTest() {
  const testName = ref("");
  const testOpen = ref(false);
  const testing = ref(false);
  const testResult = ref<ToolTestResult | null>(null);
  const testFailure = ref("");

  async function test(tool: { id: string; name: string }) {
    testName.value = tool.name;
    testResult.value = null;
    testFailure.value = "";
    testing.value = true;
    testOpen.value = true;
    try {
      testResult.value = await api<ToolTestResult>("POST", `/api/tools/settings/${tool.id}/test`);
    } catch (error) {
      testFailure.value = describe(error);
    } finally {
      testing.value = false;
    }
  }

  return { testName, testOpen, testing, testResult, testFailure, test };
}
