const STORAGE_KEY = "ops.theme";

export function theme() {
  return document.documentElement.dataset.theme;
}

export function initTheme() {
  const saved = localStorage.getItem(STORAGE_KEY);
  const preferred = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  document.documentElement.dataset.theme = saved || preferred;
}

export function toggleTheme() {
  const next = theme() === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  localStorage.setItem(STORAGE_KEY, next);
  return next;
}