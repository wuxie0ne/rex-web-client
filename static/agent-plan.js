// ACP plans describe the program's intent. No entry changes the task stage,
// invokes a tool, opens a path or grants permission.
Object.assign(messages, {
  "本轮计划": "Current plan",
  "上次计划": "Last plan",
  "计划内容已截短": "Part of this plan was omitted.",
  "还有其他计划未显示": "Some plans were omitted.",
  "高优先级": "High priority",
  "中优先级": "Medium priority",
  "低优先级": "Low priority",
});

function agentPlan(parent, childLabel) {
  const { node } = agentUI;
  const plans = node(parent, "details", "agentPlan");
  const summary = node(plans, "summary");
  icon(summary, "right");
  const title = node(summary, "strong");
  const count = node(summary, "span");
  const step = node(summary, "bdi");
  const body = node(plans, "div", "agentPlanBody");
  body.tabIndex = 0;
  const priority = { high: "高优先级", medium: "中优先级", low: "低优先级" };
  const state = { pending: "未开始", in_progress: "运行中", completed: "已完成" };
  let stamp;

  function draw(plan, hasLivePlan) {
    const section = node(body, "div", "agentPlanGroup");
    if (plan.child) childLabel(section, plan.child);
    if (hasLivePlan && !plan.active) node(section, "small", "", tr("上次计划"));
    if (plan.type === "markdown") node(section, "pre", "", plan.content);
    else {
      const entries = node(section, "ol");
      for (const item of plan.entries) {
        const li = node(entries, "li");
        li.dataset.state = item.status;
        const status = node(li, "span");
        const label = [state[item.status], priority[item.priority]].filter(Boolean).map(tr).join(" · ");
        status.role = "img";
        status.title = label;
        status.setAttribute("aria-label", label);
        if (item.status === "completed") icon(status, "check");
        node(li, "bdi", "", item.content);
      }
    }
    if (plan.truncated) node(section, "small", "", tr("计划内容已截短"));
  }

  return (detail, agent) => {
    const list = detail?.plans || [];
    plans.hidden = !list.length && !detail?.plans_truncated;
    if (plans.hidden) {
      if (stamp) {
        plans.open = false;
        body.replaceChildren();
        stamp = null;
      }
      return;
    }
    const progress = agent?.plan_total ? agent.plan_done + " / " + agent.plan_total : "";
    const next = JSON.stringify([document.documentElement.lang, list, detail.plans_truncated, progress]);
    if (stamp === next) return;
    stamp = next;
    const live = list.filter((plan) => plan.active);
    title.textContent = tr(live.length ? "本轮计划" : "上次计划");
    count.textContent = progress;
    const current = live.filter((plan) => !plan.child && plan.type === "items")
      .flatMap((plan) => plan.entries).find((entry) => entry.status === "in_progress");
    step.textContent = current?.content || "";
    const previous = body.scrollTop;
    body.replaceChildren();
    for (const plan of list) draw(plan, live.length > 0);
    if (detail.plans_truncated) node(body, "small", "", tr("还有其他计划未显示"));
    body.scrollTop = previous;
  };
}
