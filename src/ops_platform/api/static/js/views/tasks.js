import { api, session } from "../api.js";
import { h } from "../dom.js";
import { formatDate, formatMoney, language, t } from "../i18n.js";

const ACTIVE = new Set(["PENDING", "RUNNING"]);
const POLL_MS = 2500;

export function statusBadge(status) {
  return h("span", { class: `badge badge-${status.toLowerCase()}` }, t(`status.${status}`));
}

function jobCard(job, isAdmin, openIds, newest) {
  const details = h(
    "details",
    { class: "job", open: openIds.has(job.job_id) || ACTIVE.has(job.status) || (newest && !openIds.size), dataset: { id: job.job_id } },
    h(
      "summary",
      {},
      h("span", { class: "job-query" }, job.query),
      statusBadge(job.status),
    ),
  );
  const meta = [`${t("tasks.created")}: ${formatDate(job.created_at)}`];
  if (isAdmin && job.owner_id) meta.push(`${t("tasks.owner")}: ${job.owner_id.slice(0, 8)}`);
  details.append(h("p", { class: "muted small" }, meta.join(" · ")));
  if (ACTIVE.has(job.status)) details.append(h("p", { class: "progress" }, t("tasks.running")));
  if (job.status === "WAITING_APPROVAL") details.append(h("p", { class: "notice" }, t("tasks.waiting")));
  if (job.result) details.append(h("h3", {}, t("tasks.result")), h("div", { class: "answer" }, job.result));
  if (job.order) {
    details.append(
      h("h3", {}, t("tasks.order")),
      h("p", {}, `${job.order.order_id} · ${job.order.quantity} × ${job.order.product} · ${formatMoney(job.order.total_cost_usd)}`),
    );
  }
  if (job.error) details.append(h("h3", {}, t("tasks.error")), h("p", { class: "form-error" }, job.error));
  return details;
}

export function mountTasks(root) {
  const isAdmin = session.role === "admin";
  const openIds = new Set();
  let timer = null;
  let jobs = [];

  const textarea = h("textarea", { id: "query", rows: 3, maxlength: 2000, required: true, "data-i18n-placeholder": "tasks.placeholder" });
  const send = h("button", { type: "submit", class: "btn btn-primary" }, t("tasks.send"));
  const examples = h(
    "div",
    { class: "chips" },
    ...["tasks.example1", "tasks.example2", "tasks.example3"].map((key) =>
      h(
        "button",
        {
          type: "button",
          class: key === "tasks.example3" ? "chip chip-approval" : "chip",
          title: key === "tasks.example3" ? t("tasks.exampleApproval") : undefined,
          onClick: () => { textarea.value = t(key); textarea.focus(); },
        },
        key === "tasks.example3" ? h("span", { class: "chip-tag" }, t("tasks.tagApproval")) : null,
        t(key),
      ),
    ),
  );
  textarea.setAttribute("placeholder", t("tasks.placeholder"));
  const error = h("p", { class: "form-error", role: "alert", hidden: true });
  const list = h("div", { class: "jobs", "aria-live": "polite" });

  const form = h(
    "form",
    {
      class: "card stack",
      onSubmit: async (event) => {
        event.preventDefault();
        const query = textarea.value.trim();
        if (query.length < 3) return;
        send.disabled = true;
        error.hidden = true;
        try {
          await api.createTask(query, language());
          textarea.value = "";
          await refresh();
        } catch {
          error.textContent = t("common.error");
          error.hidden = false;
        } finally {
          send.disabled = false;
        }
      },
    },
    h("h2", {}, t("tasks.new")),
    textarea,
    h("p", { class: "muted small" }, t("tasks.examples")),
    examples,
    error,
    h("div", { class: "actions" }, send),
  );

  const title = h("h2", {}, isAdmin ? t("tasks.list.all") : t("tasks.list.mine"));

  function render() {
    list.querySelectorAll("details[open]").forEach((d) => openIds.add(d.dataset.id));
    list.querySelectorAll("details:not([open])").forEach((d) => openIds.delete(d.dataset.id));
    list.replaceChildren(
      ...(jobs.length
        ? jobs.map((job, index) => jobCard(job, isAdmin, openIds, index === 0))
        : [h("p", { class: "empty" }, t("tasks.empty"))]),
    );
  }

  async function refresh() {
    try {
      jobs = await api.tasks();
      render();
    } catch { /* se reintenta en el siguiente ciclo */ }
    clearTimeout(timer);
    if (document.body.contains(root)) {
      timer = setTimeout(refresh, jobs.some((j) => ACTIVE.has(j.status)) ? POLL_MS : POLL_MS * 4);
    }
  }

  root.replaceChildren(h("div", { class: "grid" }, form, h("section", {}, title, list)));
  refresh();
  return { render, stop: () => clearTimeout(timer) };
}