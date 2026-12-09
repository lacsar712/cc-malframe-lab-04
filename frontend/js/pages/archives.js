/* 畸形字节流台 · 归档展开（归档详情路）
 * 首屏只打一个聚合 board 请求（+ /api/me），瀑布预算由 lockboard.js 计量。 */
(function () {
  const api = "/api/archives";
  const title = "归档展开";
  let lastBoard = null;

  async function refresh() {
    const b = await MF.get(api + "/board");
    lastBoard = b;
    MF.renderTable(document.getElementById("data-table"), b.items || [],
      ["id", "status", "arc_no", "job_no"]);
    document.getElementById("summary-box").textContent = JSON.stringify(b.summary, null, 2);
    MFLock.renderKeyBoard(document.getElementById("lock-board"), b.locks, {
      mode: "archives",
      expandRoute: "/api/archives/expand",
      routeLabel: "归档详情路"
    });
    MFLock.renderRecon(document.getElementById("recon-box"), b.reconcile);
    MF.renderTriage(document.getElementById("triage-hint"), b.triage);
    return b;
  }

  function bind() {
    MF.wireChrome();
    document.getElementById("btn-refresh").onclick = () =>
      refresh().catch((e) => MF.flash(e, true));
    document.getElementById("btn-lock-refresh").onclick = () =>
      refresh().then(() => MF.flash("收口锁台账已刷新", false)).catch((e) => MF.flash(e, true));

    // 锁台账内的展档按钮（事件委托 + 防重复点击；服务端按业务键串行兜底）
    MFLock.bindActions(document.getElementById("lock-board"), refresh);

    // 手工登记表单：同一受锁写口，未收口会收到结构化拒因并红条展示
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        const out = await MF.post(api, body);
        MF.flash(title + "展档写口已受理：" + (out.item && out.item.arc_no), false);
        e.target.reset();
        await refresh();
      } catch (ex) { MF.flash(ex, true); }
    };

    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await MF.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        MF.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { MF.flash(ex, true); }
    };

    const bp = document.getElementById("btn-probe");
    if (bp) bp.onclick = async () => {
      try {
        const hex = document.getElementById("probe-hex").value.trim();
        const out = await MF.post("/api/codec/expand_archive", { hex });
        document.getElementById("probe-out").textContent = JSON.stringify(out, null, 2);
      } catch (ex) { MF.flash(ex, true); }
    };

    // 首屏瀑布预算指示（必须在数据渲染前后持续计量 CLS）
    window.__mfWaterfallCtl = MFLock.startWaterfall(
      document.getElementById("waterfall-budget"),
      document.getElementById("waterfall-detail")
    );
  }

  async function start() {
    bind();
    try {
      await MF.boot(title, { chainHint: false });
      await refresh();
    } catch (e) { MF.flash(e, true); }
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
