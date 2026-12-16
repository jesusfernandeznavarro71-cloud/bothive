/* File manager */
(function () {
  "use strict";

  const root = document.getElementById("fileManager");
  if (!root) return;

  const serverId = root.dataset.server;
  const listEl = document.getElementById("fmList");
  const crumbEl = document.getElementById("fmCrumb");
  const uploadInput = document.getElementById("fmUpload");
  const dropzone = document.getElementById("fmDrop");
  const editor = document.getElementById("editorModal");
  const editorTitle = document.getElementById("editorTitle");
  const editorBody = document.getElementById("editorContent");
  const editorSave = document.getElementById("editorSave");
  let currentPath = root.dataset.path || "";
  let editingPath = null;

  const api = (suffix) => "/servers/" + serverId + "/files" + suffix;

  function esc(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  async function jsonFetch(url, options) {
    const res = await fetch(url, options);
    let data = null;
    try { data = await res.json(); } catch (e) {}
    if (!res.ok || (data && data.ok === false)) {
      throw new Error((data && (data.error || data.detail)) || "Request failed");
    }
    if (options && options.method && options.method !== "GET" && window.consoleLog) {
      window.consoleLog("[panel] " + options.method + " " + url + " ✓");
    }
    return data;
  }

  function fileIcon(isDir) {
    if (isDir) {
      return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';
    }
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/></svg>';
  }

  const zipIcon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"/><path d="M10 5v14M14 8h.01M14 12h.01M14 16h.01"/></svg>';
  const unzipIcon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z"/><path d="M12 9v7M9 13l3 3 3-3"/></svg>';

  function renderCrumb(path) {
    const parts = path ? path.split("/") : [];
    let html = '<button data-crumb="">Home</button>';
    let acc = "";
    parts.forEach((p) => {
      acc = acc ? acc + "/" + p : p;
      html += '<span class="sep">/</span><button data-crumb="' + esc(acc) + '">' + esc(p) + "</button>";
    });
    crumbEl.innerHTML = html;
  }

  function render(data) {
    currentPath = (data.path || "").replace(/^\.\/?/, "");
    renderCrumb(currentPath);
    if (!data.entries.length) {
      listEl.innerHTML = '<div class="empty" style="padding:34px 16px"><p class="muted">This folder is empty.</p></div>';
      return;
    }
    let html = "";
    data.entries.forEach((e) => {
      const icon = fileIcon(e.is_dir);
      const size = e.is_dir ? "—" : window.fmtBytes(e.size);
      html +=
        '<div class="file-row">' +
        '<span class="file-ic ' + (e.is_dir ? "dir" : "") + '">' + icon + "</span>" +
        '<span class="file-name" data-open="' + esc(e.path) + '" data-dir="' + (e.is_dir ? "1" : "0") + '">' + esc(e.name) + "</span>" +
        '<span class="file-size">' + size + "</span>" +
        '<span class="file-mtime">' + esc(e.modified) + "</span>" +
        '<span class="file-actions">' +
        (e.is_dir
          ? '<button class="btn btn-icon btn-sm btn-ghost" title="Compress to ZIP" data-compress="' + esc(e.path) + '">' + zipIcon + "</button>"
          : (/\.zip$/i.test(e.name) ? '<button class="btn btn-icon btn-sm btn-ghost" title="Extract ZIP" data-extract="' + esc(e.path) + '">' + unzipIcon + "</button>" : "") +
            '<a class="btn btn-icon btn-sm btn-ghost" title="Download" href="' + api("/download") + "?path=" + encodeURIComponent(e.path) + '"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3v12M7 10l5 5 5-5M5 21h14"/></svg></a>') +
        '<button class="btn btn-icon btn-sm btn-ghost" title="Rename" data-rename="' + esc(e.path) + '" data-name="' + esc(e.name) + '"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg></button>' +
        '<button class="btn btn-icon btn-sm btn-ghost" title="Delete" data-delete="' + esc(e.path) + '" data-name="' + esc(e.name) + '"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6"/></svg></button>' +
        "</span></div>";
    });
    listEl.innerHTML = html;
  }

  async function load(path) {
    listEl.innerHTML = '<div class="muted small" style="padding:20px">Loading…</div>';
    try {
      const data = await jsonFetch(api("/list") + "?path=" + encodeURIComponent(path || ""));
      render(data);
    } catch (err) {
      listEl.innerHTML = '<div class="alert alert-err">' + esc(err.message) + "</div>";
    }
  }

  async function openEditor(path) {
    try {
      const data = await jsonFetch(api("/read") + "?path=" + encodeURIComponent(path));
      editingPath = path;
      editorTitle.textContent = path;
      editorBody.value = data.content;
      editor.classList.add("open");
      editorBody.focus();
    } catch (err) {
      window.toast(err.message, "err");
    }
  }

  async function saveEditor() {
    if (!editingPath) return;
    editorSave.disabled = true;
    try {
      await jsonFetch(api("/write"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: editingPath, content: editorBody.value }),
      });
      window.toast("File saved.", "ok");
      editor.classList.remove("open");
      load(currentPath);
    } catch (err) {
      window.toast(err.message, "err");
    } finally {
      editorSave.disabled = false;
    }
  }

  function closeEditor() { editor.classList.remove("open"); editingPath = null; }

  async function upload(files) {
    if (!files || !files.length) return;
    for (const file of files) {
      const fd = new FormData();
      fd.append("file", file);
      try {
        const res = await fetch(api("/upload") + "?path=" + encodeURIComponent(currentPath), { method: "POST", body: fd });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || "Upload failed");
        window.toast("Uploaded " + file.name, "ok");
        if (window.consoleLog) window.consoleLog("[panel] uploaded " + file.name);
      } catch (err) {
        window.toast(file.name + ": " + err.message, "err");
      }
    }
    load(currentPath);
  }

  /* ------------------------------------------------------------- listeners */
  listEl.addEventListener("click", async (e) => {
    const crumb = e.target.closest("[data-crumb]");
    if (crumb) { load(crumb.dataset.crumb); return; }

    const open = e.target.closest("[data-open]");
    if (open) {
      if (open.dataset.dir === "1") load(open.dataset.open);
      else openEditor(open.dataset.open);
      return;
    }

    const ren = e.target.closest("[data-rename]");
    if (ren) {
      const name = window.prompt("Rename to:", ren.dataset.name);
      if (!name || name === ren.dataset.name) return;
      try {
        await jsonFetch(api("/rename"), {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: ren.dataset.rename, new_name: name }),
        });
        window.toast("Renamed.", "ok");
        load(currentPath);
      } catch (err) { window.toast(err.message, "err"); }
      return;
    }

    const cmp = e.target.closest("[data-compress]");
    if (cmp) {
      if (!window.confirm('Compress "' + cmp.dataset.compress + '" into a ZIP?')) return;
      try {
        const data = await jsonFetch(api("/compress"), {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: cmp.dataset.compress }),
        });
        window.toast("Created " + data.path, "ok");
        load(currentPath);
      } catch (err) { window.toast(err.message, "err"); }
      return;
    }

    const ext = e.target.closest("[data-extract]");
    if (ext) {
      if (!window.confirm('Extract "' + ext.dataset.extract + '" into a new folder?')) return;
      try {
        const data = await jsonFetch(api("/decompress"), {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: ext.dataset.extract }),
        });
        window.toast("Extracted to " + data.path, "ok");
        load(currentPath);
      } catch (err) { window.toast(err.message, "err"); }
      return;
    }

    const del = e.target.closest("[data-delete]");
    if (del) {
      if (!window.confirm('Delete "' + del.dataset.name + '"? This cannot be undone.')) return;
      try {
        await jsonFetch(api("/delete"), {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: del.dataset.delete }),
        });
        window.toast("Deleted.", "ok");
        load(currentPath);
      } catch (err) { window.toast(err.message, "err"); }
    }
  });

  crumbEl.addEventListener("click", (e) => {
    const c = e.target.closest("[data-crumb]");
    if (c) load(c.dataset.crumb);
  });

  document.getElementById("fmNewFile").addEventListener("click", async () => {
    const name = window.prompt("New file name:");
    if (!name) return;
    try {
      await jsonFetch(api("/newfile"), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: currentPath, name }),
      });
      load(currentPath);
      openEditor(currentPath ? currentPath + "/" + name : name);
    } catch (err) { window.toast(err.message, "err"); }
  });

  document.getElementById("fmNewFolder").addEventListener("click", async () => {
    const name = window.prompt("New folder name:");
    if (!name) return;
    try {
      await jsonFetch(api("/mkdir"), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: currentPath, name }),
      });
      load(currentPath);
    } catch (err) { window.toast(err.message, "err"); }
  });

  document.getElementById("fmCompress").addEventListener("click", async () => {
    if (!currentPath) {
      window.toast("Open a folder inside the server first.", "err");
      return;
    }
    if (!window.confirm('Compress "' + currentPath + '" into a ZIP?')) return;
    try {
      const data = await jsonFetch(api("/compress"), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: currentPath }),
      });
      window.toast("Created " + data.path, "ok");
      load(currentPath);
    } catch (err) { window.toast(err.message, "err"); }
  });

  document.getElementById("fmRefresh").addEventListener("click", () => load(currentPath));
  document.getElementById("fmUploadBtn").addEventListener("click", () => uploadInput.click());
  uploadInput.addEventListener("change", () => { upload(uploadInput.files); uploadInput.value = ""; });

  if (dropzone) {
    dropzone.addEventListener("click", () => uploadInput.click());
    ["dragenter", "dragover"].forEach((ev) => dropzone.addEventListener(ev, (e) => { e.preventDefault(); dropzone.classList.add("drag"); }));
    ["dragleave", "drop"].forEach((ev) => dropzone.addEventListener(ev, (e) => { e.preventDefault(); dropzone.classList.remove("drag"); }));
    dropzone.addEventListener("drop", (e) => upload(e.dataTransfer.files));
  }

  editorSave.addEventListener("click", saveEditor);
  document.getElementById("editorClose").addEventListener("click", closeEditor);
  document.getElementById("editorCancel").addEventListener("click", closeEditor);
  editor.addEventListener("click", (e) => { if (e.target === editor) closeEditor(); });
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "s" && editor.classList.contains("open")) {
      e.preventDefault(); saveEditor();
    }
    if (e.key === "Escape" && editor.classList.contains("open")) closeEditor();
  });

  load(currentPath);
})();
