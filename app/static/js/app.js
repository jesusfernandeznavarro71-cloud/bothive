/* BotHive shared UI behaviour */
(function () {
  "use strict";

  const ICONS = {
    ok: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6 9 17l-5-5"/></svg>',
    err: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 8v5M12 16h.01"/></svg>',
    info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/></svg>',
  };

  function toast(message, type) {
    let host = document.getElementById("toasts");
    if (!host) {
      host = document.createElement("div");
      host.id = "toasts";
      document.body.appendChild(host);
    }
    const el = document.createElement("div");
    el.className = "toast " + (type === "ok" ? "ok" : type === "err" ? "err" : "");
    el.innerHTML = (ICONS[type] || ICONS.info) + "<span></span>";
    el.querySelector("span").textContent = message;
    host.appendChild(el);
    setTimeout(() => {
      el.style.transition = "opacity .25s ease, transform .25s ease";
      el.style.opacity = "0";
      el.style.transform = "translateX(12px)";
      setTimeout(() => el.remove(), 260);
    }, 4200);
  }
  window.toast = toast;

  function fmtDuration(seconds) {
    seconds = Math.max(0, Math.floor(seconds || 0));
    if (!seconds) return "0s";
    const d = Math.floor(seconds / 86400);
    const h = Math.floor((seconds % 86400) / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = seconds % 60;
    const parts = [];
    if (d) parts.push(d + "d");
    if (h) parts.push(h + "h");
    if (m && !d) parts.push(m + "m");
    if (!parts.length) parts.push(s + "s");
    return parts.join(" ");
  }
  window.fmtDuration = fmtDuration;

  function fmtBytes(n) {
    n = n || 0;
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0;
    while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
    return (i === 0 ? n.toFixed(0) : n.toFixed(1)) + " " + units[i];
  }
  window.fmtBytes = fmtBytes;

  function cap(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : s; }

  /* ---------------------------------------------------------- server monitor */
  const monitors = [];

  function initMonitor(root) {
    const id = root.dataset.monitor;
    const state = { root: root, id: id, timer: null };
    const q = (sel) => root.querySelector(sel);

    function setStatus(status) {
      root.querySelectorAll("[data-status-pill]").forEach((pill) => {
        pill.className = "pill pill-" + status;
        pill.innerHTML = '<span class="dot"></span>' + cap(status);
      });
    }

    function apply(d) {
      setStatus(d.status);
      root.querySelectorAll(".js-power").forEach((btn) => {
        const action = btn.dataset.action;
        const show = action === "start" ? d.status === "stopped" || d.status === "crashed" : d.status === "running";
        btn.style.display = show ? "" : "none";
      });
      const cpu = d.cpu || 0;
      const mem = d.mem_mb || 0;
      const memLimit = d.mem_limit_mb || 1;
      const disk = d.disk_used || 0;
      const diskLimit = (d.disk_limit_mb || 1) * 1048576;
      const cpuLimit = d.cpu_limit || 100;

      const cpuEl = q('[data-stat="cpu"]'); if (cpuEl) cpuEl.textContent = cpu.toFixed(0) + "%";
      const memEl = q('[data-stat="mem"]'); if (memEl) memEl.textContent = Math.round(mem) + " MB";
      const memSub = q('[data-stat="memSub"]'); if (memSub) memSub.textContent = "of " + memLimit + " MB";
      const upEl = q('[data-stat="uptime"]'); if (upEl) upEl.textContent = fmtDuration(d.uptime);
      const diskEl = q('[data-stat="disk"]'); if (diskEl) diskEl.textContent = fmtBytes(disk);
      const diskSub = q('[data-stat="diskSub"]'); if (diskSub) diskSub.textContent = "of " + fmtBytes(diskLimit);

      const setBar = (name, pct) => {
        const bar = q('[data-bar="' + name + '"]');
        if (bar) bar.style.width = Math.max(0, Math.min(100, pct)) + "%";
      };
      setBar("cpu", (cpu / Math.max(1, cpuLimit)) * 100);
      setBar("mem", (mem / memLimit) * 100);
      setBar("disk", (disk / diskLimit) * 100);
    }

    async function tick() {
      try {
        const res = await fetch("/servers/" + id + "/stats", { headers: { Accept: "application/json" } });
        if (!res.ok) return;
        apply(await res.json());
      } catch (e) { /* offline */ }
    }

    state.refresh = tick;
    state.timer = setInterval(tick, 3000);
    tick();
    monitors.push(state);
  }

  document.querySelectorAll("[data-monitor]").forEach(initMonitor);

  window.addEventListener("server:refresh", () => {
    monitors.forEach((m) => m.refresh());
  });

  /* ---------------------------------------------------------------- power */
  document.querySelectorAll(".js-power").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.server;
      const action = btn.dataset.action;
      btn.disabled = true;
      const original = btn.textContent.trim();
      btn.textContent = "Working…";
      try {
        const res = await fetch("/servers/" + id + "/power/" + action, { method: "POST" });
        const data = await res.json().catch(() => ({}));
        if (res.ok && data.ok) {
          toast("Server " + action + " request sent.", "ok");
          if (window.consoleLog) window.consoleLog("[panel] " + action + " requested for server " + id);
        } else {
          toast(data.message || data.detail || "Action failed.", "err");
          if (window.consoleLog) window.consoleLog("[panel] " + action + " failed: " + (data.message || data.detail || "unknown error"));
        }
      } catch (e) {
        toast("Network error while contacting the panel.", "err");
      } finally {
        btn.disabled = false;
        btn.textContent = original;
        window.dispatchEvent(new Event("server:refresh"));
      }
    });
  });

  /* ----------------------------------------------------------------- copy */
  document.addEventListener("click", (e) => {
    const el = e.target.closest("[data-copy]");
    if (!el) return;
    e.preventDefault();
    const value = el.dataset.copy;
    const done = () => toast("Copied to clipboard.", "ok");
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(value).then(done).catch(() => fallbackCopy(value, done));
    } else {
      fallbackCopy(value, done);
    }
  });

  function fallbackCopy(value, done) {
    const ta = document.createElement("textarea");
    ta.value = value;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); done(); } catch (e) { toast("Copy failed.", "err"); }
    ta.remove();
  }

  /* --------------------------------------------------------------- confirm */
  document.querySelectorAll("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (e) => {
      if (!window.confirm(form.dataset.confirm)) e.preventDefault();
    });
  });

  /* --------------------------------------------------------------- sidebar */
  const sidebar = document.querySelector(".sidebar");
  const toggle = document.querySelector(".sidebar-toggle");
  if (toggle && sidebar) {
    toggle.addEventListener("click", () => sidebar.classList.toggle("open"));
    document.addEventListener("click", (e) => {
      if (sidebar.classList.contains("open") && !sidebar.contains(e.target) && !toggle.contains(e.target)) {
        sidebar.classList.remove("open");
      }
    });
  }

  /* ----------------------------------------------------------- mobile nav */
  const menuToggle = document.getElementById("menuToggle");
  const siteLinks = document.getElementById("siteLinks");
  if (menuToggle && siteLinks) {
    menuToggle.addEventListener("click", () => siteLinks.classList.toggle("mobile-open"));
  }

  /* ------------------------------------------------------- dismiss alerts */
  document.querySelectorAll("[data-dismiss]").forEach((btn) => {
    btn.addEventListener("click", () => btn.closest(".alert").remove());
  });
})();
