// Widget SDK — include this in any widget's index.html
window.xeneon = (() => {
  const handlers = {};

  const api = {
    config: {},
    location: {},
    units: "metric",

    on(event, callback) {
      (handlers[event] ??= []).push(callback);
      return api;
    },

    _emit(event, data) {
      (handlers[event] ?? []).forEach(cb => {
        try { cb(data); } catch (e) { console.error(`xeneon handler error [${event}]:`, e); }
      });
    },
  };

  window.addEventListener("message", ({ data }) => {
    if (!data?.type) return;
    if (data.type === "init") {
      api.config   = data.config   ?? {};
      api.location = data.location ?? {};
      api.units    = data.units    ?? "metric";
      api._emit("ready", api.config);
    } else if (data.type === "tick") {
      api._emit("tick", data.metrics);
    }
  });

  // ── Swipe between screens ─────────────────────────────────
  // Horizontal drags are reported to the dashboard page, and the click that
  // would follow is swallowed. Controls that are dragged themselves, such as
  // sliders, opt out with a data-no-swipe attribute.
  const SWIPE_MIN_PX = 80;
  const SWIPE_MAX_MS = 1000;
  let start = null;
  let swiped = false;

  const style = document.createElement("style");
  style.textContent = "html { touch-action: pan-y; -webkit-user-select: none; user-select: none; }";
  document.head.appendChild(style);

  window.addEventListener("pointerdown", e => {
    swiped = false;
    const draggable = e.target.closest?.("[data-no-swipe]");
    start = e.isPrimary && !draggable ? { x: e.clientX, y: e.clientY, t: e.timeStamp } : null;
  }, true);

  window.addEventListener("pointerup", e => {
    if (!start || !e.isPrimary) return;
    const dx = e.clientX - start.x;
    const dy = e.clientY - start.y;
    const ms = e.timeStamp - start.t;
    start = null;
    if (Math.abs(dx) < SWIPE_MIN_PX || Math.abs(dx) < 2 * Math.abs(dy) || ms > SWIPE_MAX_MS) return;
    swiped = true;
    window.parent.postMessage({ type: "swipe", direction: dx < 0 ? "left" : "right" }, "*");
  }, true);

  window.addEventListener("pointercancel", () => { start = null; }, true);

  window.addEventListener("click", e => {
    if (!swiped) return;
    swiped = false;
    e.preventDefault();
    e.stopImmediatePropagation();
  }, true);

  return api;
})();
