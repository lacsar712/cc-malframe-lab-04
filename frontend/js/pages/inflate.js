/* 畸形字节流台 · 压缩层解压（解压列表路：收口 + 抢展档第二路） */
(function () {
  const api = "/api/inflate";
  const title = "压缩层解压";

  async function refresh() {
    const b = await MF.get(api + "/board");
    MF.renderTable(document.getElementById("data-table"), b.items || [], ["id", "status", "job_no", "frame_no"]);
    document.getElementById("summary-box").textContent = JSON.stringify(b.summary, null, 2);
    MFLock.renderKeyBoard(document.getElementById("lock-board"), b.locks, {
      mode: "inflate",
      expandRoute: "/api/inflate/expand",
      routeLabel: "解压列表路"
    });
    MFLock.renderRecon(document.getElementById("recon-box"), b.reconcile);
    MF.renderTriage(document.getElementById("triage-hint"), b.triage);
  }

  function bind() {
    MF.wireChrome();
    document.getElementById("btn-refresh").onclick = () =>
      refresh().catch((e) => MF.flash(e, true));
    const lr = document.getElementById("btn-lock-refresh");
    if (lr) lr.onclick = () => refresh().then(() => MF.flash("收口锁台账已刷新", false)).catch((e) => MF.flash(e, true));

    // 收口按钮 + 本页展档按钮（与归档详情路共用后端串行锁，两路并发只一笔成功）
    MFLock.bindActions(document.getElementById("lock-board"), refresh);

    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const fd = new FormData(e.target);
        const body = {};
        fd.forEach((v, k) => { body[k] = v; });
        await MF.post(api, body);
        MF.flash(title + "已写入", false);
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
        const out = await MF.post("/api/codec/inflate", { hex });
        document.getElementById("probe-out").textContent = JSON.stringify(out, null, 2);
      } catch (ex) { MF.flash(ex, true); }
    };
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
