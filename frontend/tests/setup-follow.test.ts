import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { defineComponent } from "vue";
import { ApiError } from "../src/api/client";
import { POLL_MS, type CertificateJob } from "../src/setup";
import { useJobFollower } from "../src/setup-follow";
import { job } from "./setup-fixtures";

const Follower = defineComponent({
  setup() {
    return useJobFollower();
  },
  template: "<div />",
});

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("useJobFollower", () => {
  it("asks again until the job is no longer running", async () => {
    const answers = [job("running"), job("succeeded")];
    const ask = vi.fn(() => Promise.resolve(answers.shift() as CertificateJob));
    const wrapper = mount(Follower);
    wrapper.vm.follow(job("running"), ask);
    expect(wrapper.vm.job?.status).toBe("running");
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(ask).toHaveBeenCalledWith("job-1");
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(wrapper.vm.job?.status).toBe("succeeded");
    await vi.advanceTimersByTimeAsync(POLL_MS * 5);
    expect(ask).toHaveBeenCalledTimes(2);
  });

  it("does not ask about a job that has already ended", async () => {
    const ask = vi.fn();
    const wrapper = mount(Follower);
    wrapper.vm.follow(job("failed"), ask);
    await vi.advanceTimersByTimeAsync(POLL_MS * 3);
    expect(ask).not.toHaveBeenCalled();
    expect(wrapper.vm.job?.status).toBe("failed");
  });

  it("says why it stopped when the API refuses, and a new job clears that", async () => {
    const wrapper = mount(Follower);
    wrapper.vm.follow(job("running"), () => Promise.reject(new ApiError(500, "boom", "It broke")));
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(wrapper.vm.failure).toBe("It broke");
    wrapper.vm.follow(job("running"), () => Promise.resolve(job("succeeded")));
    expect(wrapper.vm.failure).toBe("");
    await vi.advanceTimersByTimeAsync(POLL_MS);
    expect(wrapper.vm.job?.status).toBe("succeeded");
  });

  it("drops an answer that arrives after a newer job began or the job was cleared", async () => {
    let late: (value: CertificateJob) => void = () => undefined;
    const wrapper = mount(Follower);
    wrapper.vm.follow(
      job("running", { id: "old" }),
      () =>
        new Promise<CertificateJob>((resolve) => {
          late = resolve;
        }),
    );
    await vi.advanceTimersByTimeAsync(POLL_MS);
    wrapper.vm.follow(job("failed", { id: "new" }), vi.fn());
    late(job("succeeded", { id: "old" }));
    await flushPromises();
    expect(wrapper.vm.job?.id).toBe("new");

    let reject: (reason: unknown) => void = () => undefined;
    wrapper.vm.follow(
      job("running"),
      () =>
        new Promise<CertificateJob>((_, no) => {
          reject = no;
        }),
    );
    await vi.advanceTimersByTimeAsync(POLL_MS);
    wrapper.vm.clear();
    reject(new Error("late"));
    await flushPromises();
    expect(wrapper.vm.job).toBeNull();
    expect(wrapper.vm.failure).toBe("");
  });

  it("stops asking when the page is left", async () => {
    const ask = vi.fn(() => Promise.resolve(job("running")));
    const wrapper = mount(Follower);
    wrapper.vm.follow(job("running"), ask);
    wrapper.unmount();
    await vi.advanceTimersByTimeAsync(POLL_MS * 3);
    expect(ask).not.toHaveBeenCalled();
  });
});
