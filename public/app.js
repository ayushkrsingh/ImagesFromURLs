(() => {
  "use strict";

  const state = {
    jobId: null,
    sourceUrl: "",
    pageTitle: "",
    images: [],
    skipped: [],
    selectedIds: new Set(),
    filteredImages: [],
    activeFormat: "ALL",
    filterSize: "0",
    filterSource: "all",
    sortBy: "order",
    viewMode: "original", // "original" | "square"
    eventSource: null,
    isRunning: false,
    lightboxIndex: -1,
    totalCandidates: 0,
    checkedCount: 0,
    renderScheduled: false,
  };

  const $ = (id) => document.getElementById(id);

  const els = {
    mainContainer: $("mainContainer"),
    themeToggle: $("themeToggle"),
    heroSection: $("heroSection"),
    extractForm: $("extractForm"),
    urlInput: $("urlInput"),
    clearUrlBtn: $("clearUrlBtn"),
    pasteUrlBtn: $("pasteUrlBtn"),
    extractBtn: $("extractBtn"),
    cancelBtn: $("cancelBtn"),
    optionsToggle: $("optionsToggle"),
    optionsPanel: $("optionsPanel"),
    errorBanner: $("errorBanner"),
    errorText: $("errorText"),
    dismissErrorBtn: $("dismissErrorBtn"),
    progressCard: $("progressCard"),
    progressMessage: $("progressMessage"),
    progressCounter: $("progressCounter"),
    progressFill: $("progressFill"),
    progressSub: $("progressSub"),
    resultsSection: $("resultsSection"),
    pageTitle: $("pageTitle"),
    sourceLink: $("sourceLink"),
    statVerified: $("statVerified"),
    statSkipped: $("statSkipped"),
    statSize: $("statSize"),
    statTime: $("statTime"),
    filterSearch: $("filterSearch"),
    formatChips: $("formatChips"),
    selectVisibleBtn: $("selectVisibleBtn"),
    deselectAllBtn: $("deselectAllBtn"),
    invertSelectionBtn: $("invertSelectionBtn"),
    shownCountHint: $("shownCountHint"),
    viewOriginalBtn: $("viewOriginalBtn"),
    viewSquareBtn: $("viewSquareBtn"),
    floatingDock: $("floatingDock"),
    selectedCountLabel: $("selectedCountLabel"),
    selectedSizeLabel: $("selectedSizeLabel"),
    zipFolders: $("zipFolders"),
    zipManifest: $("zipManifest"),
    downloadZipBtn: $("downloadZipBtn"),
    downloadZipLabel: $("downloadZipLabel"),
    galleryGrid: $("galleryGrid"),
    emptyState: $("emptyState"),
    emptyStateText: $("emptyStateText"),
    resetFiltersBtn: $("resetFiltersBtn"),
    skippedDrawer: $("skippedDrawer"),
    skippedBadge: $("skippedBadge"),
    skippedBody: $("skippedBody"),
    lightbox: $("lightbox"),
    lightboxBackdrop: $("lightboxBackdrop"),
    lbFilename: $("lbFilename"),
    lbToggleSelect: $("lbToggleSelect"),
    lbSelectLabel: $("lbSelectLabel"),
    lbCheckerToggle: $("lbCheckerToggle"),
    lbCopyUrl: $("lbCopyUrl"),
    lbOpenOrig: $("lbOpenOrig"),
    lbDownload: $("lbDownload"),
    lbClose: $("lbClose"),
    lbStage: $("lbStage"),
    lbImg: $("lbImg"),
    lbPrev: $("lbPrev"),
    lbNext: $("lbNext"),
    lbMeta: $("lbMeta"),
    toastStack: $("toastStack"),
  };

  // Subtle Material ripple on press
  document.addEventListener("pointerdown", (e) => {
    const target = e.target.closest(".ripple-target");
    if (!target || target.disabled) return;
    const rect = target.getBoundingClientRect();
    const size = Math.max(rect.width, rect.height);
    const wave = document.createElement("span");
    wave.className = "ripple-wave";
    wave.style.width = `${size}px`;
    wave.style.height = `${size}px`;
    wave.style.left = `${e.clientX - rect.left - size / 2}px`;
    wave.style.top = `${e.clientY - rect.top - size / 2}px`;
    target.appendChild(wave);
    setTimeout(() => wave.remove(), 560);
  });

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    let i = 0;
    let val = bytes;
    while (val >= 1024 && i < units.length - 1) {
      val /= 1024;
      i++;
    }
    return `${val < 10 && i > 0 ? val.toFixed(1) : Math.round(val)} ${units[i]}`;
  }

  function showToast(message, type = "info") {
    const t = document.createElement("div");
    t.className = `toast ${type}`;
    t.textContent = message;
    els.toastStack.appendChild(t);
    setTimeout(() => {
      t.style.opacity = "0";
      t.style.transform = "translateY(-6px)";
      t.style.transition = "opacity 0.18s, transform 0.18s";
      setTimeout(() => t.remove(), 200);
    }, 2600);
  }

  function showError(msg) {
    els.errorText.textContent = msg;
    els.errorBanner.classList.remove("hidden");
  }

  function hideError() {
    els.errorBanner.classList.add("hidden");
  }

  // Theme initialization (respects saved preference, falls back to system)
  const savedTheme = localStorage.getItem("imgbundle_theme");
  const systemDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  const initialTheme = savedTheme === "light" || savedTheme === "dark" ? savedTheme : (systemDark ? "dark" : "light");
  document.documentElement.setAttribute("data-theme", initialTheme);

  els.themeToggle.addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") || "light";
    const next = cur === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("imgbundle_theme", next);
  });

  // View Mode (Original natural masonry vs Square uniform tiles)
  function applyViewMode(mode) {
    state.viewMode = mode === "square" ? "square" : "original";
    els.galleryGrid.classList.toggle("view-original", state.viewMode === "original");
    els.galleryGrid.classList.toggle("view-square", state.viewMode === "square");
    els.viewOriginalBtn.classList.toggle("active", state.viewMode === "original");
    els.viewSquareBtn.classList.toggle("active", state.viewMode === "square");
    localStorage.setItem("imgbundle_view", state.viewMode);
  }
  const savedView = localStorage.getItem("imgbundle_view");
  if (savedView === "square" || savedView === "original") applyViewMode(savedView);
  els.viewOriginalBtn.addEventListener("click", () => applyViewMode("original"));
  els.viewSquareBtn.addEventListener("click", () => applyViewMode("square"));

  // Custom Bubbly Dropdowns
  const customSelects = [];

  function closeAllSelects(except = null) {
    for (const s of customSelects) {
      if (s.root !== except) s.close();
    }
  }

  document.querySelectorAll(".m3-select").forEach((root) => {
    const key = root.dataset.select;
    const trigger = root.querySelector(".m3-select-trigger");
    const labelEl = root.querySelector(".m3-select-label");
    const menu = root.querySelector(".m3-select-menu");
    const options = Array.from(menu.querySelectorAll('li[role="option"]'));
    let focusedIdx = 0;

    function open() {
      closeAllSelects(root);
      root.classList.add("open");
      menu.classList.remove("hidden");
      trigger.setAttribute("aria-expanded", "true");
      focusedIdx = Math.max(0, options.findIndex((o) => o.getAttribute("aria-selected") === "true"));
      updateFocus();
    }

    function close() {
      root.classList.remove("open");
      menu.classList.add("hidden");
      trigger.setAttribute("aria-expanded", "false");
    }

    function updateFocus() {
      options.forEach((o, i) => o.classList.toggle("focused", i === focusedIdx));
    }

    function setValue(val, silent = false) {
      const target = options.find((o) => o.dataset.value === String(val)) || options[0];
      options.forEach((o) => o.setAttribute("aria-selected", o === target ? "true" : "false"));
      labelEl.textContent = target.textContent;
      if (key === "size") state.filterSize = target.dataset.value;
      else if (key === "source") state.filterSource = target.dataset.value;
      else if (key === "sort") state.sortBy = target.dataset.value;
      if (!silent) renderAll();
    }

    trigger.addEventListener("click", (e) => {
      e.stopPropagation();
      if (root.classList.contains("open")) close();
      else open();
    });

    trigger.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp" || e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        if (!root.classList.contains("open")) {
          open();
          return;
        }
        if (e.key === "ArrowDown") {
          focusedIdx = (focusedIdx + 1) % options.length;
          updateFocus();
        } else if (e.key === "ArrowUp") {
          focusedIdx = (focusedIdx - 1 + options.length) % options.length;
          updateFocus();
        } else {
          setValue(options[focusedIdx].dataset.value);
          close();
        }
      } else if (e.key === "Escape") {
        close();
      }
    });

    options.forEach((opt) => {
      opt.addEventListener("click", (e) => {
        e.stopPropagation();
        setValue(opt.dataset.value);
        close();
        trigger.focus();
      });
    });

    customSelects.push({ key, root, close, setValue });
  });

  document.addEventListener("click", () => closeAllSelects());

  // URL Input helpers
  function syncClearBtn() {
    els.clearUrlBtn.hidden = !els.urlInput.value.trim();
  }
  els.urlInput.addEventListener("input", syncClearBtn);
  els.clearUrlBtn.addEventListener("click", () => {
    els.urlInput.value = "";
    syncClearBtn();
    els.urlInput.focus();
  });
  els.pasteUrlBtn.addEventListener("click", async () => {
    try {
      const text = await navigator.clipboard.readText();
      if (text) {
        els.urlInput.value = text.trim();
        syncClearBtn();
      }
    } catch {
      showToast("Paste with Ctrl+V (clipboard access blocked)", "error");
    }
  });

  document.querySelectorAll(".sample-pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      els.urlInput.value = btn.dataset.url;
      syncClearBtn();
      startExtraction(btn.dataset.url);
    });
  });

  // Options Drawer
  els.optionsToggle.addEventListener("click", () => {
    const open = els.optionsPanel.classList.toggle("hidden") === false;
    els.optionsToggle.setAttribute("aria-expanded", String(open));
  });

  els.dismissErrorBtn.addEventListener("click", hideError);

  function collectOptions() {
    return {
      include_css: $("optCss").checked,
      include_inline_svg: $("optSvg").checked,
      include_data_uri: $("optDataUri").checked,
      include_linked_images: $("optLinks").checked,
      include_script_images: $("optScripts").checked,
      include_meta_icons: $("optMeta").checked,
      deduplicate: $("optDedupe").checked,
      max_images: Math.max(10, Math.min(600, parseInt($("optMaxImages").value || "250", 10) || 250)),
    };
  }

  function setRunningUI(running) {
    state.isRunning = running;
    els.extractBtn.disabled = running;
    els.cancelBtn.classList.toggle("hidden", !running);
    if (running) els.progressCard.classList.remove("hidden");
  }

  function stopStream() {
    if (state.eventSource) {
      state.eventSource.close();
      state.eventSource = null;
    }
    setRunningUI(false);
  }

  els.cancelBtn.addEventListener("click", () => {
    stopStream();
    els.progressCard.classList.add("hidden");
    showToast("Extraction canceled");
  });

  els.extractForm.addEventListener("submit", (e) => {
    e.preventDefault();
    startExtraction(els.urlInput.value.trim());
  });

  function startExtraction(rawUrl) {
    if (!rawUrl) {
      showError("Enter a website URL to extract images from.");
      els.urlInput.focus();
      return;
    }

    stopStream();
    hideError();

    state.jobId = null;
    state.sourceUrl = rawUrl;
    state.pageTitle = "";
    state.images = [];
    state.skipped = [];
    state.selectedIds.clear();
    state.filteredImages = [];
    state.activeFormat = "ALL";
    state.totalCandidates = 0;
    state.checkedCount = 0;

    els.galleryGrid.innerHTML = "";
    els.skippedBody.innerHTML = "";
    els.skippedDrawer.classList.add("hidden");
    els.emptyState.classList.add("hidden");
    els.resultsSection.classList.remove("hidden");
    els.floatingDock.classList.remove("hidden");
    els.mainContainer.classList.add("has-dock");
    els.heroSection.classList.add("compact");
    els.pageTitle.textContent = "Scanning...";
    els.sourceLink.textContent = rawUrl;
    els.sourceLink.href = rawUrl.startsWith("http") ? rawUrl : `https://${rawUrl}`;
    els.statVerified.textContent = "0";
    els.statSkipped.textContent = "0";
    els.statSize.textContent = "0 B";
    els.statTime.textContent = "…";
    els.progressFill.style.width = "4%";
    els.progressCounter.textContent = "0 / 0";
    els.progressMessage.textContent = "Connecting to website...";
    els.progressSub.textContent = "";
    updateDock();

    const params = new URLSearchParams({ url: rawUrl, ...collectOptions() });
    const es = new EventSource(`/api/extract-stream?${params.toString()}`);
    state.eventSource = es;
    setRunningUI(true);

    es.addEventListener("status", (evt) => {
      const data = JSON.parse(evt.data);
      els.progressMessage.textContent = data.message || "Working...";
    });

    es.addEventListener("meta", (evt) => {
      const data = JSON.parse(evt.data);
      state.jobId = data.job_id;
      state.sourceUrl = data.final_url || data.source_url;
      state.pageTitle = data.page_title || state.sourceUrl;
      state.totalCandidates = data.total_candidates || 0;

      els.pageTitle.textContent = state.pageTitle;
      els.sourceLink.textContent = state.sourceUrl;
      els.sourceLink.href = state.sourceUrl;
      els.progressCounter.textContent = `0 / ${state.totalCandidates}`;
      els.progressMessage.textContent =
        state.totalCandidates > 0
          ? `Checking ${state.totalCandidates} image candidates...`
          : "No image candidates found.";

      const notes = [];
      if (data.stylesheets_scanned > 0) {
        notes.push(`${data.stylesheets_scanned} stylesheet${data.stylesheets_scanned === 1 ? "" : "s"} scanned`);
      }
      if (data.truncated) {
        notes.push(`Capped at ${data.total_candidates} of ${data.total_found_raw}`);
      }
      els.progressSub.textContent = notes.join(" · ");
    });

    es.addEventListener("progress", (evt) => {
      const data = JSON.parse(evt.data);
      updateProgressUI(data.checked, data.total, data.verified, data.skipped);
    });

    es.addEventListener("image", (evt) => {
      const data = JSON.parse(evt.data);
      const item = data.item;
      state.images.push(item);
      state.selectedIds.add(item.id);
      updateProgressUI(data.checked, data.total, data.verified ?? state.images.length, data.skipped ?? 0);
      scheduleRender();
    });

    es.addEventListener("done", (evt) => {
      const data = JSON.parse(evt.data);
      stopStream();
      if (Array.isArray(data.images)) {
        const knownIds = new Set(state.images.map((i) => i.id));
        state.images = data.images;
        for (const img of data.images) {
          if (!knownIds.has(img.id)) state.selectedIds.add(img.id);
        }
      }
      state.skipped = data.skipped || [];
      els.progressCard.classList.add("hidden");
      els.statVerified.textContent = String(data.verified_count);
      els.statSkipped.textContent = String(data.skipped_count);
      els.statSize.textContent = formatBytes(data.total_bytes);
      els.statTime.textContent = data.duration_ms ? `${(data.duration_ms / 1000).toFixed(1)}s` : "—";
      renderSkippedDrawer(data.skipped_count, state.skipped);
      renderAll();

      if (data.verified_count === 0) {
        els.floatingDock.classList.add("hidden");
        els.mainContainer.classList.remove("has-dock");
        showToast("No downloadable images found", "error");
      } else {
        showToast(`Bundled ${data.verified_count} image${data.verified_count === 1 ? "" : "s"} · ${formatBytes(data.total_bytes)}`, "success");
      }
    });

    es.addEventListener("error", (evt) => {
      let msg = "Could not extract images from that link.";
      if (evt.data) {
        try {
          const parsed = JSON.parse(evt.data);
          if (parsed.message) msg = parsed.message;
        } catch {
          // ignore
        }
      }
      stopStream();
      els.progressCard.classList.add("hidden");
      showError(msg);
      if (state.images.length === 0) {
        els.floatingDock.classList.add("hidden");
        els.mainContainer.classList.remove("has-dock");
        els.emptyState.classList.remove("hidden");
        els.emptyStateText.textContent = "Extraction failed. Try another link or adjust options.";
      }
    });
  }

  function updateProgressUI(checked, total, verified, skipped) {
    state.checkedCount = checked;
    const pct = total > 0 ? Math.min(100, Math.round((checked / total) * 100)) : 0;
    els.progressFill.style.width = `${Math.max(4, pct)}%`;
    els.progressCounter.textContent = `${checked} / ${total}`;
    els.statVerified.textContent = String(verified);
    els.statSkipped.textContent = String(skipped);
    const totalBytes = state.images.reduce((sum, img) => sum + (img.size || 0), 0);
    els.statSize.textContent = formatBytes(totalBytes);
  }

  function scheduleRender() {
    if (state.renderScheduled) return;
    state.renderScheduled = true;
    requestAnimationFrame(() => {
      state.renderScheduled = false;
      renderAll();
    });
  }

  function renderFormatChips() {
    const counts = {};
    for (const img of state.images) {
      const f = img.format || "OTHER";
      counts[f] = (counts[f] || 0) + 1;
    }
    const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
    const frag = document.createDocumentFragment();

    const makeChip = (label, key, count) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `format-chip ripple-target${state.activeFormat === key ? " active" : ""}`;
      btn.textContent = `${label} ${count}`;
      btn.addEventListener("click", () => {
        state.activeFormat = key;
        renderAll();
      });
      return btn;
    };

    frag.appendChild(makeChip("All", "ALL", state.images.length));
    for (const [fmt, cnt] of entries) {
      frag.appendChild(makeChip(fmt, fmt, cnt));
    }
    els.formatChips.innerHTML = "";
    els.formatChips.appendChild(frag);
  }

  function computeFilteredImages() {
    const query = els.filterSearch.value.trim().toLowerCase();
    const minSize = parseInt(state.filterSize, 10) || 0;
    const sourceFilter = state.filterSource;
    const sortBy = state.sortBy;

    const list = state.images.filter((img) => {
      if (state.activeFormat !== "ALL" && img.format !== state.activeFormat) return false;
      if (sourceFilter !== "all" && img.source !== sourceFilter) return false;
      if (minSize > 0 && Math.max(img.width || 0, img.height || 0) < minSize) return false;
      if (query) {
        const hay = `${img.filename} ${img.alt || ""} ${img.url || ""} ${img.format}`.toLowerCase();
        if (!hay.includes(query)) return false;
      }
      return true;
    });

    list.sort((a, b) => {
      if (sortBy === "size-desc") return (b.size || 0) - (a.size || 0);
      if (sortBy === "res-desc") return ((b.width || 0) * (b.height || 0)) - ((a.width || 0) * (a.height || 0));
      if (sortBy === "name-asc") return a.filename.localeCompare(b.filename);
      if (sortBy === "format") return a.format.localeCompare(b.format) || a.filename.localeCompare(b.filename);
      return (a.order || 0) - (b.order || 0);
    });

    state.filteredImages = list;
  }

  function renderGallery() {
    const list = state.filteredImages;
    const frag = document.createDocumentFragment();

    for (let idx = 0; idx < list.length; idx++) {
      const img = list[idx];
      const isSelected = state.selectedIds.has(img.id);
      const mayHaveAlpha = img.format === "PNG" || img.format === "SVG" || img.format === "WEBP" || img.format === "ICO" || img.format === "GIF";
      const isSmall = Math.max(img.width || 0, img.height || 0) > 0 && Math.max(img.width || 0, img.height || 0) <= 100;

      const card = document.createElement("article");
      card.className = `img-card ${isSelected ? "selected" : "unselected"}`;
      card.dataset.id = img.id;

      const frame = document.createElement("div");
      frame.className = `img-frame${mayHaveAlpha ? " has-alpha" : ""}${isSmall ? " is-small" : ""}`;
      frame.addEventListener("click", (e) => {
        if (e.target.closest(".card-check") || e.target.closest(".card-actions")) return;
        openLightbox(idx);
      });

      const checkBtn = document.createElement("button");
      checkBtn.type = "button";
      checkBtn.className = "card-check";
      checkBtn.title = isSelected ? "Deselect" : "Select";
      checkBtn.setAttribute("aria-label", `Toggle ${img.filename}`);
      checkBtn.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>`;
      checkBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        toggleSelect(img.id, card);
      });

      const actions = document.createElement("div");
      actions.className = "card-actions";

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "mini-action";
      copyBtn.title = "Copy source URL";
      copyBtn.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><rect x="9" y="9" width="13" height="13" rx="2.5"/><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1"/></svg>`;
      copyBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        copyText(img.url);
      });

      const dlBtn = document.createElement("a");
      dlBtn.className = "mini-action";
      dlBtn.href = `${img.preview_url}?download=1`;
      dlBtn.download = img.filename;
      dlBtn.title = "Download image";
      dlBtn.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>`;
      dlBtn.addEventListener("click", (e) => e.stopPropagation());

      actions.append(copyBtn, dlBtn);

      const preview = document.createElement("img");
      preview.src = img.preview_url;
      preview.alt = img.alt || img.filename;
      preview.loading = "lazy";

      frame.append(checkBtn, actions, preview);

      const meta = document.createElement("div");
      meta.className = "img-meta";

      const nameEl = document.createElement("div");
      nameEl.className = "img-name";
      nameEl.textContent = img.filename;
      nameEl.title = img.alt ? `${img.filename} — ${img.alt}` : img.filename;

      const subEl = document.createElement("div");
      subEl.className = "img-sub";
      const dim = img.width > 0 && img.height > 0 ? `${img.width}×${img.height}` : "—";
      const left = document.createElement("span");
      left.textContent = `${dim} · ${formatBytes(img.size)}`;
      const fmt = document.createElement("span");
      fmt.className = "fmt-label";
      fmt.textContent = img.format;
      subEl.append(left, fmt);

      meta.append(nameEl, subEl);
      card.append(frame, meta);
      frag.appendChild(card);
    }

    els.galleryGrid.innerHTML = "";
    els.galleryGrid.appendChild(frag);

    const noMatches = list.length === 0 && !state.isRunning;
    els.emptyState.classList.toggle("hidden", !noMatches);
    if (noMatches) {
      els.emptyStateText.textContent =
        state.images.length === 0
          ? "No downloadable images were found on this page."
          : "No images match your filters.";
    }
  }

  function renderAll() {
    renderFormatChips();
    computeFilteredImages();
    renderGallery();
    updateDock();
  }

  function toggleSelect(id, cardEl = null) {
    const nowSelected = !state.selectedIds.has(id);
    if (nowSelected) state.selectedIds.add(id);
    else state.selectedIds.delete(id);
    if (cardEl) {
      cardEl.classList.toggle("selected", nowSelected);
      cardEl.classList.toggle("unselected", !nowSelected);
    }
    updateDock();
  }

  function updateDock() {
    let selectedBytes = 0;
    for (const img of state.images) {
      if (state.selectedIds.has(img.id)) selectedBytes += img.size || 0;
    }
    const count = state.selectedIds.size;
    els.selectedCountLabel.textContent = `${count} selected`;
    els.selectedSizeLabel.textContent = formatBytes(selectedBytes);
    els.shownCountHint.textContent =
      state.filteredImages.length !== state.images.length
        ? `${state.filteredImages.length} of ${state.images.length} shown`
        : "";
    els.downloadZipBtn.disabled = count === 0 || !state.jobId;
    els.downloadZipLabel.textContent = count > 0 ? `Download ZIP` : "Download ZIP";
  }

  function renderSkippedDrawer(totalSkipped, items) {
    if (!totalSkipped || !items || items.length === 0) {
      els.skippedDrawer.classList.add("hidden");
      return;
    }
    els.skippedDrawer.classList.remove("hidden");
    els.skippedBadge.textContent = String(totalSkipped);
    const frag = document.createDocumentFragment();
    for (const s of items) {
      const tr = document.createElement("tr");
      const tdSrc = document.createElement("td");
      tdSrc.textContent = s.source;
      const tdUrl = document.createElement("td");
      tdUrl.className = "skipped-url";
      tdUrl.textContent = s.url;
      const tdReason = document.createElement("td");
      tdReason.textContent = s.reason;
      tr.append(tdSrc, tdUrl, tdReason);
      frag.appendChild(tr);
    }
    els.skippedBody.innerHTML = "";
    els.skippedBody.appendChild(frag);
  }

  // Filters & Selection
  els.filterSearch.addEventListener("input", renderAll);

  els.resetFiltersBtn.addEventListener("click", () => {
    els.filterSearch.value = "";
    state.activeFormat = "ALL";
    for (const s of customSelects) {
      if (s.key === "size") s.setValue("0", true);
      else if (s.key === "source") s.setValue("all", true);
    }
    renderAll();
  });

  els.selectVisibleBtn.addEventListener("click", () => {
    for (const img of state.filteredImages) state.selectedIds.add(img.id);
    renderGallery();
    updateDock();
  });

  els.deselectAllBtn.addEventListener("click", () => {
    state.selectedIds.clear();
    renderGallery();
    updateDock();
  });

  els.invertSelectionBtn.addEventListener("click", () => {
    for (const img of state.filteredImages) {
      if (state.selectedIds.has(img.id)) state.selectedIds.delete(img.id);
      else state.selectedIds.add(img.id);
    }
    renderGallery();
    updateDock();
  });

  // Download ZIP
  els.downloadZipBtn.addEventListener("click", async () => {
    if (!state.jobId || state.selectedIds.size === 0) return;
    els.downloadZipBtn.disabled = true;
    els.downloadZipLabel.textContent = "Packing...";

    try {
      const resp = await fetch("/api/download-zip", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: state.jobId,
          selected_ids: Array.from(state.selectedIds),
          organize_folders: els.zipFolders.checked,
          include_manifest: els.zipManifest.checked,
        }),
      });

      if (!resp.ok) {
        let errMsg = "Failed to generate ZIP.";
        try {
          const data = await resp.json();
          if (data.error) errMsg = data.error;
        } catch {
          // ignore
        }
        throw new Error(errMsg);
      }

      const blob = await resp.blob();
      const cd = resp.headers.get("Content-Disposition") || "";
      const match = cd.match(/filename="([^"]+)"/i);
      const filename = match ? match[1] : resp.headers.get("X-Zip-Filename") || "imgbundle.zip";

      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 4000);

      showToast(`Downloaded ${filename}`, "success");
    } catch (err) {
      showError(err.message || "Could not download ZIP.");
    } finally {
      updateDock();
    }
  });

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      showToast("URL copied", "success");
    } catch {
      showToast("Could not copy URL", "error");
    }
  }

  // Lightbox
  function openLightbox(idx) {
    if (idx < 0 || idx >= state.filteredImages.length) return;
    state.lightboxIndex = idx;
    updateLightbox();
    els.lightbox.classList.remove("hidden");
  }

  function closeLightbox() {
    els.lightbox.classList.add("hidden");
    state.lightboxIndex = -1;
  }

  function updateLightbox() {
    const img = state.filteredImages[state.lightboxIndex];
    if (!img) return;
    els.lbFilename.textContent = img.filename;
    els.lbImg.src = img.preview_url;
    els.lbImg.alt = img.alt || img.filename;
    els.lbDownload.href = `${img.preview_url}?download=1`;
    els.lbDownload.download = img.filename;
    els.lbOpenOrig.href = img.is_inline ? img.preview_url : img.url;
    els.lbSelectLabel.textContent = state.selectedIds.has(img.id) ? "Selected" : "Select";

    const dim = img.width > 0 && img.height > 0 ? `${img.width} × ${img.height} px` : "Unknown dimensions";
    els.lbMeta.textContent = `${dim}  ·  ${img.format}  ·  ${formatBytes(img.size)}  ·  ${img.source}  ·  ${state.lightboxIndex + 1} / ${state.filteredImages.length}`;
  }

  function stepLightbox(delta) {
    if (state.filteredImages.length === 0) return;
    const len = state.filteredImages.length;
    state.lightboxIndex = (state.lightboxIndex + delta + len) % len;
    updateLightbox();
  }

  els.lbClose.addEventListener("click", closeLightbox);
  els.lightboxBackdrop.addEventListener("click", closeLightbox);
  els.lbPrev.addEventListener("click", () => stepLightbox(-1));
  els.lbNext.addEventListener("click", () => stepLightbox(1));
  els.lbCopyUrl.addEventListener("click", () => {
    const img = state.filteredImages[state.lightboxIndex];
    if (img) copyText(img.url);
  });
  els.lbCheckerToggle.addEventListener("click", () => {
    els.lbStage.classList.toggle("plain-bg");
  });
  els.lbToggleSelect.addEventListener("click", () => {
    const img = state.filteredImages[state.lightboxIndex];
    if (!img) return;
    const card = els.galleryGrid.querySelector(`[data-id="${img.id}"]`);
    toggleSelect(img.id, card);
    updateLightbox();
  });

  document.addEventListener("keydown", (e) => {
    if (els.lightbox.classList.contains("hidden")) return;
    if (e.key === "Escape") closeLightbox();
    else if (e.key === "ArrowLeft") stepLightbox(-1);
    else if (e.key === "ArrowRight") stepLightbox(1);
    else if (e.key === " ") {
      e.preventDefault();
      els.lbToggleSelect.click();
    }
  });
})();
