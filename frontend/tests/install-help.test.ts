import { flushPromises } from "@vue/test-utils";
import { afterEach, describe, expect, it, vi } from "vitest";
import InstallHelp from "../src/views/tools/InstallHelp.vue";
import { mountWithApp } from "./helpers";
import { nuclei } from "./tools-fixtures";

async function help() {
  const { wrapper } = await mountWithApp(InstallHelp, "/", {
    steps: nuclei.install,
    tool: "Nuclei",
  });
  return wrapper;
}

type Wrapper = Awaited<ReturnType<typeof help>>;

function copyButton(wrapper: Wrapper, label: string) {
  const found = wrapper
    .findAll("button")
    .find((one) => one.attributes("aria-label") === `Copy the command for ${label}`);
  if (found === undefined) throw new Error(`no copy button for ${label}`);
  return found;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the install help of a tool", () => {
  it("lists every step with its commands and a link to read more", async () => {
    const wrapper = await help();
    const text = wrapper.text();
    expect(text).toContain("How to get Nuclei working");
    expect(text).toContain("Install Nuclei on this machine");
    expect(text).toContain("sudo apt-get install -y nuclei");
    expect(text).toContain("brew install nuclei");
    const links = wrapper.findAll("a");
    expect(links).toHaveLength(1);
    expect(links[0]?.attributes("href")).toBe("https://nuclei.projectdiscovery.io");
    expect(links[0]?.attributes("rel")).toBe("noopener noreferrer");
    expect(wrapper.text()).toContain("Already installed somewhere else?");
  });

  it("copies a command and says so on its button only", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    const wrapper = await help();
    await copyButton(wrapper, "macOS (Homebrew)").trigger("click");
    await flushPromises();
    expect(writeText).toHaveBeenCalledWith("brew install nuclei");
    expect(copyButton(wrapper, "macOS (Homebrew)").text()).toBe("Copied");
    expect(copyButton(wrapper, "Debian and Ubuntu").text()).toBe("Copy");
    expect(wrapper.find("[role=status]").exists()).toBe(false);
  });

  it("tells the person to copy by hand when the browser refuses", async () => {
    const writeText = vi.fn(() => Promise.reject(new Error("denied")));
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText } });
    const wrapper = await help();
    await copyButton(wrapper, "Debian and Ubuntu").trigger("click");
    await flushPromises();
    expect(wrapper.find("[role=status]").text()).toContain("copy it by hand");
    expect(copyButton(wrapper, "Debian and Ubuntu").text()).toBe("Copy");
  });
});
