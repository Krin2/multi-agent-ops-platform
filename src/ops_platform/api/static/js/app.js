import { api, session, setUnauthorizedHandler } from "./api.js";
import { languageSelector, themeToggle } from "./controls.js";
import { h } from "./dom.js";
import { initLanguage, onLanguageChange, t } from "./i18n.js";
import { initTheme } from "./theme.js";
import { mountApprovals } from "./views/approvals.js";
import { mountKnowledge } from "./views/knowledge.js";
import { renderLogin } from "./views/login.js";
import { mountTasks } from "./views/tasks.js";

const root = document.getElementById("app");
const VIEWS = [
  { id: "tasks", label: "nav.tasks", mount: mountTasks, admin: false },
  { id: "approvals", label: "nav.approvals", mount: mountApprovals, admin: true },
  { id: "knowledge", label: "nav.knowledge", mount: mountKnowledge, admin: true },
];

let active = null; // vista montada: { stop }
let stopLogin = null;
let unsubscribeLanguage = null;

function currentViewId() {
  const id = location.hash.replace("#/", "");
  const allowed = VIEWS.filter((v) => !v.admin || session.role === "admin");
  return allowed.some((v) => v.id === id) ? id : "tasks";
}

function showApp() {
  stopLogin?.();
  const isAdmin = session.role === "admin";
  const content = h("main", { class: "content", id: "view" });
  const nav = h("nav", { class: "nav", "aria-label": "principal" });

  function mountView() {
    active?.stop?.();
    const view = VIEWS.find((v) => v.id === currentViewId());
    nav.replaceChildren(
      ...VIEWS.filter((v) => !v.admin || isAdmin).map((v) =>
        h("a", { href: `#/${v.id}`, class: v.id === view.id ? "nav-link active" : "nav-link", "aria-current": v.id === view.id ? "page" : null }, t(v.label)),
      ),
    );
    active = view.mount(content);
  }

  const logout = h("button", { type: "button", class: "btn btn-ghost", onClick: signOut }, t("nav.logout"));
  const role = h("span", { class: `badge badge-role-${session.role}` }, t(`role.${session.role}`));
  const header = h(
    "header",
    { class: "topbar" },
    h("div", { class: "brand" }, h("img", { src: "/ui/favicon.svg", alt: "", class: "brand-mark" }), h("span", {}, t("app.name"))),
    nav,
    h("div", { class: "topbar-tools" }, role, languageSelector(), themeToggle(), logout),
  );

  root.replaceChildren(header, content);
  mountView();
  window.onhashchange = mountView;
  unsubscribeLanguage?.();
  unsubscribeLanguage = onLanguageChange(() => {
    logout.textContent = t("nav.logout");
    role.textContent = t(`role.${session.role}`);
    header.querySelector(".brand span").textContent = t("app.name");
    mountView();
  });
}

async function showLogin() {
  active?.stop?.();
  active = null;
  unsubscribeLanguage?.();
  unsubscribeLanguage = null;
  window.onhashchange = null;
  stopLogin = await renderLogin(root, showApp);
}

function signOut() {
  session.clear();
  showLogin();
}

setUnauthorizedHandler(() => {
  session.clear();
  showLogin();
});

initTheme();
await initLanguage();
if (session.token) {
  try {
    await api.tasks(); // valida el token guardado
    showApp();
  } catch {
    session.clear();
    await showLogin();
  }
} else {
  await showLogin();
}