import { api } from "../api.js";
import { h } from "../dom.js";
import { formatDate, language, t } from "../i18n.js";

export function mountKnowledge(root) {
  let status = null;
  let reindexJob = null;
  let timer = null;
  const body = h("div", {});
  const message = h("p", { class: "notice", role: "status", hidden: true });

  const force = h("input", { type: "checkbox", id: "force" });
  const button = h("button", { type: "button", class: "btn btn-primary" });
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      reindexJob = (await api.reindex(force.checked, language())).job_id;
      poll();
    } catch {
      message.textContent = t("common.error");
      message.hidden = false;
      button.disabled = false;
    }
  });

  function stat(label, value) {
    return h("div", { class: "stat" }, h("span", { class: "stat-value" }, value ?? "—"), h("span", { class: "muted small" }, label));
  }

  function render() {
    const stores = Object.entries(status?.stores || {});
    button.textContent = reindexJob ? t("kb.reindexing") : t("kb.reindex");
    button.disabled = Boolean(reindexJob);
    body.replaceChildren(
      h(
        "div",
        { class: "stats" },
        stat(t("kb.chunks"), status?.chunks || null),
        stat(t("kb.documents"), status?.documents || null),
        stat(t("kb.version"), status?.version),
        stat(t("kb.model"), status?.embedding_model),
      ),
      h("p", { class: "muted small" }, `${t("kb.updated")}: ${status?.updated_at ? formatDate(status.updated_at) : t("kb.never")}`),
      h("h3", {}, t("kb.stores")),
      stores.length
        ? h(
            "ul",
            { class: "stores" },
            ...stores.map(([name, s]) =>
              h(
                "li",
                { class: "store" },
                h("span", { class: `dot ${s.ok ? "dot-ok" : "dot-bad"}` }),
                h("strong", {}, name),
                h("span", { class: "muted" }, s.ok ? `${t("kb.store.ok")} · ${s.count} ${t("kb.vectors")}` : `${t("kb.store.error")}${s.error ? `: ${s.error}` : ""}`),
              ),
            ),
          )
        : h("p", { class: "empty" }, t("kb.empty")),
    );
  }

  async function poll() {
    clearTimeout(timer);
    try {
      if (reindexJob) {
        const job = await api.task(reindexJob);
        if (job.status === "DONE" || job.status === "FAILED") {
          message.textContent = job.status === "DONE" ? `${t("kb.reindexed")} ${job.result || ""}` : `${t("tasks.error")}: ${job.error || ""}`;
          message.hidden = false;
          reindexJob = null;
        }
      }
      status = await api.kbStatus();
      render();
    } catch { /* siguiente ciclo */ }
    if (document.body.contains(root)) timer = setTimeout(poll, reindexJob ? 1500 : 6000);
  }

  root.replaceChildren(
    h(
      "section",
      { class: "card stack" },
      h("h2", {}, t("kb.title")),
      body,
      message,
      h("div", { class: "actions" }, h("label", { class: "check", for: "force" }, force, t("kb.force")), button),
    ),
  );
  render();
  poll();
  return { render, stop: () => clearTimeout(timer) };
}