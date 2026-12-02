(() => {
  const $ = (selector) => document.querySelector(selector);
  const state = { view: "drive", parentId: null, folderStack: [], items: [], layout: "grid", sort: "name", query: "", selected: null };
  const grid = $("#itemsGrid");
  const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
  const formatSize = (bytes) => {
    if (!bytes) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
    return `${(bytes / 1024 ** index).toFixed(index ? 1 : 0)} ${units[index]}`;
  };
  const formatDate = (value) => value ? new Date(value).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "";
  const request = async (url, options = {}) => {
    const response = await fetch(url, options);
    const type = response.headers.get("content-type") || "";
    const data = type.includes("application/json") ? await response.json() : null;
    if (!response.ok) throw new Error(data?.error || data?.message || `Request failed (${response.status})`);
    return data;
  };
  const toast = (message, error = false) => {
    const node = document.createElement("div");
    node.className = `toast${error ? " error" : ""}`;
    node.textContent = message;
    $("#toastRegion").append(node);
    setTimeout(() => node.remove(), 3800);
  };
  const iconFor = (item) => {
    if (item.kind === "folder") return ["folder", "▰"];
    const ext = item.name.split(".").pop().toLowerCase();
    if (["png", "jpg", "jpeg", "gif", "webp", "svg", "bmp", "heic"].includes(ext)) return ["image", "▧"];
    if (["mp4", "webm", "mov", "mkv", "avi", "m4v"].includes(ext)) return ["video", "▶"];
    if (["mp3", "wav", "ogg", "m4a", "flac", "aac"].includes(ext)) return ["audio", "♫"];
    if (ext === "pdf") return ["pdf", "PDF"];
    if (["doc", "docx", "txt", "md", "rtf", "odt"].includes(ext)) return ["doc", ext === "txt" ? "TXT" : "DOC"];
    if (["xls", "xlsx", "csv", "ods"].includes(ext)) return ["doc", "XLS"];
    if (["ppt", "pptx", "odp"].includes(ext)) return ["doc", "PPT"];
    if (["zip", "rar", "7z", "tar", "gz"].includes(ext)) return ["archive", "ZIP"];
    return ["other", ext.length <= 4 ? ext.toUpperCase() : "···"];
  };
  const currentLabel = () => ({ drive: "My Drive", recent: "Recent", starred: "Starred", trash: "Trash", storage: "Storage" })[state.view] || "Search results";
  const breadcrumb = () => {
    if (state.view !== "drive") {
      $("#breadcrumbs").innerHTML = `<span class="crumb-current">${escapeHtml(currentLabel())}</span>`;
      return;
    }
    const crumbs = [{ id: null, name: "My Drive" }, ...state.folderStack];
    $("#breadcrumbs").innerHTML = crumbs.map((crumb, index) => `<button class="${index === crumbs.length - 1 ? "crumb-current" : ""}" data-crumb="${escapeHtml(crumb.id || "")}">${escapeHtml(crumb.name)}</button>${index < crumbs.length - 1 ? "<span>›</span>" : ""}`).join("");
    $("#breadcrumbs").querySelectorAll("[data-crumb]").forEach((button) => button.addEventListener("click", () => {
      const id = button.dataset.crumb || null;
      const index = state.folderStack.findIndex((entry) => entry.id === id);
      state.folderStack = id ? state.folderStack.slice(0, index + 1) : [];
      state.parentId = id;
      loadItems();
    }));
  };
  const setTitle = () => {
    const title = state.view === "drive" && state.folderStack.length ? state.folderStack.at(-1).name : currentLabel();
    $("#pageTitle").textContent = title;
    $("#pageSubtitle").textContent = state.view === "trash" ? "Deleted items stay here until you restore or remove them." : state.query ? `Results for “${state.query}”` : state.view === "drive" ? "A home for everything you share." : state.view === "recent" ? "The latest files and folders across your drive." : state.view === "starred" ? "Your bookmarked items, all in one place." : state.view === "storage" ? "A live snapshot of files saved on this computer." : "";
    breadcrumb();
    $("#newFolderButton").classList.toggle("hidden", state.view !== "drive" || Boolean(state.query));
    $("#sortSelect").value = state.sort;
  };
  const render = (items) => {
    state.items = items;
    grid.classList.toggle("grid-list", state.layout === "list");
    grid.replaceChildren();
    $("#loadingState").classList.add("hidden");
    $("#emptyState").classList.toggle("hidden", items.length > 0);
    $("#itemsHeading").classList.toggle("hidden", !items.length);
    $("#itemCount").textContent = items.length ? (state.view === "storage" ? "Recently uploaded" : "Your files") : "";
    $("#countLabel").textContent = items.length ? `${items.length} item${items.length === 1 ? "" : "s"}` : "";
    if (!items.length) {
      $("#emptyTitle").textContent = state.view === "trash" ? "Trash is empty" : state.query ? "No results found" : "Nothing here yet";
      $("#emptyText").textContent = state.view === "trash" ? "Deleted files and folders will show up here." : "Upload a file or create a folder to get started.";
      $("#emptyUpload").classList.toggle("hidden", state.view !== "drive" || Boolean(state.query));
      $("#statsStrip").classList.toggle("hidden", !["drive", "storage"].includes(state.view) || Boolean(state.query));
      return;
    }
    $("#statsStrip").classList.toggle("hidden", !["drive", "storage"].includes(state.view) || Boolean(state.query));
    for (const item of items) {
      const [type, glyph] = iconFor(item);
      const card = document.createElement("article");
      card.className = `item-card${state.selected === item.id ? " selected-card" : ""}`;
      card.dataset.itemId = item.id;
      card.innerHTML = `<div class="card-top"><div class="file-icon type-${type}">${escapeHtml(glyph)}</div><button class="card-menu" aria-label="Actions for ${escapeHtml(item.name)}">···</button></div>
        <div class="card-name" title="${escapeHtml(item.name)}">${escapeHtml(item.name)}${item.starred ? '<span class="star-mark"> ★</span>' : ""}</div>
        <div class="card-meta"><span class="meta-size">${item.kind === "folder" ? "Folder" : formatSize(item.size)}</span><span class="meta-date">${formatDate(item.updated_at)}</span></div>`;
      card.querySelector(".card-name").addEventListener("click", () => {
        if (state.view === "trash") return;
        item.kind === "folder" ? openFolder(item) : openPreview(item);
      });
      card.querySelector(".card-menu").addEventListener("click", (event) => showContextMenu(event, item));
      card.addEventListener("contextmenu", (event) => { event.preventDefault(); showContextMenu(event, item); });
      card.addEventListener("click", (event) => {
        if (event.target.closest(".card-menu,.card-name")) return;
        state.selected = state.selected === item.id ? null : item.id;
        render(state.items);
        renderSelection();
      });
      grid.append(card);
    }
    renderSelection();
  };
  const loadItems = async () => {
    state.query = $("#searchInput").value.trim();
    setTitle();
    $("#loadingState").classList.remove("hidden");
    $("#emptyState").classList.add("hidden");
    grid.replaceChildren();
    try {
      let url;
      if (state.query) url = `/api/search?q=${encodeURIComponent(state.query)}`;
      else if (state.view === "recent") url = "/api/recent";
      else if (state.view === "starred") url = "/api/starred";
      else if (state.view === "trash") url = "/api/trash";
      else if (state.view === "storage") {
        const stats = await request("/api/stats");
        render(stats.recent || []);
        return;
      }
      else url = `/api/items?parent_id=${encodeURIComponent(state.parentId || "")}&sort=${state.sort}`;
      const data = await request(url);
      render(data.items || []);
    } catch (error) { $("#loadingState").classList.add("hidden"); toast(error.message, true); }
  };
  const loadStats = async () => {
    try {
      const stats = await request("/api/stats");
      $("#statFiles").textContent = stats.files.toLocaleString();
      $("#statFolders").textContent = stats.folders.toLocaleString();
      $("#statUsed").textContent = formatSize(stats.storage_used);
      const capacity = stats.storage_limit || stats.disk_total;
      const pct = capacity ? Math.min(100, stats.storage_used / capacity * 100) : 0;
      $("#storageBar").style.width = `${pct}%`;
      $("#storagePercent").textContent = stats.storage_limit ? `${Math.round(pct)}%` : formatSize(stats.storage_used);
      $("#storageCaption").textContent = stats.storage_limit ? `${formatSize(stats.storage_used)} of ${formatSize(stats.storage_limit)} used` : `${formatSize(stats.disk_free)} free on this computer`;
    } catch { $("#storageCaption").textContent = "Storage information unavailable"; }
  };
  const openFolder = (item) => {
    state.view = "drive";
    state.query = "";
    $("#searchInput").value = "";
    state.parentId = item.id;
    state.folderStack.push({ id: item.id, name: item.name });
    document.querySelectorAll(".nav-item[data-view]").forEach((button) => button.classList.toggle("active", button.dataset.view === "drive"));
    loadItems();
  };
  const renderSelection = () => {
    const item = state.items.find((entry) => entry.id === state.selected);
    const bar = $("#selectionToolbar");
    bar.classList.toggle("hidden", !item);
    if (!item) return;
    bar.innerHTML = `<span>${escapeHtml(item.name)} selected</span><button data-action="rename">Rename</button><button data-action="move">Move</button><button data-action="star">${item.starred ? "Unstar" : "Star"}</button><button data-action="share">Copy link</button><button data-action="delete">${state.view === "trash" ? "Restore" : "Move to Trash"}</button>`;
    bar.querySelectorAll("button").forEach((button) => button.addEventListener("click", () => doAction(button.dataset.action, item)));
  };
  const showContextMenu = (event, item) => {
    const menu = $("#contextMenu");
    const inTrash = state.view === "trash";
    const actions = inTrash ? [["restore", "Restore"], ["permanent", "Delete forever", true]] :
      [["open", item.kind === "folder" ? "Open folder" : "Preview"], ["rename", "Rename"], ["move", "Move"], ["star", item.starred ? "Remove from Starred" : "Add to Starred"], ["share", item.kind === "folder" ? "Copy folder link" : "Copy download link"], ["delete", "Move to Trash", true]];
    menu.innerHTML = actions.map(([action, label, danger]) => `<button class="${danger ? "danger" : ""}" data-action="${action}">${label}</button>`).join("");
    menu.classList.remove("hidden");
    const bounds = menu.getBoundingClientRect();
    menu.style.left = `${Math.min(event.clientX, innerWidth - bounds.width - 8)}px`;
    menu.style.top = `${Math.min(event.clientY, innerHeight - bounds.height - 8)}px`;
    menu.querySelectorAll("button").forEach((button) => button.addEventListener("click", () => { menu.classList.add("hidden"); doAction(button.dataset.action, item); }));
  };
  const closeModal = () => $("#modalBackdrop").classList.add("hidden");
  const showDialog = ({ title, body, actions = [] }) => {
    $("#modalTitle").textContent = title;
    $("#modalBody").innerHTML = body;
    $("#modalActions").innerHTML = actions.map((action, index) => `<button data-index="${index}" class="${action.primary ? "action-primary" : ""} ${action.danger ? "action-danger" : ""}">${escapeHtml(action.label)}</button>`).join("");
    $("#modalActions").querySelectorAll("button").forEach((button, index) => button.addEventListener("click", actions[index].run));
    $("#modalBackdrop").classList.remove("hidden");
    setTimeout(() => $("#modalBody").querySelector("input")?.focus(), 40);
  };
  const createFolder = () => showDialog({
    title: "Create a folder",
    body: `<label>Folder name<input id="folderName" maxlength="255" placeholder="New folder"></label>`,
    actions: [{ label: "Cancel", run: closeModal }, { label: "Create folder", primary: true, run: async () => {
      const name = $("#folderName").value.trim();
      if (!name) return toast("Enter a folder name", true);
      try { await request("/api/folders", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name, parent_id: state.parentId }) }); closeModal(); toast("Folder created"); loadItems(); }
      catch (error) { toast(error.message, true); }
    } }],
  });
  const doAction = async (action, item) => {
    if (action === "open") return item.kind === "folder" ? openFolder(item) : openPreview(item);
    if (action === "rename") return showDialog({
      title: `Rename ${item.kind}`,
      body: `<label>New name<input id="renameValue" maxlength="255" value="${escapeHtml(item.name)}"></label>`,
      actions: [{ label: "Cancel", run: closeModal }, { label: "Save", primary: true, run: async () => {
        try { await request(`/api/items/${item.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: $("#renameValue").value.trim() }) }); closeModal(); toast("Name updated"); loadItems(); }
        catch (error) { toast(error.message, true); }
      } }],
    });
    if (action === "move") {
      try {
        const { items: folders } = await request("/api/folders");
        const available = folders.filter((folder) => folder.id !== item.id);
        showDialog({
          title: "Move item",
          body: `<label>Choose a destination<select id="moveParent"><option value="">My Drive</option>${available.map((folder) => `<option value="${folder.id}">${escapeHtml(folder.name)}</option>`).join("")}</select></label>`,
          actions: [{ label: "Cancel", run: closeModal }, { label: "Move", primary: true, run: async () => {
        try { await request(`/api/items/${item.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ parent_id: $("#moveParent").value.trim() || null }) }); closeModal(); toast("Item moved"); loadItems(); }
        catch (error) { toast(error.message, true); }
          } }],
        });
      } catch (error) { toast(error.message, true); }
      return;
    }
    if (action === "star") {
      try { await request(`/api/items/${item.id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ starred: !item.starred }) }); toast(item.starred ? "Removed from Starred" : "Added to Starred"); loadItems(); }
      catch (error) { toast(error.message, true); }
      return;
    }
    if (action === "share") {
      const link = new URL(item.kind === "file" ? `/api/files/${item.id}/download` : `/?share=${item.id}`, location.origin).href;
      try { await navigator.clipboard.writeText(link); toast("Public link copied to clipboard"); }
      catch { showDialog({ title: "Public link", body: `<input readonly value="${escapeHtml(link)}">`, actions: [{ label: "Close", primary: true, run: closeModal }] }); }
      return;
    }
    if (action === "delete") {
      if (state.view === "trash") return doAction("restore", item);
      return showDialog({ title: "Move to Trash?", body: `<p><strong>${escapeHtml(item.name)}</strong>${item.kind === "folder" ? " and everything inside it" : ""} will be moved to Trash. You can restore it later.</p>`, actions: [{ label: "Cancel", run: closeModal }, { label: "Move to Trash", danger: true, run: async () => {
        try { await request(`/api/items/${item.id}`, { method: "DELETE" }); closeModal(); state.selected = null; toast("Moved to Trash"); loadItems(); loadStats(); }
        catch (error) { toast(error.message, true); }
      } }] });
    }
    if (action === "restore") {
      try { await request(`/api/trash/${item.id}/restore`, { method: "POST" }); toast("Item restored"); loadItems(); loadStats(); }
      catch (error) { toast(error.message, true); }
      return;
    }
    if (action === "permanent") return showDialog({ title: "Delete forever?", body: `<p><strong>${escapeHtml(item.name)}</strong> will be permanently deleted from this computer. This cannot be undone.</p>`, actions: [{ label: "Cancel", run: closeModal }, { label: "Delete forever", danger: true, run: async () => {
      try { await request(`/api/trash/${item.id}`, { method: "DELETE" }); closeModal(); toast("Permanently deleted"); loadItems(); loadStats(); }
      catch (error) { toast(error.message, true); }
    } }] });
  };
  const openPreview = async (item) => {
    const ext = item.name.split(".").pop().toLowerCase();
    const previewUrl = `/api/files/${item.id}/preview`;
    const downloadUrl = `/api/files/${item.id}/download`;
    const type = item.mime_type || "";
    let body;
    if (type.startsWith("image/")) body = `<img class="preview-frame" src="${previewUrl}" alt="${escapeHtml(item.name)}">`;
    else if (type.startsWith("video/")) body = `<video class="preview-frame" src="${previewUrl}" controls autoplay></video>`;
    else if (type.startsWith("audio/")) body = `<audio class="preview-frame" src="${previewUrl}" controls autoplay></audio>`;
    else if (type === "application/pdf" || ext === "pdf") body = `<iframe class="preview-frame" src="${previewUrl}" title="${escapeHtml(item.name)}"></iframe>`;
    else {
      try {
        const response = await fetch(previewUrl);
        if (!response.ok) throw new Error((await response.json()).error || "Preview is not available for this file type");
        const data = await response.json();
        body = `<pre>${escapeHtml(data.text)}</pre>`;
      } catch (error) {
        body = `<p>${escapeHtml(error.message)}<br><br><a href="${downloadUrl}">Download ${escapeHtml(item.name)}</a></p>`;
      }
    }
    showDialog({ title: item.name, body, actions: [{ label: "Download", run: () => { location.href = downloadUrl; } }, { label: "Close", primary: true, run: closeModal }] });
  };
  const startUpload = (files) => {
    if (!files.length) return;
    $("#uploadPanel").classList.remove("hidden");
    for (const file of files) {
      const row = document.createElement("div");
      row.className = "upload-row";
      row.innerHTML = `<div class="upload-row-head"><span title="${escapeHtml(file.name)}">${escapeHtml(file.name)}</span><span>0%</span></div><div class="progress-track"><span></span></div>`;
      $("#uploadList").prepend(row);
      const xhr = new XMLHttpRequest();
      const form = new FormData();
      form.append("files", file);
      if (state.parentId) form.append("parent_id", state.parentId);
      xhr.open("POST", "/api/upload");
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) {
          const progress = Math.round(event.loaded / event.total * 100);
          row.querySelector(".upload-row-head span:last-child").textContent = `${progress}%`;
          row.querySelector(".progress-track span").style.width = `${progress}%`;
        }
      };
      xhr.onload = () => {
        const response = JSON.parse(xhr.responseText || "{}");
        const error = response.errors?.[0]?.error || response.error;
        row.querySelector(".upload-row-head span:last-child").textContent = xhr.status >= 400 || error ? "Failed" : "Done";
        row.querySelector(".progress-track span").style.background = xhr.status >= 400 || error ? "#c85151" : "#25aa83";
        if (error) toast(`${file.name}: ${error}`, true);
        else toast(`${file.name} uploaded`);
        loadItems(); loadStats();
      };
      xhr.onerror = () => { row.querySelector(".upload-row-head span:last-child").textContent = "Failed"; toast(`Upload failed: ${file.name}`, true); };
      xhr.send(form);
    }
  };
  $("#uploadButton").addEventListener("click", () => $("#fileInput").click());
  $("#topUpload").addEventListener("click", () => $("#fileInput").click());
  $("#emptyUpload").addEventListener("click", () => $("#fileInput").click());
  $("#fileInput").addEventListener("change", (event) => { startUpload([...event.target.files]); event.target.value = ""; });
  $("#newFolderButton").addEventListener("click", createFolder);
  $("#sortSelect").addEventListener("change", (event) => { state.sort = event.target.value; loadItems(); });
  document.querySelectorAll(".nav-item[data-view]").forEach((button) => button.addEventListener("click", () => {
    state.view = button.dataset.view; state.parentId = null; state.folderStack = []; state.selected = null;
    $("#searchInput").value = ""; document.querySelectorAll(".nav-item[data-view]").forEach((item) => item.classList.toggle("active", item === button));
    $("#sidebar").classList.remove("open"); loadItems();
  }));
  document.querySelectorAll(".view-toggle button").forEach((button) => button.addEventListener("click", () => {
    state.layout = button.dataset.layout;
    document.querySelectorAll(".view-toggle button").forEach((item) => item.classList.toggle("selected", item === button));
    render(state.items);
  }));
  $("#searchInput").addEventListener("input", () => {
    if ($("#searchInput").value.trim()) { state.view = "search"; state.parentId = null; state.folderStack = []; }
    else if (state.view === "search") state.view = "drive";
    loadItems();
  });
  $("#searchInput").addEventListener("keydown", (event) => { if (event.key === "Escape") { $("#searchInput").value = ""; state.view = "drive"; loadItems(); } });
  document.addEventListener("keydown", (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") { event.preventDefault(); $("#searchInput").focus(); }
    if (event.key === "Escape") { $("#contextMenu").classList.add("hidden"); closeModal(); }
  });
  $("#themeToggle").addEventListener("click", () => document.body.classList.toggle("dark"));
  $("#mobileMenu").addEventListener("click", () => $("#sidebar").classList.toggle("open"));
  $("#closeUploads").addEventListener("click", () => $("#uploadPanel").classList.add("hidden"));
  $("#modalClose").addEventListener("click", closeModal);
  $("#modalBackdrop").addEventListener("click", (event) => { if (event.target === $("#modalBackdrop")) closeModal(); });
  document.addEventListener("click", (event) => {
    if (!event.target.closest("#contextMenu,.card-menu")) $("#contextMenu").classList.add("hidden");
    if (innerWidth <= 650 && !event.target.closest("#sidebar,#mobileMenu")) $("#sidebar").classList.remove("open");
  });
  const dropZone = $("#dropZone");
  ["dragenter", "dragover"].forEach((name) => dropZone.addEventListener(name, (event) => { event.preventDefault(); dropZone.classList.add("dragover"); }));
  ["dragleave", "drop"].forEach((name) => dropZone.addEventListener(name, (event) => { event.preventDefault(); dropZone.classList.remove("dragover"); }));
  dropZone.addEventListener("drop", (event) => startUpload([...event.dataTransfer.files]));
  document.addEventListener("dragover", (event) => event.preventDefault());
  document.addEventListener("drop", (event) => { if (!event.target.closest("#dropZone")) { event.preventDefault(); if (event.dataTransfer.files.length) startUpload([...event.dataTransfer.files]); } });
  $("#selectionToolbar").addEventListener("click", (event) => { const action = event.target.dataset.action; const item = state.items.find((entry) => entry.id === state.selected); if (action && item) doAction(action, item); });
  const sharedId = new URLSearchParams(location.search).get("share");
  if (sharedId) {
    request(`/api/share/${encodeURIComponent(sharedId)}`).then(({ item }) => {
      if (item.kind === "file") openPreview(item);
      else openFolder(item);
    }).catch((error) => toast(error.message, true));
  }
  loadItems(); loadStats();
})();
