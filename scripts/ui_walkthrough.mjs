// Recorrido de la interfaz con Chrome (protocolo CDP) para generar capturas reproducibles.
//
//   node scripts/ui_walkthrough.mjs <carpeta-de-salida> [url-base]
//
// Requiere la API y el worker en marcha, y las cuentas demo definidas. Usa un perfil temporal de
// Chrome y no guarda ni imprime credenciales: los botones de acceso rápido las toman de la API.
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const OUT = process.argv[2] ?? "docs/screenshots";
const BASE = process.argv[3] ?? "http://localhost:8000";
const CHROME =
  process.env.CHROME_PATH ?? "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const PORT = 9333;
mkdirSync(OUT, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const profile = mkdtempSync(join(tmpdir(), "ops-ui-"));
const chrome = spawn(CHROME, [
  "--headless=new", "--disable-gpu", "--no-sandbox", `--user-data-dir=${profile}`,
  `--remote-debugging-port=${PORT}`, "--window-size=1280,860", "about:blank",
], { stdio: "ignore" });

async function target() {
  for (let i = 0; i < 50; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${PORT}/json`)).json();
      const page = list.find((t) => t.type === "page");
      if (page) return page.webSocketDebuggerUrl;
    } catch { /* Chrome aún arranca */ }
    await sleep(200);
  }
  throw new Error("Chrome no respondió");
}

const ws = new WebSocket(await target());
await new Promise((r) => (ws.onopen = r));
let nextId = 0;
const pending = new Map();
ws.onmessage = (event) => {
  const msg = JSON.parse(event.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
};
const send = (method, params = {}) =>
  new Promise((resolve, reject) => {
    const id = ++nextId;
    pending.set(id, (m) => (m.error ? reject(new Error(m.error.message)) : resolve(m.result)));
    ws.send(JSON.stringify({ id, method, params }));
  });

const js = async (expression) => {
  const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.text + " " + expression.slice(0, 80));
  return r.result.value;
};
const waitFor = async (expression, timeout = 20000) => {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    if (await js(`Boolean(${expression})`)) return;
    await sleep(300);
  }
  throw new Error(`Tiempo agotado esperando: ${expression}`);
};
const shot = async (name) => {
  await sleep(400);
  const { data } = await send("Page.captureScreenshot", { format: "png" });
  writeFileSync(join(OUT, `${name}.png`), Buffer.from(data, "base64"));
  console.log("captura", name);
};
const click = (selector) => js(`document.querySelector(${JSON.stringify(selector)}).click()`);
const goto = async (url) => {
  await send("Page.navigate", { url });
  await sleep(1200);
};

await send("Page.enable");
await send("Emulation.setDeviceMetricsOverride", {
  width: 1280, height: 860, deviceScaleFactor: 1, mobile: false,
});

async function signInAs(role) {
  await goto(`${BASE}/ui/`);
  await waitFor(`document.querySelector('.demo-${role}')`);
  await click(`.demo-${role}`);
  await waitFor("document.querySelector('.topbar')");
}
async function submitQuery(exampleIndex) {
  await js(`document.querySelectorAll('.chip')[${exampleIndex}].click()`);
  await click("form.card button[type=submit]");
  await waitFor("document.querySelector('.job')");
}
const setPrefs = (theme, lang) =>
  js(`localStorage.setItem('ops.theme','${theme}'); localStorage.setItem('ops.lang','${lang}')`);

try {
  // 1. Login, tema claro, español
  await goto(`${BASE}/ui/`);
  await setPrefs("light", "es");
  await goto(`${BASE}/ui/`);
  await waitFor("document.querySelector('.demo-admin')");
  await shot("01-login-es-claro");

  // 2. Selector de idioma abierto
  await click(".lang-button");
  await shot("02-selector-idioma");

  // 3. Usuario: envía una consulta y espera la respuesta
  await signInAs("user");
  await submitQuery(0);
  await shot("03-usuario-consulta-en-curso");
  await waitFor("document.querySelector('.badge-done')", 240000);
  await shot("04-usuario-respuesta-es-claro");

  // 4. Tema oscuro e inglés
  await click(".topbar-tools .btn-icon");
  await click(".lang-button");
  await js("document.querySelectorAll('.lang-option')[1].click()");
  await sleep(800);
  await shot("05-usuario-en-oscuro");

  // 5. Admin: pide una orden y la aprueba
  await js("sessionStorage.clear()");
  await setPrefs("light", "es");
  await signInAs("admin");
  await submitQuery(2);
  await waitFor("document.querySelector('.badge-waiting_approval')", 240000);
  await shot("06-admin-tarea-espera-aprobacion");
  await goto(`${BASE}/ui/#/approvals`);
  await js("location.reload()");
  await waitFor("document.querySelector('.approval')");
  await shot("07-admin-aprobaciones");
  await click(".approval .btn-primary");
  await sleep(1500);
  await goto(`${BASE}/ui/#/tasks`);
  await js("location.reload()");
  await waitFor("document.querySelector('.badge-done')", 120000);
  await js("document.querySelector('.job').open = true");
  await shot("08-admin-orden-emitida");

  // 6. Base de conocimiento
  await js("location.hash = '#/knowledge'");
  await waitFor("document.querySelector('.stats')");
  await sleep(1500);
  await shot("09-admin-conocimiento");
} finally {
  ws.close();
  chrome.kill();
}
