"use strict";
let mode = "demo",
  tab = "opportunities",
  state = null,
  selected = null,
  detail = null,
  filter = "",
  refreshing = false;
const $ = (s) => document.querySelector(s),
  esc = (x) =>
    String(x ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );
const n = (x) => Number(x || 0),
  money = (x) =>
    x == null
      ? "—"
      : new Intl.NumberFormat("en-US", {
          style: "currency",
          currency: "USD",
          minimumFractionDigits: 2,
          maximumFractionDigits: 4,
        }).format(n(x));
const fmt = (x) =>
  x ? new Date(x).toLocaleString("zh-CN", { hour12: false }) : "尚未成功采样";
const statusLabels = {
  proven: "已证明 · 条件性",
  needs_evidence: "缺少历史证据",
  needs_review: "待规则审核",
  needs_human_review: "AI 假设待复核",
  rejected: "已拒绝",
  quote_blocked: "报价受阻",
  deferred_by_book_budget: "本轮未采样",
  positive_conditional_quote: "正收益快照",
  no_positive_size: "无正收益规模",
};
function pill(s) {
  return `<span class="pill ${s === "positive_conditional_quote" || s === "proven" ? "green" : s === "rejected" ? "red" : "amber"}">${esc(statusLabels[s] || s)}</span>`;
}
function toast(t) {
  $("#toast").textContent = t;
  $("#toast").style.display = "block";
  setTimeout(() => ($("#toast").style.display = "none"), 6000);
}
async function api(path, opts) {
  const r = await fetch(path, opts);
  const x = await r.json();
  if (!r.ok) throw Error(x.error || r.status);
  return x;
}
async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const next = await api("/api/state?mode=" + mode);
    const changed = state?.run?.id !== next.run?.id;
    const unchanged =
      state &&
      !changed &&
      JSON.stringify([
        state.progress,
        state.forward,
        state.trades,
        state.accounts,
        state.last_failure,
      ]) ===
        JSON.stringify([
          next.progress,
          next.forward,
          next.trades,
          next.accounts,
          next.last_failure,
        ]);
    state = next;
    if (unchanged) return;
    if (changed) {
      selected = null;
      detail = null;
    }
    render();
    if (!selected && tab === "opportunities") {
      const best = rows()[0];
      if (best) await choose(best.id);
    }
  } catch (e) {
    toast("连接错误：" + e.message);
  } finally {
    refreshing = false;
  }
}
function rows() {
  const all = state?.run?.candidates || [];
  const rejected = tab === "rejected";
  return all
    .filter((c) =>
      rejected
        ? [
            "rejected",
            "needs_review",
            "needs_human_review",
            "needs_evidence",
          ].includes(c.review.status)
        : c.review.status === "proven",
    )
    .filter((c) =>
      (
        c.question_a +
        " " +
        c.question_b +
        " " +
        c.status +
        " " +
        (c.quote_error || "")
      )
        .toLowerCase()
        .includes(filter.toLowerCase()),
    )
    .sort(
      (a, b) =>
        Boolean(b.curve) - Boolean(a.curve) ||
        n(b.curve?.best?.net_floor) - n(a.curve?.best?.net_floor),
    );
}
function render() {
  const r = state.run;
  $("#demoMode").classList.toggle("active", mode === "demo");
  $("#liveMode").classList.toggle("active", mode === "live");
  $("#notice").className = "notice" + (mode === "live" ? " live" : "");
  $("#notice").textContent =
    mode === "demo"
      ? "固定演示 · 所有订单簿和成交均为合成数据。11 份历史规则仅作审核案例；演示正收益不能证明真实机会。"
      : "真实公开行情 · 这里显示最近一次保存的扫描，页面每 5 秒读取扫描状态；持续扫描请运行 run 命令。交易仅作模拟。";
  const f = state.forward;
  $("#forwardStudy").innerHTML = !f ? "" : `<div class="researchnote"><b>FORWARD STUDY / 固定关系组</b><br>
    ${esc(f.pairs)} 对关系 · ${esc(f.independent_event_families)} 个事件家族 · ${f.status.responsive ? "运行中" : "未收到近期心跳"} · ${esc(f.stream?.state || "等待连接")}<br>
    实际连续采样累计 ${n(f.observed_sampling_seconds).toFixed(0)} 秒 · ${esc(f.ticks)} 次采样 · 正收益观察 ${esc(f.positive_observations)} 次 · 模拟交易 ${esc(f.paper_trades)} 笔<br>
    最新样本 ${esc(fmt(f.latest_sample_at))} · 计划截止 ${esc(fmt(f.status.end_at))}<br>
    主口径同时约束最小份额及金额；仅份额敏感性正收益 ${esc(f.shares_only_shadow_positive_observations)} 次，不进入模拟交易。
    <details><summary>逐对结果、阻塞原因与完整记录</summary><pre class="rule">${esc(JSON.stringify(f, null, 2))}</pre></details></div>`;
  const progress = state.progress;
  $("#scan").disabled = mode === "live" && !!progress?.running;
  $("#scan").textContent =
    progress?.running && mode === "live"
      ? "扫描中 · " + (progress.stage || "processing")
      : "扫描真实市场";
  $("#connection").innerHTML =
    `<span><i class="dot"></i>${mode === "demo" ? "FIXED REPLAY" : "PUBLIC API / SAVED SCAN"}</span><span>最近扫描 ${esc(fmt(r?.finished_at))}</span><span>有效双腿采样 ${esc(fmt(r?.latest_valid_pair_at))}</span><span>AI ${esc(r?.ai?.configured ? (r.ai.last_success ? "已成功连接" : "已配置，尚待成功调用") : "未接入 · 历史审核回放")}</span>${state.last_failure ? `<span class="negative">错误 ${esc(state.last_failure.error)}</span>` : ""}`;
  const metrics = [
    [
      "扫描覆盖",
      r?.catalog_count ?? "—",
      `${r?.eligible_count ?? 0} 份符合配置 · ${r?.whole_market_coverage ? "已遍历当前目录" : "有界样本，非全市场"}`,
    ],
    [
      "候选审核",
      r?.candidates?.length ?? "—",
      `${r?.review_counts?.proven ?? 0} 条可证明 · 方向分别计数`,
    ],
    [
      "有效双腿报价",
      r?.valid_quotes ?? "—",
      `${r?.quote_attempts ?? 0} 组尝试 · 新鲜度与深度校验`,
    ],
    [
      "正收益快照",
      r?.positive_snapshot_quotes ?? "—",
      mode === "demo" ? "SYNTHETIC / 仅演示" : "扣除逐腿费用与成本缓冲",
    ],
  ];
  $("#metrics").innerHTML = metrics
    .map(
      (m) =>
        `<div class="metric"><label>${m[0]}</label><strong>${esc(m[1])}</strong><small>${esc(m[2])}</small></div>`,
    )
    .join("");
  document
    .querySelectorAll("nav button")
    .forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  if (!r) {
    $("#workspace").innerHTML =
      '<div class="panel empty">尚无真实扫描。点击“扫描真实市场”，或运行 python3 -m polyarb scan --paper。</div>';
    return;
  }
  if (tab === "portfolio") renderPortfolio();
  else if (tab === "timeline") renderTimeline();
  else renderCandidates();
}
function renderCandidates() {
  const rs = rows(),
    reject = tab === "rejected";
  $("#workspace").innerHTML =
    `<div class="sectionhead"><h2>${reject ? "拒绝与待核实 / 保留误杀线索" : "机会账本 / 每一个数字都有来源"}</h2><div class="filters"><input id="search" aria-label="筛选候选" placeholder="搜索合约或状态" value="${esc(filter)}"><small>${rs.length} RECORDS</small></div></div><div class="panel tablewrap"><table><thead><tr><th>RELATION / NO(A) + YES(B)</th><th>状态</th><th>每腿份数</th><th>资金＋缓冲</th><th>条件净收益</th></tr></thead><tbody>${
      rs
        .slice(0, 150)
        .map(
          (c) =>
            `<tr class="clickable ${selected === c.id ? "selected" : ""}" data-id="${esc(c.id)}" tabindex="0"><td class="question">${esc(c.question_a)}<span class="subquestion">${c.a === c.b ? "YES + NO · 同一二元条件" : "⇒ " + esc(c.question_b)}</span></td><td>${pill(c.status)}</td><td class="mono">${esc(c.curve?.best?.quantity ?? "—")}</td><td class="mono">${money(c.curve?.best?.capital)}</td><td class="mono ${n(c.curve?.best?.net_floor) > 0 ? "positive" : "negative"}">${money(c.curve?.best?.net_floor)}</td></tr>`,
        )
        .join("") ||
      '<tr><td colspan="5" class="empty">没有符合条件的候选</td></tr>'
    }</tbody></table></div><div id="detail"></div><div class="researchnote"><b>覆盖与淘汰原因</b><br>${esc(state.run.scope)}<br>目录排除 ${esc(JSON.stringify(state.run.excluded))}<br>报价 / 审核原因 ${esc(JSON.stringify(state.run.quote_reasons))}${state.run.catalog_errors.length ? "<br>目录错误 " + esc(JSON.stringify(state.run.catalog_errors)) : ""}<details><summary>连接错误及最近成功取样</summary><pre class="rule">${esc(JSON.stringify({ last_success: state.run.last_book_success, errors: state.run.book_errors, AI: state.run.ai }, null, 2))}</pre></details></div>`;
  $("#search").oninput = (e) => {
    filter = e.target.value;
    const pos = e.target.selectionStart;
    renderCandidates();
    $("#search").focus();
    $("#search").setSelectionRange(pos, pos);
  };
  document.querySelectorAll("[data-id]").forEach((el) => {
    el.onclick = () => choose(el.dataset.id);
    el.onkeydown = (e) => {
      if (e.key === "Enter") choose(el.dataset.id);
    };
  });
  if (detail && selected) renderDetail();
}
async function choose(id) {
  try {
    detail = await api(`/api/detail?mode=${mode}&id=${encodeURIComponent(id)}`);
    selected = id;
    renderCandidates();
  } catch (e) {
    toast(e.message);
  }
}
function chart(rows) {
  if (!rows?.length) return "";
  const pts = rows.map((r) => [n(r.quantity), n(r.net_floor)]),
    xmin = 0,
    xmax = Math.max(...pts.map((p) => p[0]), 1),
    ymin = Math.min(0, ...pts.map((p) => p[1])),
    ymax = Math.max(0.1, ...pts.map((p) => p[1]));
  const x = (v) => 40 + (v / xmax) * 410,
    y = (v) => 125 - ((v - ymin) / (ymax - ymin)) * 105;
  return `<svg class="chart" viewBox="0 0 470 160" role="img" aria-label="不同份数下的条件净收益，横轴份数，纵轴美元"><line x1="40" y1="${y(0)}" x2="450" y2="${y(0)}" stroke="#314b60" stroke-dasharray="4 3"/><line x1="40" y1="15" x2="40" y2="125" stroke="#253a4d"/><polyline fill="none" stroke="#83f4c8" stroke-width="2.5" points="${pts.map((p) => x(p[0]) + "," + y(p[1])).join(" ")}"/>${pts.map((p) => `<circle cx="${x(p[0])}" cy="${y(p[1])}" r="3" fill="#83f4c8"><title>${p[0]} shares / $${p[1].toFixed(4)}</title></circle>`).join("")}<text x="0" y="20" font-size="9" fill="#7895af">$${ymax.toFixed(2)}</text><text x="0" y="127" font-size="9" fill="#7895af">$${ymin.toFixed(2)}</text><text x="40" y="145" font-size="9" fill="#7895af">0 shares</text><text x="400" y="145" font-size="9" fill="#7895af">${xmax} shares</text></svg>`;
}
function renderDetail() {
  const target = $("#detail");
  if (!target || !detail) return;
  const c = detail.candidate,
    r = c.review,
    q = c.curve?.best,
    model = r.model_answer || r.legacy_review;
  target.innerHTML = `<div class="panel"><div class="detailhead"><div><small>CASE ${esc(c.id)} / ${esc(c.retrieval)}</small><h3>${c.a === c.b ? "同一合约：YES + NO" : "A ⇒ B：NO(A) + YES(B)"}</h3></div>${pill(c.status)}</div><div class="detailgrid"><div class="detailcell"><h4>规则与逻辑证据</h4><div class="label">VERDICT / ${esc(r.reviewer)}</div><p>${esc(r.reason)}</p><div class="label">反例尝试</div><p>${esc(r.counterexample_attempt || r.counterexample || model?.counterexample_attempt || model?.counterexample_attempt || "仍需完整规则审核")}</p><div class="label">前提与未决事项</div><p>${esc((r.assumptions || []).join(" "))}</p>${model ? `<details><summary>${r.replay ? "历史 AI 审核回放（不是实时调用）" : "实时模型结构化输出"}</summary><pre class="rule">${esc(JSON.stringify(model, null, 2))}</pre></details>` : ""}${[
    ["A", detail.a],
    ["B", detail.b],
  ]
    .map(
      ([leg, m]) =>
        `<details><summary>${leg} / ${esc(m.question)} · 完整规则</summary><p class="mono">ID ${esc(m.id)} · ${esc(m.version)}<br>Source: ${esc(m.resolutionSource)}<br>Fetched: ${esc(m._fetched_at || "历史快照 2026-11-09")}<br>End metadata: ${esc(m.endDate)}</p><pre class="rule">${esc(m.description)}</pre><p class="rulehash">RULE SHA256 ${esc(r["rule_hash_" + leg.toLowerCase()])}</p></details>`,
    )
    .join(
      "",
    )}</div><div class="detailcell"><h4>规模、成本与支付</h4>${q ? `<p><strong class="${n(q.net_floor) > 0 ? "positive" : "negative"}">${money(q.net_floor)}</strong> 条件净收益 · 每腿 ${esc(q.quantity)} 份<br>实际买入与费用 ${money(q.spend)} + 缓冲 ${money(q.buffer)}<br>两腿费率 ${esc(q.fee_a.rate)} / ${esc(q.fee_b.rate)} · 共同卖盘 ${esc(q.common_depth)} 份</p><div class="label">DEPTH CURVE / 横轴份数 · 纵轴净收益美元</div>${chart(c.curve.rows)}<div class="calculator"><input id="quantity" type="number" min="0.01" step="0.01" value="20" aria-label="计算份数"><button id="calculate">计算此仓位</button></div><div class="calcresult" id="calcresult">固定采样时点重算；不代表当前可成交。</div><details><summary>逐档买入、费用、时间与支付矩阵</summary><pre class="rule">${esc(JSON.stringify(q, null, 2))}</pre></details><details><summary>原始订单簿与来源</summary><pre class="rule">${esc(JSON.stringify(detail.books, null, 2))}</pre></details>` : `<div class="empty">报价未通过<br><span class="mono">${esc(c.quote_error || r.reason)}</span><br>数据不可用不能解释为没有机会。</div>`}</div></div></div>`;
  if (q)
    $("#calculate").onclick = async () => {
      try {
        const x = await api(
          `/api/quote?mode=${mode}&id=${c.id}&quantity=${encodeURIComponent($("#quantity").value)}`,
        );
        $("#calcresult").textContent =
          `${$("#quantity").value}份 / 资金 ${money(x.quote.capital)} / 条件净收益 ${money(x.quote.net_floor)} · ${fmt(x.sampled_at)} 固定快照`;
      } catch (e) {
        $("#calcresult").textContent = "拦截：" + e.message;
      }
    };
}
function renderPortfolio() {
  const trades = state.trades || [];
  $("#workspace").innerHTML =
    `<div class="sectionhead"><h2>模拟账户 / 成交假设分开记账</h2>${mode === "live" ? `<button id="stop" class="stop">${state.emergency_stop ? "恢复模拟执行" : "紧急停止模拟执行"}</button>` : "<small>NO REAL FUNDS / 两个独立假设账户</small>"}</div><div class="accountgrid">${state.accounts
      .map((a) => {
        const ts = trades.filter((t) => t.account === a.id),
          pending = ts.filter((t) => t.status !== "settled_demo"),
          realized = ts.reduce((s, t) => s + n(t.realized_pnl), 0),
          locked = pending.reduce((s, t) => s + n(t.cash_spent), 0);
        return `<div class="panel account"><h3>${a.id.endsWith("conservative") ? "保守成交 / 50% 可见深度" : "宽松成交 / 100% 可见深度"} <span class="pill">${esc(a.id)}</span></h3><div class="numbers"><div><small>可用现金</small><strong>${money(a.available_cash ?? a.cash)}</strong></div><div><small>未结算资金占用</small><strong>${money(locked)}</strong></div><div><small>已实现收益${mode === "demo" ? "（合成结算）" : ""}</small><strong>${money(realized)}</strong></div><div><small>待结算条件最低支付</small><strong>${money(pending.reduce((s, t) => s + n(t.conditional_pending_payout_floor), 0))}</strong></div></div></div>`;
      })
      .join(
        "",
      )}</div><div class="researchnote">保守假设仅允许成交采样时可见深度的 50%；宽松假设允许 100%。两者都使用更新后的盘口、原始限价与逐腿延迟。未成交部分按 IOC 取消，未配对份额保留敞口。成本缓冲是预留，不记作实际支出。估值用可卖出的买盘深度，缺少新鲜数据时保持未知。</div><div class="panel tablewrap"><table><thead><tr><th>模拟订单 / 证据</th><th>两腿成交</th><th>成本</th><th>未配对份额</th><th>已实现</th><th>估值变化</th><th>状态</th></tr></thead><tbody>${trades.map((t) => `<tr><td><details><summary>${esc(t.scenario)} / ${esc(t.id.slice(0, 10))}</summary><pre class="rule">${esc(JSON.stringify(t, null, 2))}</pre></details><details><summary>核查原始执行行情</summary><p><a target="_blank" rel="noopener" href="/api/evidence?mode=${mode}&kind=book&id=${encodeURIComponent(t.execution_snapshot_a)}">第一腿采样</a> · <a target="_blank" rel="noopener" href="/api/evidence?mode=${mode}&kind=book&id=${encodeURIComponent(t.execution_snapshot_b)}">第二腿采样</a></p></details></td><td class="mono">${esc(t.fills_a.filled)} / ${esc(t.fills_b.filled)}</td><td>${money(t.cash_spent)}</td><td>${esc(t.unhedged_shares)}</td><td>${money(t.realized_pnl)}</td><td>${money(t.mark_pnl)}</td><td>${esc(t.status)}</td></tr>`).join("") || '<tr><td colspan="7" class="empty">暂无成交。无正收益组合时自动模拟器不会买入；诊断成交需 CLI 显式 --diagnostic。</td></tr>'}</tbody></table></div>`;
  if ($("#stop"))
    $("#stop").onclick = async () => {
      await api("/api/stop", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Lab-Action": "1" },
        body: JSON.stringify({ enabled: !state.emergency_stop }),
      });
      refresh();
    };
}
function renderTimeline() {
  const r = state.run;
  $("#workspace").innerHTML =
    `<div class="sectionhead"><h2>完整记录 / 从发现到结果</h2><small>${esc(r.id)}</small></div><div class="researchnote">本轮实际运行 ${esc(r.duration_seconds)} 秒 · ${r.catalog_count} 份目录合约 · ${r.quote_attempts} 组盘口校验。${mode === "demo" ? "演示使用固定逻辑时钟；墙上时间只记录程序运行。" : "这是短时前瞻采样，没有历史订单簿回测或长期绩效推断。"}</div><div class="panel">${state.timeline.map((e) => `<div class="timeline-item"><span class="mono">${esc(new Date(e.at * 1000).toLocaleTimeString("zh-CN", { hour12: false }))}</span><b>${esc(e.stage)}</b><pre>${esc(JSON.stringify(e.body, null, 2))}</pre></div>`).join("")}</div><details><summary>执行错误 / 保留所有阻塞原因</summary><pre class="rule">${esc(JSON.stringify(r.execution_errors, null, 2))}</pre></details>`;
}
document.querySelectorAll("nav button").forEach(
  (b) =>
    (b.onclick = () => {
      tab = b.dataset.tab;
      filter = "";
      render();
      if ((tab === "opportunities" || tab === "rejected") && rows().length)
        choose(rows()[0].id);
    }),
);
$("#demoMode").onclick = () => {
  mode = "demo";
  state = null;
  selected = null;
  detail = null;
  refresh();
};
$("#liveMode").onclick = () => {
  mode = "live";
  state = null;
  selected = null;
  detail = null;
  refresh();
};
$("#scan").onclick = async () => {
  try {
    await api("/api/scan", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Lab-Action": "1" },
      body: "{}",
    });
    mode = "live";
    state = null;
    selected = null;
    detail = null;
    toast("已启动真实数据扫描；仅模拟执行。");
    refresh();
  } catch (e) {
    toast(e.message);
  }
};
$("#export").onclick = async () => {
  try {
    const x = await api("/api/export?mode=" + mode);
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(x, null, 2)], { type: "application/json" }),
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = "implication-lab-" + mode + ".json";
    a.click();
    URL.revokeObjectURL(url);
  } catch (e) {
    toast(e.message);
  }
};
refresh();
setInterval(refresh, 5000);
