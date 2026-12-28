// Internacionalización. Para añadir un idioma: crear i18n/<codigo>.json, una bandera en
// flags/<bandera>.svg y una entrada en LANGUAGES. No hay nada más que tocar.
export const LANGUAGES = [
  { code: "es", name: "Español", flag: "es" },
  { code: "en", name: "English", flag: "gb" },
];
export const DEFAULT_LANGUAGE = "es";
const STORAGE_KEY = "ops.lang";

let current = DEFAULT_LANGUAGE;
let messages = {};
const listeners = new Set();

export function language() {
  return current;
}

export function languageInfo(code = current) {
  return LANGUAGES.find((l) => l.code === code) || LANGUAGES[0];
}

/** Traduce una clave; `{nombre}` se reemplaza con `params`. Si falta, devuelve la clave. */
export function t(key, params = {}) {
  const text = messages[key] ?? key;
  return text.replace(/\{(\w+)\}/g, (_, name) => params[name] ?? "");
}

export function onLanguageChange(callback) {
  listeners.add(callback);
  return () => listeners.delete(callback);
}

export async function setLanguage(code) {
  if (!LANGUAGES.some((l) => l.code === code)) code = DEFAULT_LANGUAGE;
  const response = await fetch(`/ui/i18n/${code}.json`);
  messages = await response.json();
  current = code;
  localStorage.setItem(STORAGE_KEY, code);
  document.documentElement.lang = code;
  applyStatic();
  listeners.forEach((callback) => callback(code));
}

export async function initLanguage() {
  await setLanguage(localStorage.getItem(STORAGE_KEY) || DEFAULT_LANGUAGE);
}

/** Traduce los nodos estáticos marcados con data-i18n / data-i18n-placeholder / -title. */
export function applyStatic(root = document) {
  root.querySelectorAll("[data-i18n]").forEach((n) => (n.textContent = t(n.dataset.i18n)));
  root.querySelectorAll("[data-i18n-placeholder]").forEach((n) =>
    n.setAttribute("placeholder", t(n.dataset.i18nPlaceholder)),
  );
  root.querySelectorAll("[data-i18n-title]").forEach((n) => {
    n.setAttribute("title", t(n.dataset.i18nTitle));
    n.setAttribute("aria-label", t(n.dataset.i18nTitle));
  });
  document.title = `${t("app.name")} · ${t("app.tagline")}`;
}

export function formatDate(iso) {
  if (!iso) return "";
  return new Intl.DateTimeFormat(current, { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(iso),
  );
}

export function formatMoney(value) {
  return new Intl.NumberFormat(current, { style: "currency", currency: "USD" }).format(value);
}