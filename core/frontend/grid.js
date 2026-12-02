let screens = [];   // [{ el, iframes }]
let current = 0;
let lastTick = null;

async function buildLayout() {
  const config = await fetch("/api/config").then(r => r.json());
  const { columns, rows } = config.display;
  const siteLocation = config.location ?? {};

  // A config without `screens` is a single screen
  const screenConfigs = config.screens?.length ? config.screens : [{ widgets: config.widgets }];

  const strip = document.getElementById("strip");
  strip.innerHTML = "";
  screens = [];

  for (const { widgets } of screenConfigs) {
    const el = document.createElement("div");
    el.className = "screen";
    el.style.gridTemplateColumns = `repeat(${columns}, minmax(0, 1fr))`;
    el.style.gridTemplateRows    = `repeat(${rows}, minmax(0, 1fr))`;
    const iframes = [];

    for (const widget of widgets ?? []) {
      const { id, position: p, config: widgetConfig = {} } = widget;

      const iframe = document.createElement("iframe");
      iframe.src = `/widgets/${id}/index.html`;
      iframe.style.gridColumn = `${p.x + 1} / span ${p.w}`;
      iframe.style.gridRow = `${p.y + 1} / span ${p.h}`;

      iframe.addEventListener("load", () => {
        iframe.contentWindow?.postMessage({ type: "init", config: widgetConfig, location: siteLocation, units: config.display?.units ?? "metric" }, "*");
      });

      el.appendChild(iframe);
      iframes.push(iframe);
    }

    strip.appendChild(el);
    screens.push({ el, iframes });
  }

  const dots = document.getElementById("dots");
  dots.replaceChildren(...screens.map(() => document.createElement("span")));
  dots.hidden = screens.length < 2;

  showScreen(current);
}

function showScreen(index) {
  current = Math.max(0, Math.min(screens.length - 1, index));
  document.getElementById("strip").style.transform = `translateX(${-100 * current}vw)`;
  [...document.getElementById("dots").children].forEach((dot, i) =>
    dot.classList.toggle("active", i === current));
  if (lastTick) sendToCurrent(lastTick);
}

// Only the visible screen gets ticks
function sendToCurrent(msg) {
  for (const iframe of screens[current]?.iframes ?? []) {
    iframe.contentWindow?.postMessage(msg, "*");
  }
}

// Swipes come from xeneon.js, in a widget iframe or in this page (grid gaps)
window.addEventListener("message", ({ data, source }) => {
  if (data?.type !== "swipe") return;
  const known = source === window ||
    screens.some(s => s.iframes.some(f => f.contentWindow === source));
  if (known) showScreen(current + (data.direction === "left" ? 1 : -1));
});

function connectWS() {
  const ws = new WebSocket(`ws://${location.host}/ws`);

  ws.onmessage = ({ data }) => {
    const msg = JSON.parse(data);
    if (msg.type === "reload") { buildLayout(); return; }
    if (msg.type === "tick") lastTick = msg;
    sendToCurrent(msg);
  };

  ws.onclose = () => setTimeout(connectWS, 2000);
}

buildLayout();
connectWS();
