import { api } from "../api.js";
import { h } from "../dom.js";
import { formatDate, formatMoney, t } from "../i18n.js";

function field(label, value) {
  return h("div", { class: "kv" }, h("dt", {}, label), h("dd", {}, value));
}

export function mountApprovals(root) {
  let timer = null;
  let jobs = [];
  const list = h("div", { class: "jobs" });
  const notice = h("p", { class: "notice", role: "status", hidden: true });

  function card(job) {
    const proposal = job.pending_approval?.proposal || {};
    const comment = h("input", { type: "text", maxlength: 500, "aria-label": t("approvals.comment"), placeholder: t("approvals.comment") });
    const decide = async (approved) => {
      buttons.forEach((b) => (b.disabled = true));
      try {
        await api.approve(job.job_id, approved, comment.value.trim());
        notice.textContent = t("approvals.sent");
        notice.hidden = false;
        await refresh();
      } catch {
        notice.textContent = t("common.error");
        notice.hidden = false;
        buttons.forEach((b) => (b.disabled = false));
      }
    };
    const approve = h("button", { type: "button", class: "btn btn-primary", onClick: () => decide(true) }, t("approvals.approve"));
    const reject = h("button", { type: "button", class: "btn btn-danger", onClick: () => decide(false) }, t("approvals.reject"));
    const buttons = [approve, reject];
    return h(
      "article",
      { class: "card approval" },
      h("p", { class: "muted small" }, `${formatDate(job.created_at)} · ${job.job_id.slice(0, 8)}`),
      h("p", { class: "job-query" }, job.query),
      h("p", { class: "notice" }, `${t("approvals.reason")}: ${t("approvals.reasonText", { total: formatMoney(proposal.total_cost_usd ?? 0) })}`),
      h(
        "dl",
        { class: "kvs" },
        field(t("approvals.product"), proposal.product),
        field(t("approvals.quantity"), proposal.quantity),
        field(t("approvals.unit"), formatMoney(proposal.unit_cost_usd ?? 0)),
        field(t("approvals.total"), formatMoney(proposal.total_cost_usd ?? 0)),
        proposal.supplier_lead_days != null &&
          field(t("approvals.lead"), `${proposal.supplier_lead_days} ${t("approvals.days")}`),
      ),
      h("div", { class: "actions" }, comment, approve, reject),
    );
  }

  function render() {
    const pending = jobs.filter((j) => j.status === "WAITING_APPROVAL");
    list.replaceChildren(...(pending.length ? pending.map(card) : [h("p", { class: "empty" }, t("approvals.empty"))]));
  }

  async function refresh() {
    try {
      jobs = await api.tasks();
      render();
    } catch { /* siguiente ciclo */ }
    clearTimeout(timer);
    if (document.body.contains(root)) timer = setTimeout(refresh, 4000);
  }

  root.replaceChildren(h("section", {}, h("h2", {}, t("approvals.title")), notice, list));
  refresh();
  return { render, stop: () => clearTimeout(timer) };
}