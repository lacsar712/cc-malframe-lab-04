/* 畸形字节流台 · 校验和核验（校验排队面：收口锁对账灯） */
(function () {
  const api = "/api/checksums";
  const title = "校验和核验";

  async function refresh() {
    const b = await MF.get(api + "/board");
    MF.renderTable(document.getElementById("data-table"), b.items || [],
      ["id", "status", "chk_no", "arc_no"]);
    document.getElementById("summary-box").textContent = JSON.stringify(b.summary, null, 2);
    MFLock.renderQueue(document.getElementById("queue-board"), b.queue);
    MFLock.renderKeyBoard(document.getElementById("lock-board"), b.locks, { readOnly: true });
    MFLock.renderRecon(document.getElementById("recon-box"), b.reconcile);
    MF.renderTriage(document.getElementById("triage-hint"), b.triage);
  }

  function bind() {
    MF.wireChrome();
    document.getElementById("btn-refresh").onclick = () =>
      refresh().catch((e) => MF.flash(e, true));
    const qr = document.getElementById("btn-queue-refresh");
    if (qr) qr.onclick = () => refresh().then(() => MF.flash("校验排队已对账刷新", false)).catch((e) => MF.flash(e, true));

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
        const out = await MF.post("/api/codec/checksum", { hex });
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
