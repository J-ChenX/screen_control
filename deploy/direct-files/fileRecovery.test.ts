import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FileRecovery, canRetryFileSession } from "./fileRecovery";

function connected() {
  const retry = vi.fn();
  const pane = new FileRecovery(retry);
  pane.setAvailable(true);
  pane.starting();
  pane.connected("home/test");
  return { pane, retry };
}

describe("file session recovery", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.clearAllTimers(); vi.useRealTimers(); });

  it("keeps the two confirmed paths separate, including an empty root", () => {
    const left = connected().pane;
    const right = connected().pane;
    left.confirmDirectory("");
    right.confirmDirectory("D:/资料");
    for (const pane of [left, right]) {
      pane.disconnected(true);
      pane.starting();
    }
    expect(left.connected("home/test")).toBe("");
    expect(right.connected("")).toBe("D:/资料");
  });

  it("backs off across failed recovery attempts and cancels a pending automatic retry when started manually", () => {
    const { pane, retry } = connected();
    expect(pane.disconnected(true)).toBe(true);
    vi.advanceTimersByTime(1000);
    expect(retry).toHaveBeenCalledTimes(1);
    pane.starting();
    pane.disconnected(true);
    vi.advanceTimersByTime(1999);
    expect(retry).toHaveBeenCalledTimes(1);
    pane.starting();
    pane.connected("");
    vi.advanceTimersByTime(60_000);
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("waits through a transfer or outage and schedules only once when available", () => {
    const { pane, retry } = connected();
    pane.disconnected(true);
    pane.setAvailable(false);
    vi.advanceTimersByTime(60_000);
    expect(retry).not.toHaveBeenCalled();
    pane.setAvailable(true);
    pane.setAvailable(true);
    vi.advanceTimersByTime(1000);
    expect(retry).toHaveBeenCalledTimes(1);
  });

  it("does not start if already busy at loss, or after closing the pane while paused", () => {
    const { pane, retry } = connected();
    pane.setAvailable(false);
    expect(pane.disconnected(true)).toBe(true);
    vi.advanceTimersByTime(60_000);
    pane.disconnected(false);
    pane.setAvailable(true);
    vi.advanceTimersByTime(60_000);
    expect(retry).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("does not retry a failed initial connection or an interrupted operation", () => {
    const retry = vi.fn();
    const pane = new FileRecovery(retry);
    pane.setAvailable(true);
    pane.starting();
    expect(pane.disconnected(true)).toBe(false);
    pane.starting();
    pane.connected("");
    pane.confirmDirectory("C:/");
    expect(pane.disconnected(false)).toBe(false);
    vi.advanceTimersByTime(60_000);
    expect(retry).not.toHaveBeenCalled();
    pane.starting();
    expect(pane.connected("")).toBe("C:/");
  });

  it("stops on denied sessions and retries transient errors", () => {
    const httpError = (status: number) => Object.assign(new Error(), { status });
    for (const status of [400, 401, 403, 404, 410]) expect(canRetryFileSession(httpError(status))).toBe(false);
    for (const status of [408, 409, 429, 502, 503]) expect(canRetryFileSession(httpError(status))).toBe(true);
    expect(canRetryFileSession(new TypeError("Failed to fetch"))).toBe(true);
  });
});
