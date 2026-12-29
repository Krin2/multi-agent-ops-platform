// Evidencia de trazas: para cada job del reporte e2e, busca su traza en Phoenix, la captura con
// Chrome (CDP) y calcula tokens y duración. Escribe docs/evidence/e2e.md.
//
//   node scripts/phoenix_evidence.mjs <reporte.json> [salida=docs/evidence] [phoenix=http://localhost:6006]
//
// El reporte lo genera `E2E_REPORT=<archivo> pytest -m e2e tests/e2e`.
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [reportPath, OUT = "docs/evidence", PHOENIX = "http://localhost:6006"] = process.argv.slice(2);
if (!reportPath) throw new Error("Uso: node scripts/phoenix_evidence.mjs <reporte.json>");
const PROJECT = process.env.PHOENIX_PROJECT_NAME ?? "multi-agent-ops-platform";
const CHROME =
  process.env.CHROME_PATH ?? "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const PORT = 9334;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
mkdirSync(join(OUT, "traces"), { recursive: true });

const report = JSON.parse(readFileSync(reportPath, "utf-8"));
const projects = (await (await fetch(`${PHOENIX}/v1/projects`)).json()).data;
const project = projects.find((p) => p.name === PROJECT);
if (!project) throw new Error(`No existe el proyecto ${PROJECT} en Phoenix`);

async function allSpans() {
  const spans = [];
  let cursor = "";
  do {
    const url = `${PHOENIX}/v1/projects/${PROJECT}/spans?limit=1000${cursor ? `&cursor=${cursor}` : ""}`;
    const page = await (await fetch(url)).json();
    spans.push(...page.data);
    cursor = page.next_cursor ?? "";
  } while (cursor);
  return spans;
}
const spans = await allSpans();
const attr = (span, key) => span.attributes?.[key];

// Precios en USD por millón de tokens, por modelo: LLM_PRICES='{"modelo":[entrada,salida]}'
// (el mismo formato que usa el worker). Sin precios la tabla dice "n/d": nunca se estima un costo.
const PRICES = process.env.LLM_PRICES ? JSON.parse(process.env.LLM_PRICES) : {};

function costOf(root, inTrace) {
  const recorded = attr(root, "job.cost_usd"); // lo registra el worker cuando hay precios
  if (recorded != null) return Number(recorded);
  let total = 0;
  let priced = false;
  for (const s of inTrace.filter((s) => s.span_kind === "LLM")) {
    const price = PRICES[attr(s, "llm.model_name")];
    if (!price) continue;
    priced = true;
    total += ((Number(attr(s, "llm.token_count.prompt")) || 0) * price[0] +
      (Number(attr(s, "llm.token_count.completion")) || 0) * price[1]) / 1_000_000;
  }
  return priced ? total : null;
}

function summarize(jobId) {
  const roots = spans
    .filter((s) => s.name === "job" && attr(s, "job.id") === jobId)
    .sort((a, b) => a.start_time.localeCompare(b.start_time));
  return roots.map((root) => {
    const inTrace = spans.filter((s) => s.context.trace_id === root.context.trace_id);
    const tokens = (key) =>
      inTrace.reduce((sum, s) => sum + (Number(attr(s, key)) || 0), 0);
    return {
      traceId: root.context.trace_id,
      kind: attr(root, "job.kind"),
      seconds: ((Date.parse(root.end_time) - Date.parse(root.start_time)) / 1000).toFixed(1),
      spans: inTrace.length,
      llmCalls: inTrace.filter((s) => s.span_kind === "LLM").length,
      toolCalls: inTrace.filter((s) => s.span_kind === "TOOL").length,
      promptTokens: tokens("llm.token_count.prompt"),
      completionTokens: tokens("llm.token_count.completion"),
      costUsd: costOf(root, inTrace),
    };
  });
}

// --- Chrome por CDP ---
const profile = mkdtempSync(join(tmpdir(), "ops-phx-"));
const chrome = spawn(CHROME, [
  "--headless=new", "--disable-gpu", "--no-sandbox", `--user-data-dir=${profile}`,
  `--remote-debugging-port=${PORT}`, "about:blank",
], { stdio: "ignore" });
let ws, nextId = 0;
const pending = new Map();
async function connect() {
  for (let i = 0; i < 50; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json();
      const page = list.find((t) => t.type === "page");
      if (page) break;
    } catch { /* arrancando */ }
    await sleep(200);
  }
  const list = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json();
  ws = new WebSocket(list.find((t) => t.type === "page").webSocketDebuggerUrl);
  await new Promise((r) => (ws.onopen = r));
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
  };
}
const send = (method, params = {}) =>
  new Promise((resolve, reject) => {
    const id = ++nextId;
    pending.set(id, (m) => (m.error ? reject(new Error(m.error.message)) : resolve(m.result)));
    ws.send(JSON.stringify({ id, method, params }));
  });

const rows = [];
try {
  await connect();
  await send("Page.enable");
  await send("Emulation.setDeviceMetricsOverride", {
    width: 1600, height: 950, deviceScaleFactor: 1, mobile: false,
  });
  for (const [index, item] of report.entries()) {
    const traces = summarize(item.job_id);
    const files = [];
    for (const trace of traces) {
      const name = `${index + 1}-${trace.kind}-${trace.traceId.slice(0, 8)}.png`;
      await send("Page.navigate", { url: `${PHOENIX}/projects/${project.id}/traces/${trace.traceId}` });
      await sleep(7000);
      const { data } = await send("Page.captureScreenshot", { format: "png" });
      writeFileSync(join(OUT, "traces", name), Buffer.from(data, "base64"));
      files.push({ name, ...trace });
      console.log("traza", name);
    }
    rows.push({ ...item, traces: files });
  }
} finally {
  ws?.close();
  chrome.kill();
}

const lines = [
  "# Evidencia end-to-end",
  "",
  "Cinco recorridos reales contra la pila completa (API, worker, Redis Stack, Pinecone, OpenAI y",
  "Phoenix). Se generan con `E2E_REPORT=reporte.json pytest -m e2e tests/e2e` y",
  "`node scripts/phoenix_evidence.mjs reporte.json`.",
  "",
  "| # | Escenario | Estado | Duración | Llamadas LLM | Herramientas | Tokens (entrada / salida) | Costo (USD) |",
  "|---|---|---|---:|---:|---:|---:|---:|",
];
let grandTotal = 0;
let allPriced = rows.length > 0;
rows.forEach((r, i) => {
  const sum = (key) => r.traces.reduce((s, t) => s + t[key], 0);
  const costs = r.traces.map((t) => t.costUsd);
  const priced = costs.length > 0 && costs.every((c) => c != null);
  const cost = priced ? costs.reduce((s, c) => s + c, 0) : null;
  allPriced &&= priced;
  grandTotal += cost ?? 0;
  lines.push(
    `| ${i + 1} | ${r.scenario} | ${r.status} | ${r.seconds} s | ${sum("llmCalls")} | ${sum("toolCalls")} | ${sum("promptTokens")} / ${sum("completionTokens")} | ${cost == null ? "n/d" : cost.toFixed(4)} |`,
  );
});
lines.push(
  "",
  allPriced
    ? `Costo total de los ${rows.length} recorridos: **${grandTotal.toFixed(4)} USD**, calculado con los precios de \`LLM_PRICES\` (USD por millón de tokens).`
    : "Costo: n/d. Define `LLM_PRICES` (USD por millón de tokens, por modelo) para calcularlo; no se estima sin precios.",
);
rows.forEach((r, i) => {
  lines.push("", `## ${i + 1}. ${r.scenario}`, "", `**Consulta:** ${r.query}`, "");
  lines.push("**Respuesta:**", "", ...(r.result ?? "").split("\n").map((l) => `> ${l}`), "");
  if (r.order) {
    lines.push(`**Orden emitida:** ${r.order.order_id} · ${r.order.quantity} × ${r.order.product} · ${r.order.total_cost_usd} USD`, "");
  }
  for (const t of r.traces) {
    lines.push(
      `**Traza (${t.kind === "resume" ? "reanudación tras la aprobación" : "ejecución"}):** ${t.spans} spans, ${t.llmCalls} llamadas al LLM, ${t.toolCalls} herramientas, ${t.seconds} s.`,
      "",
      `![Traza ${i + 1} en Phoenix](traces/${t.name})`,
      "",
    );
  }
});
writeFileSync(join(OUT, "e2e.md"), lines.join("\n") + "\n");
console.log("evidencia escrita en", join(OUT, "e2e.md"));
