const byId = (id) => document.getElementById(id);

const scenarioButtons = [...document.querySelectorAll("[data-scenario]")];
const profileButtons = [...document.querySelectorAll("[data-profile]")];
const kpis = byId("kpis");
const chart = byId("profile-chart");
const chartStatus = byId("chart-status");
const chartTooltip = byId("chart-tooltip");
const form = byId("ask-form");
const questionInput = byId("question");
const askButton = byId("ask-button");
const askMessage = byId("ask-message");
const answerSlot = byId("answer-slot");

const examples = [
  ["光伏与购电", "中午的光伏出力如何影响购电？"],
  ["最低储氢量", "今天储氢最低是多少？"],
  ["峰段电价", "今天电价最高是什么时候？"],
  ["运行风险", "有哪些需要留意的运行风险？"],
];
const suggestionButtons = examples.map(([label, question]) => {
  const button = node("button", "", label);
  button.type = "button";
  button.title = question;
  button.setAttribute("aria-label", question);
  button.addEventListener("click", () => {
    questionInput.value = question;
    form.requestSubmit();
  });
  byId("suggestions").append(button);
  return button;
});

const chartConfig = {
  power: {
    subtitle: "光伏、负荷与电网交换功率",
    unit: "kW",
    series: [
      { key: "pv_kw", label: "光伏出力", color: "#16745a", fill: "#dbeee2" },
      { key: "load_kw", label: "电负荷", color: "#365caa" },
      { key: "grid_kw", label: "电网功率", color: "#a86128", dash: [5, 4] },
    ],
  },
  hydrogen: {
    subtitle: "储氢量与场景储备阈值",
    unit: "kg",
    series: [
      { key: "hydrogen_kg", label: "储氢量", color: "#16745a", fill: "#dbeee2" },
      { key: "reserve_kg", label: "储备阈值", color: "#a86128", dash: [5, 4] },
    ],
  },
};
const numberFormat = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 });
let activeScenario;
let scenarioId = "sunny";
let profile = "power";
let modelReady = false;
let scenarioOnce = null;
let analysisOnce = null;
let markers;

function node(tag, className, content) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (content !== undefined) element.textContent = content;
  return element;
}

function number(value) {
  return Number.isFinite(value) ? numberFormat.format(value) : "—";
}

function hour(value) {
  return String(value).padStart(2, "0") + ":00";
}

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options });
  const data = await response.json();
  if (!response.ok) {
    const message = data.error ?? data.detail;
    throw new Error(typeof message === "string" ? message : "服务返回错误（" + response.status + "）");
  }
  return data;
}

function updateButtons() {
  const disabled = !activeScenario || !modelReady || Boolean(analysisOnce);
  askButton.disabled = disabled;
  askButton.textContent = analysisOnce ? "分析中…" : "分析问题";
  suggestionButtons.forEach((button) => { button.disabled = disabled; });
}

async function refreshStatus() {
  const pill = byId("model-status");
  let status = "offline";
  let display = "模型服务暂不可用";
  try {
    const data = await api("/api/status");
    if (data.ready) {
      status = "ready";
      display = [data.model, data.mode].filter(Boolean).join(" · ");
      pill.title = data.device ? "推理设备：" + data.device : "";
    } else {
      status = "waiting";
      display = "模型加载中";
    }
    modelReady = Boolean(data.ready);
  } catch {
    modelReady = false;
  }
  pill.dataset.status = status;
  if (pill.lastElementChild.textContent !== display) pill.lastElementChild.textContent = display;
  updateButtons();
  if (!modelReady) setTimeout(refreshStatus, 3500);
}

function emptyAnswer(message, error = false) {
  const box = node("div", error ? "answer-empty error" : "answer-empty");
  const icon = node("span", "empty-icon", error ? "!" : "≋");
  icon.setAttribute("aria-hidden", "true");
  box.append(icon, node("p", "", message));
  answerSlot.replaceChildren(box);
}

function renderKpis(scenario) {
  const metrics = scenario?.metrics ?? {};
  const reserve = scenario?.limits?.hydrogen_reserve_kg;
  const lowInventory = Number.isFinite(metrics.hydrogen_min_kg) && metrics.hydrogen_min_kg < reserve;
  const values = [
    ["光伏峰值", metrics.pv_peak_kw, "kW", "全天最高光伏出力"],
    ["负荷峰值", metrics.load_peak_kw, "kW", "全天最高电负荷"],
    ["最低储氢量", metrics.hydrogen_min_kg, "kg", Number.isFinite(reserve) ? (lowInventory ? "低于 " : "储备阈值 ") + number(reserve) + " kg" : "全天最低时点库存", lowInventory],
    ["电网购电量", metrics.grid_energy_kwh, "kWh", "全天正向购电累计"],
  ];
  kpis.replaceChildren(...values.map(([label, value, unit, note, risk]) => {
    const card = node("article", "kpi-card");
    if (risk) card.dataset.risk = "true";
    const count = node("p", "kpi-value", number(value));
    count.append(node("span", "", unit));
    card.append(node("h2", "kpi-label", label), count, node("p", "kpi-note", note));
    return card;
  }));
}

function sampleValue(row, key) {
  return key === "reserve_kg" ? activeScenario?.limits?.hydrogen_reserve_kg : row[key];
}

function scaleFor(rows, config) {
  const values = rows.flatMap((row) => config.series.map(({ key }) => sampleValue(row, key))).filter(Number.isFinite);
  const high = Math.max(0, ...values);
  const low = Math.min(0, ...values);
  const roughStep = (high - low || 1) / 5;
  const magnitude = 10 ** Math.floor(Math.log10(roughStep));
  const unit = [1, 2, 2.5, 5, 10].map((value) => value * magnitude).find((value) => value >= roughStep);
  return {
    min: Math.floor(low / unit) * unit,
    max: Math.max(unit, Math.ceil(high / unit) * unit),
    step: unit,
  };
}

function drawChart(selected = null) {
  const { width, height } = chart.getBoundingClientRect();
  if (width <= 0 || height <= 0) return;
  const ratio = window.devicePixelRatio || 1;
  const pixelWidth = Math.round(width * ratio);
  const pixelHeight = Math.round(height * ratio);
  if (chart.width !== pixelWidth || chart.height !== pixelHeight) {
    chart.width = pixelWidth;
    chart.height = pixelHeight;
  }
  const ctx = chart.getContext("2d");
  if (!ctx) return;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, width, height);
  const rows = activeScenario?.series;
  if (!rows?.length) {
    markers = null;
    return;
  }

  const config = chartConfig[profile];
  const { min, max, step } = scaleFor(rows, config);
  const left = 48;
  const top = 27;
  const bottom = height - 33;
  const right = width - (width < 360 ? 19 : 24);
  const x = (index) => left + (right - left) * index / Math.max(1, rows.length - 1);
  const y = (value) => bottom - (bottom - top) * (value - min) / (max - min);
  markers = { x, rows };

  ctx.font = '12px system-ui, "Microsoft YaHei UI", sans-serif';
  ctx.fillStyle = "#4e685a";
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillText(config.unit, left, 11);
  ctx.textAlign = "right";
  for (let value = min; value <= max + step / 100; value += step) {
    const label = Math.abs(value) < step / 100 ? 0 : value;
    ctx.strokeStyle = label === 0 ? "#ccd9ce" : "#e6ece5";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(left, y(value));
    ctx.lineTo(right, y(value));
    ctx.stroke();
    ctx.fillText(number(label), left - 8, y(value));
  }

  ctx.textAlign = "center";
  const labelEvery = width < 400 ? 6 : 4;
  rows.forEach((row, index) => {
    const last = index === rows.length - 1;
    if (last || (index % labelEvery === 0 && index <= rows.length - 3)) ctx.fillText(hour(row.hour), x(index), bottom + 16);
  });

  for (const item of config.series) {
    const points = rows.map((row, index) => [x(index), sampleValue(row, item.key)]).filter(([, value]) => Number.isFinite(value));
    if (points.length < 2) continue;
    if (item.fill) {
      const gradient = ctx.createLinearGradient(0, top, 0, bottom);
      gradient.addColorStop(0, item.fill);
      gradient.addColorStop(1, "#f7faf580");
      ctx.fillStyle = gradient;
      ctx.beginPath();
      ctx.moveTo(points[0][0], y(0));
      points.forEach(([px, value]) => ctx.lineTo(px, y(value)));
      ctx.lineTo(points.at(-1)[0], y(0));
      ctx.closePath();
      ctx.fill();
    }
    ctx.beginPath();
    points.forEach(([px, value], index) => {
      if (index === 0) ctx.moveTo(px, y(value));
      else ctx.lineTo(px, y(value));
    });
    ctx.strokeStyle = item.color;
    ctx.lineWidth = 2.25;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.setLineDash(item.dash ?? []);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  if (selected === null) return;
  const position = x(selected);
  ctx.strokeStyle = "#93ab9e";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(position, top);
  ctx.lineTo(position, bottom);
  ctx.stroke();
  for (const item of config.series) {
    const value = sampleValue(rows[selected], item.key);
    if (!Number.isFinite(value)) continue;
    ctx.fillStyle = item.color;
    ctx.strokeStyle = "#fff";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.arc(position, y(value), 4, 0, 2 * Math.PI);
    ctx.fill();
    ctx.stroke();
  }
}

function renderProfile() {
  const config = chartConfig[profile];
  const rows = activeScenario?.series ?? [];
  byId("profile-subtitle").textContent = config.subtitle;
  const hasRows = rows.length > 0;
  byId("profile-switch").hidden = !hasRows;
  byId("profile-details").hidden = !hasRows;
  chartStatus.hidden = hasRows;
  chartTooltip.hidden = true;
  chart.setAttribute("aria-label", config.subtitle + "，单位 " + config.unit);
  byId("series-legend").replaceChildren(...config.series.map(({ label, color, dash }) => {
    const entry = node("span", "legend-entry");
    const keyLine = node("span", dash ? "legend-line dashed" : "legend-line");
    keyLine.style.setProperty("--series-color", color);
    keyLine.setAttribute("aria-hidden", "true");
    entry.append(keyLine, document.createTextNode(label));
    return entry;
  }));
  if (hasRows) {
    const names = ["时刻", ...config.series.map(({ label }) => label + " / " + config.unit)];
    const table = node("table");
    const heading = table.createTHead().insertRow();
    for (const name of names) {
      const column = node("th", "", name);
      column.scope = "col";
      heading.append(column);
    }
    const tbody = table.createTBody();
    for (const row of rows) {
      const tr = tbody.insertRow();
      const time = node("th", "", hour(row.hour));
      time.scope = "row";
      tr.append(time, ...config.series.map(({ key }) => node("td", "", number(sampleValue(row, key)))));
    }
    byId("profile-table").replaceChildren(table);
  }
  drawChart();
}

async function selectScenario(id) {
  scenarioId = id;
  scenarioButtons.forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.scenario === id)));
  scenarioOnce?.abort();
  analysisOnce?.abort();
  analysisOnce = null;
  activeScenario = null;
  const request = new AbortController();
  scenarioOnce = request;
  byId("scenario-description").textContent = "正在读取场景数据…";
  chartStatus.textContent = "正在读取曲线…";
  kpis.setAttribute("aria-busy", "true");
  askMessage.textContent = "";
  emptyAnswer("提交问题后，分析结果和数据依据会显示在这里。");
  renderKpis();
  renderProfile();
  updateButtons();
  try {
    const scenario = await api("/api/scenario?id=" + encodeURIComponent(id), { signal: request.signal });
    if (scenarioOnce !== request) return;
    activeScenario = scenario;
    byId("scenario-description").textContent = scenario.description;
    renderKpis(scenario);
    renderProfile();
  } catch (error) {
    if (request.signal.aborted) return;
    byId("scenario-description").textContent = "场景数据加载失败，点击场景重试。";
    chartStatus.textContent = "暂无可用曲线";
  } finally {
    if (scenarioOnce === request) {
      scenarioOnce = null;
      kpis.setAttribute("aria-busy", "false");
      updateButtons();
    }
  }
}

function renderAnswer(result) {
  const block = node("article", "answer");
  const header = node("div", "answer-meta");
  const latency = Number.isFinite(result.latency_ms) ? number(result.latency_ms) + " ms" : "";
  const metadata = [result.mode, result.device, latency].filter(Boolean).join(" · ");
  header.append(node("span", "intent-label", result.intent_label), node("span", "model-meta", metadata));
  block.append(header, node("p", "answer-summary", result.summary));
  if (result.details?.length) {
    const details = node("ul", "answer-details");
    details.append(...result.details.map((detail) => node("li", "", detail)));
    block.append(details);
  }
  if (result.evidence?.length) {
    block.append(node("h3", "evidence-title", "数据依据"));
    const evidence = node("dl", "evidence");
    for (const item of result.evidence) {
      const row = node("div", "evidence-row");
      row.append(node("dt", "", item.label), node("dd", "", item.value));
      if (item.context) row.append(node("dd", "evidence-context", item.context));
      evidence.append(row);
    }
    block.append(evidence);
  }
  if (result.source) block.append(node("p", "answer-source", result.source));
  answerSlot.replaceChildren(block);
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (askButton.disabled) return;
  const question = questionInput.value.trim();
  if (!question) {
    askMessage.textContent = "请输入一个运行问题。";
    questionInput.focus();
    return;
  }
  const request = new AbortController();
  analysisOnce = request;
  askMessage.textContent = "正在识别问题并读取场景数据…";
  emptyAnswer("分析进行中，请稍候。");
  updateButtons();
  try {
    const result = await api("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ scenario: scenarioId, question }),
      signal: request.signal,
    });
    if (analysisOnce !== request) return;
    renderAnswer(result);
  } catch (error) {
    if (request.signal.aborted) return;
    emptyAnswer("分析失败。" + error.message, true);
  } finally {
    if (analysisOnce === request) {
      analysisOnce = null;
      askMessage.textContent = "";
      updateButtons();
    }
  }
});

scenarioButtons.forEach((button) => button.addEventListener("click", () => selectScenario(button.dataset.scenario)));
profileButtons.forEach((button) => button.addEventListener("click", () => {
  profile = button.dataset.profile;
  profileButtons.forEach((option) => option.setAttribute("aria-pressed", String(option === button)));
  renderProfile();
}));

chart.addEventListener("pointermove", (event) => {
  if (!markers) return;
  const pointer = event.clientX - chart.getBoundingClientRect().left;
  const { x, rows } = markers;
  const closest = rows.reduce((best, row, index) => Math.abs(x(index) - pointer) < Math.abs(x(best) - pointer) ? index : best, 0);
  drawChart(closest);
  const row = rows[closest];
  const config = chartConfig[profile];
  const values = config.series.map(({ key, label }) => label + "  " + number(sampleValue(row, key)) + " " + config.unit);
  chartTooltip.replaceChildren(node("strong", "", hour(row.hour)), ...values.map((value) => node("div", "", value)));
  chartTooltip.hidden = false;
  const proposed = x(closest) + 12;
  const maximum = chart.clientWidth - chartTooltip.offsetWidth - 4;
  chartTooltip.style.left = Math.max(4, proposed <= maximum ? proposed : x(closest) - chartTooltip.offsetWidth - 12) + "px";
});
chart.addEventListener("pointerleave", () => {
  chartTooltip.hidden = true;
  drawChart();
});
new ResizeObserver(() => {
  chartTooltip.hidden = true;
  drawChart();
}).observe(chart);

selectScenario(scenarioId);
refreshStatus();
