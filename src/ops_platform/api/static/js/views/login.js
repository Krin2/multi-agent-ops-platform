import { ApiError, api, session } from "../api.js";
import { languageSelector, themeToggle } from "../controls.js";
import { h } from "../dom.js";
import { applyStatic, onLanguageChange, t } from "../i18n.js";

const DEMO_LABELS = { admin: "login.demo.admin", user: "login.demo.user" };

export async function renderLogin(root, onLoggedIn) {
  const error = h("p", { class: "form-error", role: "alert", hidden: true });
  const email = h("input", {
    id: "email", type: "email", required: true, autocomplete: "username",
  });
  const password = h("input", {
    id: "password", type: "password", required: true, autocomplete: "current-password",
  });
  const submit = h("button", { type: "submit", class: "btn btn-primary btn-block" });
  const demoBox = h("div", { class: "demo", hidden: true });
  const labels = {
    email: h("label", { for: "email" }),
    password: h("label", { for: "password" }),
  };
  const title = h("h1", {});
  const subtitle = h("p", { class: "muted" });
  const demoTitle = h("h2", { class: "demo-title" });
  const demoHint = h("p", { class: "muted small" });
  const demoButtons = h("div", { class: "demo-buttons" });
  demoBox.append(demoTitle, demoHint, demoButtons);

  async function signIn(mail, pass) {
    submit.disabled = true;
    error.hidden = true;
    try {
      session.set(await api.login(mail, pass));
      onLoggedIn();
    } catch (e) {
      error.textContent = e instanceof ApiError && e.status === 0 ? t("login.network") : t("login.error");
      error.hidden = false;
    } finally {
      submit.disabled = false;
    }
  }

  const form = h(
    "form",
    { class: "stack", onSubmit: (e) => { e.preventDefault(); signIn(email.value.trim(), password.value); } },
    h("div", { class: "field" }, labels.email, email),
    h("div", { class: "field" }, labels.password, password),
    error,
    submit,
  );

  const labelsFor = () => {
    title.textContent = t("login.title");
    subtitle.textContent = t("login.subtitle");
    labels.email.textContent = t("login.email");
    labels.password.textContent = t("login.password");
    submit.textContent = t("login.submit");
    demoTitle.textContent = t("login.demo.title");
    demoHint.textContent = t("login.demo.hint");
    demoButtons.querySelectorAll("button").forEach((b) => (b.textContent = t(DEMO_LABELS[b.dataset.role])));
    error.hidden = true;
    applyStatic(root);
  };

  root.replaceChildren(
    h(
      "main",
      { class: "login" },
      h("div", { class: "login-tools" }, languageSelector(), themeToggle()),
      h(
        "section",
        { class: "card login-card" },
        h("div", { class: "brand brand-large" }, h("img", { src: "/ui/favicon.svg", alt: "", class: "brand-mark" }), h("span", { "data-i18n": "app.name" })),
        title, subtitle, form, demoBox,
      ),
    ),
  );

  try {
    const accounts = await api.demoAccounts();
    if (accounts.length) {
      demoBox.hidden = false;
      for (const account of accounts) {
        demoButtons.append(
          h("button", {
            type: "button",
            class: `btn btn-outline demo-${account.role}`,
            dataset: { role: account.role },
            onClick: () => signIn(account.email, account.password),
          }),
        );
      }
    }
  } catch { /* sin cuentas demo: el login funciona igual */ }

  labelsFor();
  applyStatic(root);
  const stop = onLanguageChange(labelsFor);
  return stop;
}