import { api, session } from "../api.js";
import { h } from "../dom.js";
import { formatDate, formatMoney, language, t } from "../i18n.js";

const ACTIVE = new Set(["PENDING", "RUNNING"]);
const POLL_MS = 2500;

export function statusBadge(status) {
  return h("span", { class: `badge badge-${status.toLowerCase()}` }, t(`status.${status}`));
}

const FOLLOW_UP = new Set(["DONE", "REJECTED"]);

function usageLine(usage) {
  if (!usage || !usage.total_tokens) return null;
  const parts = [`${t("tasks.tokens")}: ${usage.input_tokens.toLocaleString(language())} → ${usage.output_tokens.toLocaleString(language())}`];
  if (usage.cost_usd != null) parts.push(`${t("tasks.cost")}: ${formatMoney(usage.cost_usd)}`);
  return parts.join(" · ");
}

function jobCard(job, isAdmin, openIds, newest, ctx) {
  const details = h(
    "details",
    { class: "job", open: openIds.has(job.job_id) || ACTIVE.has(job.status) || (newest && !openIds.size), dataset: { id: job.job_id } },
    h(
      "summary",
      {},
      h("span", { class: "job-query" }, job.query),
      (ctx.threadSizes.get(job.conversation_id) || 0) > 1
        ? h("span", { class: "badge badge-thread", title: t("tasks.thread") }, "↳")
        : null,
      statusBadge(job.status),
    ),
  );
  const meta = [`${t("tasks.created")}: ${formatDate(job.created_at)}`];
  if (isAdmin && job.owner_id) meta.push(`${t("tasks.owner")}: ${job.owner_id.slice(0, 8)}`);
  const usage = usageLine(job.usage);
  if (usage) meta.push(usage);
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
  if (FOLLOW_UP.has(job.status) && job.conversation_id && job.owner_id === ctx.myId) {
    details.append(
      h(
        "div",
        { class: "actions" },
        h("button", { type: "button", class: "btn btn-outline", onClick: () => ctx.followUp(job) }, t("tasks.followUp")),
      ),
    );
  }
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

  // Conversación activa: las consultas nuevas se envían con su id y ven el contexto anterior.
  let conversation = null; // { id, title }
  let myId = null;
  const banner = h("div", { class: "notice thread-banner", hidden: true });

  function showBanner() {
    banner.hidden = !conversation;
    if (!conversation) return;
    banner.replaceChildren(
      h("span", {}, `${t("tasks.followingUp")}: ${conversation.title}`),
      h("button", { type: "button", class: "btn btn-ghost", onClick: () => { conversation = null; showBanner(); } }, t("tasks.newTopic")),
    );
  }

  function followUp(job) {
    conversation = { id: job.conversation_id, title: job.query };
    showBanner();
    textarea.focus();
  }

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
          await api.createTask(query, language(), conversation?.id);
          textarea.value = "";
          await refresh();
        } catch (e) {
          error.textContent = e.status === 409 ? t("tasks.busy") : t("common.error");
          error.hidden = false;
        } finally {
          send.disabled = false;
        }
      },
    },
    h("h2", {}, t("tasks.new")),
    banner,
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
    const threadSizes = new Map();
    for (const job of jobs) threadSizes.set(job.conversation_id, (threadSizes.get(job.conversation_id) || 0) + 1);
    const ctx = { myId, followUp, threadSizes };
    list.replaceChildren(
      ...(jobs.length
        ? jobs.map((job, index) => jobCard(job, isAdmin, openIds, index === 0, ctx))
        : [h("p", { class: "empty" }, t("tasks.empty"))]),
    );
    showBanner();
  }

  async function refresh() {
    try {
      if (!myId) myId = (await api.me()).id;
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