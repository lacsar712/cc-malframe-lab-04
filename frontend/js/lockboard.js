/* 畸形字节流台 · INF-OPEN 收口锁三面共用台账渲染 + 首屏瀑布预算指示。
 *
 * 现行口径（与 backend/services/chain_lock.py 一一对应，选定后不得换边）：
 *   locked  -> 收口锁徽 + 展档拒因 + 展档按钮禁用（不可展档）
 *   open    -> 仅呈“已收口·可展档”徽 + 可用展档按钮
 *   done    -> 仅呈“已展档·现行态”徽 + 现行 arc/edge 勾稽
 *   missing -> 收口锁红 + 主档缺失拒因
 * 每个业务键只渲染一个键级徽标，未收口徽与可展档徽绝不并写。
 */
(function () {
  "use strict";

  // 值班预算（归档台首屏）。实测远低于此线；越线时指示器置红并 data-pass="false"。
  const BUDGET = { requests: 12, wallMs: 2500, cls: 0.1, kb: 600 };

  const STATE_META = {
    locked: { cls: "locked", text: "收口锁 · 未收口" },
    missing: { cls: "locked", text: "收口锁 · 主档缺失" },
    open: { cls: "open", text: "收口已开 · 可展档" },
    done: { cls: "done", text: "已展档 · 现行态" }
  };

  function esc(v) { return MF.esc(v); }

  function badge(k) {
    const meta = STATE_META[k.state] || { cls: "locked", text: k.current_badge || k.state };
    return '<span class="lock-badge ' + meta.cls + '" data-lock-state="' + esc(k.state) +
      '" data-key="' + esc(k.job_no) + '"><span class="lock-ico" aria-hidden="true"></span>' +
      esc(meta.text) + "</span>";
  }

  function lampCell(e) {
    const cls = e.lamp === "green" ? "green" : (e.lamp === "amber" ? "amber" : "red");
    const dot = '<span class="lamp-dot ' + cls + '" data-lamp="' + esc(e.lamp) + '"></span>';
    return '<span class="lamp-wrap" title="' + esc(e.reason || "") + '">' + dot +
      '<span class="lamp-text ' + cls + '">' + esc(e.lamp_text || e.lamp) + "</span></span>";
  }

  function ledgerTag(a) {
    if (a.shadow) return '<span class="ledger-tag shadow" data-ledger="shadow">影子展档 · 留痕不当正式</span>';
    if (a.ledger === "orphan") return '<span class="ledger-tag orphan" data-ledger="orphan">断链展档</span>';
    return '<span class="ledger-tag formal" data-ledger="formal">正式展档</span>';
  }

  function archivesBlock(k) {
    if (!k.archives || !k.archives.length) {
      return '<div class="muted ledger-empty">本键暂无展档主行</div>';
    }
    const rows = k.archives.map(function (a) {
      const edges = (a.edges || []).map(function (e) {
        return "<tr><td class=\"mono\">" + esc(e.chk_no) + "</td><td>" + esc(e.status || "") +
          "</td><td>" + lampCell(e) + "</td><td class=\"muted reason-cell\">" + esc(e.reason || "") + "</td></tr>";
      }).join("");
      return (
        '<div class="arc-row" data-arc="' + esc(a.arc_no) + '" data-ledger="' + esc(a.ledger) + '">' +
          '<div class="arc-head"><span class="mono arc-no">' + esc(a.arc_no) + "</span>" +
            ledgerTag(a) + '<span class="muted">状态 ' + esc(a.status || "") +
            " · 内层 " + esc(a.inner_count) + " · 深度 " + esc(a.depth) + "</span></div>" +
          (edges ? '<table class="edge-table"><thead><tr><th>校验预占边</th><th>边状态</th><th>排队灯</th><th>对账依据</th></tr></thead><tbody>' +
            edges + "</tbody></table>" : '<div class="muted">暂无校验挂靠边</div>') +
        "</div>"
      );
    }).join("");
    return '<div class="arc-list">' + rows + "</div>";
  }

  function actionsBlock(k, opts) {
    const route = opts.expandRoute || "/api/archives/expand";
    const routeLabel = opts.routeLabel || "归档详情路";
    if (opts.readOnly) {
      if (k.state === "locked" || k.state === "missing") {
        return '<div class="key-actions"><span class="lock-readonly-note is-locked">🔒 收口锁未开：校验排队对本键只呈拒因，不可核验齐套、不可展档</span></div>';
      }
      if (k.state === "open") {
        return '<div class="key-actions"><span class="lock-readonly-note is-open">收口已开 · 可展档（展档动作在归档详情 / 解压列表执行）</span></div>';
      }
      const claimArc = k.claim ? k.claim.arc_no : "";
      return '<div class="key-actions done-actions"><span class="done-note">✓ 现行展档已受理：<b class="mono">' +
        esc(claimArc) + "</b>，校验排队按正式链路对账</span></div>";
    }
    if (k.state === "locked" || k.state === "missing") {
      let extra = "";
      if (opts.mode === "inflate") {
        extra = '<button type="button" class="btn-seal" data-seal-job="' + esc(k.job_no) +
          '" data-seal-route="/api/inflate/close">执行收口</button>';
      } else {
        extra = '<a class="btn-link" href="/inflate.html">前往解压列表执行收口 →</a>';
      }
      return '<div class="key-actions">' + extra +
        '<button type="button" class="btn-expand is-locked" disabled data-expand-job="' + esc(k.job_no) +
        '" data-expand-route="' + esc(route) + '" title="' + esc(k.reject_reason || "收口锁未开") + '">' +
        "🔒 不可展档（收口锁未开）</button></div>";
    }
    if (k.state === "open") {
      return '<div class="key-actions">' +
        '<button type="button" class="btn-expand" data-expand-job="' + esc(k.job_no) +
        '" data-expand-route="' + esc(route) + '" data-route-label="' + esc(routeLabel) + '">' +
        "执行展档 · " + esc(routeLabel) + "</button>" +
        '<span class="muted">收口已过，展档写口将按业务键串行受理（主行+预占边同事务）</span></div>';
    }
    // done
    const claimArc = k.claim ? k.claim.arc_no : "";
    const claimChk = k.claim ? k.claim.chk_no : "";
    return '<div class="key-actions done-actions"><span class="done-note">✓ 现行展档已受理：<b class="mono">' +
      esc(claimArc) + "</b>" + (claimChk ? '（挂靠预占边 <span class="mono">' + esc(claimChk) + "</span>）" : "") +
      "；同键重复展档将被串行占位拒绝</span></div>";
  }

  function renderKeyBoard(el, payload, opts) {
    if (!el) return;
    opts = opts || {};
    const keys = (payload && payload.keys) || [];
    window.__mfLockBoard = payload || {};
    if (!keys.length) {
      el.innerHTML = '<p class="muted">暂无膨胀业务键</p>';
      return;
    }
    el.innerHTML = keys.map(function (k) {
      return (
        '<section class="key-card" data-key="' + esc(k.job_no) + '" data-state="' + esc(k.state) + '">' +
          '<div class="key-head"><div class="key-title"><span class="key-no">业务键 ' + esc(k.job_no) + "</span>" +
            badge(k) + '</div><span class="key-meta muted">膨胀流状态：<b>' + esc(k.inflate_status || "—") +
            "</b> · 影子 " + (k.shadow_count || 0) + " · 红灯边 " + (k.red_edge_count || 0) +
            " · 绿灯边 " + (k.green_edge_count || 0) + "</span></div>" +
          (k.reject_reason
            ? '<div class="reject-reason" data-reject-for="' + esc(k.job_no) + '"><span class="reject-label">展档拒因</span>' + esc(k.reject_reason) + "</div>"
            : "") +
          archivesBlock(k) +
          actionsBlock(k, opts) +
        "</section>"
      );
    }).join("");
  }

  function renderRecon(el, rec) {
    if (!el || !rec) return;
    el.dataset.consistent = rec.consistent ? "true" : "false";
    const c = rec.counts || {};
    const lamp = rec.queue_lamps || {};
    const fg = (rec.false_greens || []).map(function (g) {
      return '<li><span class="lamp-dot red"></span> <span class="mono">' + esc(g.chk_no) +
        "</span> ← " + esc(g.arc_no) + "：" + esc(g.reason) + "</li>";
    }).join("");
    const broken = (rec.broken_links || []).map(function (b) {
      return "<li>" + esc(b.kind) + "：" + esc(b.arc_no || b.job_no || "") + "</li>";
    }).join("");
    el.innerHTML =
      '<div class="recon-head ' + (rec.consistent ? "ok" : "bad") + '">' +
        (rec.consistent ? "账实一致 ✓" : "对账不平 ✗") + "：" + esc(rec.verdict || "") +
      "</div>" +
      '<div class="recon-counts">' +
        "<span>解压主档 <b>" + esc(c.inflate_masters) + "</b></span>" +
        "<span>展档边 <b>" + esc(c.expand_rows) + "</b></span>" +
        "<span>校验预占边 <b>" + esc(c.checksum_edges) + "</b></span>" +
        "<span>串行占位 <b>" + esc(c.claims) + "</b></span>" +
        "<span>正式展档 <b>" + esc(rec.formal_expands) + "</b></span>" +
        "<span>影子展档 <b class=\"txt-red\">" + esc(rec.shadow_expands) + "</b></span>" +
        "<span>排队灯 绿<b class=\"txt-green\">" + esc(lamp.green) + "</b> / 红<b class=\"txt-red\">" +
          esc(lamp.red) + "</b> / 黄" + esc(lamp.amber) + "</span>" +
      "</div>" +
      (fg ? '<div class="recon-section"><h4>假绿纠偏（未收口影子展档不得亮齐套）</h4><ul class="recon-list">' + fg + "</ul></div>" : "") +
      (broken ? '<div class="recon-section"><h4>断链/撕裂</h4><ul class="recon-list">' + broken + "</ul></div>" : "") +
      '<div class="muted recon-rule">' + esc(rec.rule || "") + "</div>";
  }

  function renderQueue(el, payload) {
    if (!el) return;
    const items = (payload && payload.items) || [];
    window.__mfQueue = payload || {};
    if (!items.length) { el.innerHTML = '<p class="muted">校验排队暂无记录</p>'; return; }
    el.innerHTML =
      '<table class="queue-table"><thead><tr><th>核验单号</th><th>挂靠展档</th><th>业务键</th>' +
      "<th>存储状态</th><th>对账灯（独立判定）</th><th>对账依据</th></tr></thead><tbody>" +
      items.map(function (r) {
        return '<tr class="queue-row" data-chk="' + esc(r.chk_no) + '" data-lamp="' + esc(r.lamp) + '">' +
          '<td class="mono">' + esc(r.chk_no) + "</td>" +
          '<td class="mono">' + esc(r.arc_no) + "</td>" +
          '<td class="mono">' + esc(r.job_no || "") + "</td>" +
          "<td>" + MF.chipForStatus(r.status) + "</td>" +
          '<td>' + lampCell(r) + "</td>" +
          '<td class="muted reason-cell">' + esc(r.reason || "") + "</td></tr>";
      }).join("") +
      "</tbody></table>";
  }

  // ---- 首屏瀑布预算：资源时序 + 布局偏移（CLS） --------------------------------
  function startWaterfall(badgeEl, detailEl) {
    const clsState = { value: 0 };
    try {
      const po = new PerformanceObserver(function (list) {
        list.getEntries().forEach(function (e) {
          if (!e.hadRecentInput) clsState.value += e.value;
        });
      });
      po.observe({ type: "layout-shift", buffered: true });
    } catch (_) { /* 老浏览器无 LayoutShift 支持时按 0 计 */ }

    function compute() {
      const nav = performance.getEntriesByType("navigation")[0] || {};
      const resources = performance.getEntriesByType("resource")
        .filter(function (r) { return r.name.indexOf("data:") !== 0; });
      const docCount = 1; // 归档台文档本身
      const count = resources.length + docCount;
      const ends = [nav.loadEventEnd || 0, nav.domComplete || 0];
      resources.forEach(function (r) { ends.push(r.responseEnd || 0); });
      const wallMs = Math.max.apply(null, ends.map(function (v) { return Math.round(v); }));
      const bytes = resources.reduce(function (s, r) {
        return s + (r.transferSize || r.encodedBodySize || 0);
      }, 0);
      const kb = Math.round(bytes / 1024);
      const cls = Math.round(clsState.value * 1000) / 1000;
      const checks = {
        requests: count <= BUDGET.requests,
        wallMs: wallMs <= BUDGET.wallMs,
        cls: cls <= BUDGET.cls,
        kb: kb <= BUDGET.kb
      };
      const pass = checks.requests && checks.wallMs && checks.cls && checks.kb;
      const m = {
        pass: pass, checks: checks, budget: BUDGET,
        requests: count, wallMs: wallMs, cls: cls, kb: kb,
        items: resources.map(function (r) {
          return { name: r.name.split("/").pop().split("?")[0] || r.name,
                   ms: Math.round(r.duration), kb: Math.round((r.transferSize || r.encodedBodySize || 0) / 1024 * 10) / 10,
                   type: r.initiatorType };
        })
      };
      window.__mfWaterfall = m;
      if (badgeEl) {
        badgeEl.dataset.pass = pass ? "true" : "false";
        badgeEl.className = "wf-indicator " + (pass ? "pass" : "fail");
        badgeEl.textContent = (pass ? "瀑布预算 通过" : "瀑布预算 越线") +
          "｜请求 " + count + "/" + BUDGET.requests +
          "｜首屏 " + wallMs + "ms/" + BUDGET.wallMs + "ms" +
          "｜CLS " + cls.toFixed(3) + "/" + BUDGET.cls +
          "｜" + kb + "KB/" + BUDGET.kb + "KB";
      }
      if (detailEl) {
        detailEl.innerHTML = '<div class="wf-rows">' + m.items.map(function (it) {
          return "<span class=\"wf-row\"><b>" + esc(it.name) + "</b> " + it.ms + "ms · " + it.kb + "KB · " + esc(it.type) + "</span>";
        }).join("") + "</div>";
      }
      return m;
    }

    const schedule = function () {
      setTimeout(compute, 300);
      setTimeout(compute, 900);
      setTimeout(compute, 2000);
    };
    if (document.readyState === "complete") schedule();
    else window.addEventListener("load", schedule);
    return { compute: compute };
  }

  // ---- 事件委托：收口 / 展档按钮（防重复点击 + 服务端串行兜底） -----------------
  function bindActions(container, onChanged) {
    if (!container || container.dataset.lockBound === "1") return;
    container.dataset.lockBound = "1";
    container.addEventListener("click", async function (ev) {
      const sealBtn = ev.target.closest("button[data-seal-job]");
      const expandBtn = ev.target.closest("button[data-expand-job]");
      const btn = sealBtn || expandBtn;
      if (!btn || btn.disabled) return;
      const job = btn.dataset.sealJob || btn.dataset.expandJob;
      const route = sealBtn ? (btn.dataset.sealRoute || "/api/inflate/close")
                            : (btn.dataset.expandRoute || "/api/archives/expand");
      const original = btn.textContent;
      btn.disabled = true;
      btn.textContent = sealBtn ? "收口中…" : "展档受理中…";
      try {
        const out = await MF.post(route, sealBtn ? { job_no: job } : { job_no: job });
        MF.flash((sealBtn ? "收口完成：" : "展档受理：") + (out.message || job), false);
        if (typeof onChanged === "function") await onChanged();
      } catch (ex) {
        MF.flash(ex.message || String(ex), true);
        if (typeof onChanged === "function") { try { await onChanged(); } catch (_) {} }
      } finally {
        btn.disabled = false;
        btn.textContent = original;
      }
    });
  }

  window.MFLock = {
    BUDGET: BUDGET,
    esc: esc,
    renderKeyBoard: renderKeyBoard,
    renderRecon: renderRecon,
    renderQueue: renderQueue,
    startWaterfall: startWaterfall,
    bindActions: bindActions
  };
})();
