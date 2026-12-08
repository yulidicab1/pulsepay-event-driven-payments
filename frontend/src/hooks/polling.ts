// Schedule after settlement, not on an interval: slow reads never overlap.
export function startPolling(load: (signal: AbortSignal) => Promise<void>) {
  const controller = new AbortController();
  let timer: number | undefined;
  let running = false;
  async function tick() {
    if (controller.signal.aborted || running) return;
    window.clearTimeout(timer);
    running = true;
    try {
      if (!document.hidden) await load(controller.signal);
    } finally {
      running = false;
      if (!controller.signal.aborted) timer = window.setTimeout(() => void tick(), 4000);
    }
  }
  const visible = () => { if (!document.hidden) void tick(); };
  document.addEventListener("visibilitychange", visible);
  void tick();
  return () => {
    controller.abort();
    window.clearTimeout(timer);
    document.removeEventListener("visibilitychange", visible);
  };
}
