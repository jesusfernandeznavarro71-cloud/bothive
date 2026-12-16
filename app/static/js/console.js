/* Live console: WebSocket first, HTTP polling fallback */
(function () {
  "use strict";

  const root = document.getElementById("consoleApp");
  if (!root) return;

  const serverId = root.dataset.server;
  const output = document.getElementById("consoleOutput");
  const form = document.getElementById("consoleForm");
  const input = document.getElementById("consoleInput");
  const conn = document.getElementById("connState");
  const autoscrollBox = document.getElementById("autoscroll");
  const lines = [];
  const history = [];
  let historyIndex = 0;
  let ws = null;
  let retry = 0;
  let manualClose = false;
  let polling = false;
  let pollTimer = null;
  let lastTotal = 0;

  function setConn(online, label) {
    if (!conn) return;
    const text = label || (online ? "Live" : "Reconnecting…");
    conn.innerHTML =
      '<span class="dot" style="background:' +
      (online ? "#35d07f" : "#ffc247") +
      '"></span> ' +
      text;
  }

  function classify(line) {
    if (line.startsWith("[panel]")) return "panel";
    if (/error|exception|traceback|failed|fatal/i.test(line)) return "err";
    return "";
  }

  function append(line) {
    const span = document.createElement("span");
    span.className = "ln " + classify(line);
    span.textContent = line;
    output.appendChild(span);
    lines.push(line);
    while (output.childElementCount > 3000) output.removeChild(output.firstChild);
    if (lines.length > 5000) lines.shift();
    if (!autoscrollBox || autoscrollBox.checked) output.scrollTop = output.scrollHeight;
  }

  window.consoleLog = append;

  function updateStatus(msg) {
    const s = msg.status;
    if (!s) return;
    document.querySelectorAll("[data-status-pill]").forEach((pill) => {
      pill.className = "pill pill-" + s;
      pill.innerHTML = '<span class="dot"></span>' + s.charAt(0).toUpperCase() + s.slice(1);
    });
    document.querySelectorAll(".js-power").forEach((btn) => {
      const action = btn.dataset.action;
      const show = action === "start" ? s === "stopped" || s === "crashed" : s === "running";
      btn.style.display = show ? "" : "none";
    });
    const up = document.querySelector('[data-stat="uptime"]');
    if (up && window.fmtDuration) up.textContent = window.fmtDuration(msg.uptime);
    const mem = document.querySelector('[data-stat="mem"]');
    if (mem && msg.mem_mb !== undefined) mem.textContent = Math.round(msg.mem_mb) + " MB";
  }

  function startPolling() {
    if (polling || manualClose) return;
    polling = true;
    setConn(false, "Polling…");

    const tick = async () => {
      if (!polling) return;
      try {
        const res = await fetch("/servers/" + serverId + "/console/logs", { cache: "no-store" });
        if (!res.ok) throw new Error("HTTP " + res.status);
        const data = await res.json();
        if (typeof data.total === "number" && data.total < lastTotal) {
          output.innerHTML = "";
          lines.length = 0;
          lastTotal = 0;
        }
        const delta = Math.max(0, (data.total || 0) - lastTotal);
        if (delta > 0) {
          (data.lines || []).slice(-delta).forEach(append);
          lastTotal = data.total;
        }
        updateStatus({ status: data.status, uptime: data.uptime, mem_mb: data.mem_mb });
        setConn(true, "Polling");
      } catch (err) {
        setConn(false, "Reconnecting…");
      }
      if (polling) pollTimer = setTimeout(tick, 2000);
    };

    tick();
  }

  function stopPolling() {
    polling = false;
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function connect() {
    if (manualClose || polling) return;
    const proto = location.protocol === "https:" ? "wss" : "ws";
    try {
      ws = new WebSocket(proto + "://" + location.host + "/ws/servers/" + serverId + "/console");
    } catch (err) {
      startPolling();
      return;
    }
    ws.onopen = function () {
      retry = 0;
      stopPolling();
      setConn(true);
    };
    ws.onmessage = function (e) {
      let msg;
      try { msg = JSON.parse(e.data); } catch (err) { return; }
      if (msg.type === "log") append(msg.line);
      else if (msg.type === "status") updateStatus(msg);
    };
    ws.onclose = function () {
      setConn(false);
      if (manualClose) return;
      startPolling();
    };
    ws.onerror = function () { try { ws.close(); } catch (e) {} };
  }

  async function sendCommand(cmd) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "command", command: cmd }));
      append("[panel] > " + cmd);
      return true;
    }
    try {
      const res = await fetch("/servers/" + serverId + "/console/command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ command: cmd }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.ok === false) {
        throw new Error(data.message || data.detail || "Send failed");
      }
      append("[panel] > " + cmd);
      return true;
    } catch (err) {
      if (window.toast) window.toast(err.message || "Console is not connected yet.", "err");
      return false;
    }
  }

  if (form) {
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      const cmd = input.value.trim();
      if (!cmd) return;
      sendCommand(cmd).then((ok) => {
        if (!ok) return;
        history.push(cmd);
        historyIndex = history.length;
        input.value = "";
      });
    });
  }

  if (input) {
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowUp") {
        if (!history.length) return;
        e.preventDefault();
        historyIndex = Math.max(0, historyIndex - 1);
        input.value = history[historyIndex] || "";
      } else if (e.key === "ArrowDown") {
        if (!history.length) return;
        e.preventDefault();
        if (historyIndex < history.length - 1) {
          historyIndex += 1;
          input.value = history[historyIndex];
        } else {
          historyIndex = history.length;
          input.value = "";
        }
      }
    });
  }

  const clearBtn = document.getElementById("clearConsole");
  if (clearBtn) clearBtn.addEventListener("click", function () { output.innerHTML = ""; lines.length = 0; });

  const downloadBtn = document.getElementById("downloadLogs");
  if (downloadBtn) {
    downloadBtn.addEventListener("click", function () {
      const blob = new Blob([lines.join("\n")], { type: "text/plain" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "server-" + serverId + "-console.log";
      a.click();
      URL.revokeObjectURL(a.href);
    });
  }

  window.addEventListener("beforeunload", function () {
    manualClose = true;
    stopPolling();
    if (ws) ws.close();
  });

  connect();
})();
