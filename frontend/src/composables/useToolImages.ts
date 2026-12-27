import { onUnmounted, ref } from "vue";
import { api } from "../api/client";
import type { ToolImage } from "../api/types";

const WATCH_MS = 2000;

/** The tool images that can be downloaded, looked at again while one is downloading.
 * `onFinished` runs when a download ends with the image there, since where a tool runs has then
 * changed. */
export function useToolImages(onFinished: () => Promise<void>) {
  const images = ref<ToolImage[]>([]);
  let watching = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let gone = false;

  function lookAgain(mine: number) {
    timer = setTimeout(() => void refresh(mine), WATCH_MS);
  }

  async function refresh(mine: number) {
    let found: ToolImage[];
    try {
      found = await api<ToolImage[]>("GET", "/api/tools/settings/images");
    } catch {
      // The page works without them; while one is downloading, ask again later.
      if (mine === watching && !gone && images.value.some((one) => one.running)) lookAgain(mine);
      return;
    }
    if (mine !== watching || gone) return;
    const finished = images.value.some(
      (before) =>
        before.running && found.some((now) => now.tool_id === before.tool_id && now.present),
    );
    images.value = found;
    if (found.some((one) => one.running)) lookAgain(mine);
    if (finished) await onFinished();
  }

  async function loadImages(reachable: boolean) {
    clearTimeout(timer);
    const mine = ++watching;
    if (!reachable) {
      images.value = [];
      return;
    }
    await refresh(mine);
  }

  onUnmounted(() => {
    gone = true;
    clearTimeout(timer);
  });

  return { images, loadImages };
}
