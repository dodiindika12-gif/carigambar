/* Client-side controller for Beauty Catalog HD Cover Updater */

const state = {
  sources: [],
  catalogQueue: [],
  workbookMeta: {
    sheet_name: "Informasi Penjualan",
    extra_sheets: [],
  },
  jobItems: [],
  activeJobId: null,
  status: "idle",
  eventSource: null,
  pollTimer: null,
  logs: [],
  cardSourceFilters: {},
  lastFocusBeforeModal: null,
  capabilities: {
    serverless_mode: false,
    playwright_available: true,
    rembg_available: false,
    drive_status: { configured: false, has_parent_folder: false },
    auth_required: false,
  },
  serverlessRunToken: 0,
  serverlessPaused: false,
  serverlessCancelled: false,
};

const els = {
  globalStatusPill: document.getElementById("global-status-pill"),
  globalStatusText: document.getElementById("global-status-text"),
  loadSampleBtn: document.getElementById("load-sample-btn"),
  uploadDropzone: document.getElementById("upload-dropzone"),
  catalogFileInput: document.getElementById("catalog-file-input"),
  uploadStatusText: document.getElementById("upload-status-text"),
  uploadError: document.getElementById("upload-error"),
  catalogRunForm: document.getElementById("catalog-run-form"),
  searchModeSelect: document.getElementById("search-mode-select"),
  activeSourcesChecklist: document.getElementById("active-sources-checklist"),
  delaySeconds: document.getElementById("delay-seconds"),
  concurrencyInput: document.getElementById("concurrency-input"),
  minHdPx: document.getElementById("min-hd-px"),
  headlessToggle: document.getElementById("headless-toggle"),
  matchVariantsToggle: document.getElementById("match-variants-toggle"),
  startJobBtn: document.getElementById("start-job-btn"),
  engineModeSelect: document.getElementById("engine-mode-select"),
  shopifyDomainInput: document.getElementById("shopify-domain-input"),
  pauseResumeBtn: document.getElementById("pause-resume-btn"),
  cancelJobBtn: document.getElementById("cancel-job-btn"),
  recleanQueriesBtn: document.getElementById("reclean-queries-btn"),
  queueSummaryText: document.getElementById("queue-summary-text"),
  queueEmptyState: document.getElementById("queue-empty-state"),
  queueTableWrap: document.getElementById("queue-table-wrap"),
  queueTbody: document.getElementById("queue-tbody"),
  metricTotalCatalog: document.getElementById("metric-total-catalog"),
  metricProcessed: document.getElementById("metric-processed"),
  metricCovered: document.getElementById("metric-covered"),
  metricCandidates: document.getElementById("metric-candidates"),
  stageLabel: document.getElementById("stage-label"),
  progressRatio: document.getElementById("progress-ratio"),
  progressBar: document.getElementById("progress-bar"),
  progressFill: document.getElementById("progress-fill"),
  errorBanner: document.getElementById("error-banner"),
  errorBannerText: document.getElementById("error-banner-text"),
  logConsole: document.getElementById("log-console"),
  clearLogsBtn: document.getElementById("clear-logs-btn"),
  driveFolderInput: document.getElementById("drive-folder-input"),
  processDriveExcelBtn: document.getElementById("process-drive-excel-btn"),
  driveStatusNote: document.getElementById("drive-status-note"),
  driveResultBanner: document.getElementById("drive-result-banner"),
  driveResultText: document.getElementById("drive-result-text"),
  driveResultLink: document.getElementById("drive-result-link"),
  downloadExcelBtn: document.getElementById("download-excel-btn"),
  zipSquareToggle: document.getElementById("zip-square-toggle"),
  zipRemoveBgToggle: document.getElementById("zip-remove-bg-toggle"),
  zipFormatSelect: document.getElementById("zip-format-select"),
  downloadZipBtn: document.getElementById("download-zip-btn"),
  authGateModal: document.getElementById("auth-gate-modal"),
  authLoginForm: document.getElementById("auth-login-form"),
  authPasswordInput: document.getElementById("auth-password-input"),
  authErrorMsg: document.getElementById("auth-error-msg"),
  authLogoutBtn: document.getElementById("auth-logout-btn"),
  reviewSummaryText: document.getElementById("review-summary-text"),
  reviewSearchInput: document.getElementById("review-search-input"),
  reviewStatusFilter: document.getElementById("review-status-filter"),
  reviewEmptyState: document.getElementById("review-empty-state"),
  reviewLoadingState: document.getElementById("review-loading-state"),
  reviewLoadingDetail: document.getElementById("review-loading-detail"),
  reviewCardsList: document.getElementById("review-cards-list"),
  sourcesList: document.getElementById("sources-list"),
  addSourceBtn: document.getElementById("add-source-btn"),
  resetSourcesBtn: document.getElementById("reset-sources-btn"),
  imageModal: document.getElementById("image-modal"),
  modalSubtitle: document.getElementById("modal-subtitle"),
  modalImg: document.getElementById("modal-img"),
  modalUrlInput: document.getElementById("modal-url-input"),
  modalCopyBtn: document.getElementById("modal-copy-btn"),
  modalOpenLink: document.getElementById("modal-open-link"),
  modalCopyFeedback: document.getElementById("modal-copy-feedback"),
  modalCloseBtn: document.getElementById("modal-close-btn"),
  sourceModal: document.getElementById("source-modal"),
  sourceModalCloseBtn: document.getElementById("source-modal-close-btn"),
  sourceModalCancelBtn: document.getElementById("source-modal-cancel-btn"),
  sourceEditorForm: document.getElementById("source-editor-form"),
  srcEditMode: document.getElementById("src-edit-mode"),
  srcId: document.getElementById("src-id"),
  srcName: document.getElementById("src-name"),
  srcBaseUrl: document.getElementById("src-base-url"),
  srcBadgeColor: document.getElementById("src-badge-color"),
  srcSearchTemplate: document.getElementById("src-search-template"),
  srcSelLinks: document.getElementById("src-sel-links"),
  srcSelName: document.getElementById("src-sel-name"),
  srcSelVariants: document.getElementById("src-sel-variants"),
  srcSelImages: document.getElementById("src-sel-images"),
};

async function initApp() {
  bindEvents();
  const today = new Date().toISOString().slice(0, 10);
  if (els.driveFolderInput && !els.driveFolderInput.value) {
    els.driveFolderInput.value = `BeautyKendari_1x1_${today}`;
  }
  const unlocked = await checkCapabilitiesAndAuth();
  if (unlocked) {
    await loadSources();
  }
  renderQueue();
  renderMetrics();
  renderReviewDashboard();
}

async function checkCapabilitiesAndAuth() {
  try {
    const [healthRes, authRes] = await Promise.all([
      fetch("/api/health"),
      fetch("/api/auth/status"),
    ]);
    if (healthRes.ok) {
      state.capabilities = await healthRes.json();
    }
    const authData = authRes.ok ? await authRes.json() : { auth_required: false, authenticated: true };
    applyCapabilitiesUI();

    if (authData.auth_required && !authData.authenticated) {
      els.authGateModal.showModal();
      return false;
    }
    if (authData.auth_required && authData.authenticated) {
      els.authLogoutBtn.hidden = false;
    }
    return true;
  } catch (_) {
    return true;
  }
}

function applyCapabilitiesUI() {
  const cap = state.capabilities || {};
  const pwOption = els.engineModeSelect?.querySelector("option[value='playwright']");
  if (pwOption) {
    pwOption.disabled = !cap.playwright_available;
    if (!cap.playwright_available) {
      pwOption.textContent = "Browser Playwright Lokal (Tidak tersedia di Vercel)";
    }
  }
  if (els.driveStatusNote) {
    const driveOk = Boolean(cap.drive_status?.configured);
    const searchExtras = [];
    if (cap.serper_configured || cap.google_cse_configured) searchExtras.push("Google Images API aktif");
    const extraTxt = searchExtras.length ? ` | ${searchExtras.join(", ")}` : "";
    els.driveStatusNote.textContent = driveOk
      ? `Google Drive auto-upload aktif. Hapus BG berjalan otomatis di browser (WASM) + resize 1:1 1080×1080 putih.${extraTxt}`
      : `Mode Ekspor Drive menunggu Env Var Google Drive di Vercel (saat ini Unduh Excel & ZIP tetap aktif).${extraTxt}`;
  }
}

async function handleTeamLogin(e) {
  e.preventDefault();
  els.authErrorMsg.hidden = true;
  try {
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: els.authPasswordInput.value }),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || "Password salah.");
    }
    els.authGateModal.close();
    els.authLogoutBtn.hidden = false;
    await checkCapabilitiesAndAuth();
    await loadSources();
  } catch (err) {
    els.authErrorMsg.textContent = err.message;
    els.authErrorMsg.hidden = false;
  }
}

async function handleTeamLogout() {
  await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
  els.authLogoutBtn.hidden = true;
  els.authPasswordInput.value = "";
  els.authGateModal.showModal();
}

function bindEvents() {
  els.loadSampleBtn.addEventListener("click", loadSampleCatalog);
  els.catalogFileInput.addEventListener("change", handleFileSelect);
  els.uploadDropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    els.uploadDropzone.classList.add("drag-over");
  });
  els.uploadDropzone.addEventListener("dragleave", () => {
    els.uploadDropzone.classList.remove("drag-over");
  });
  els.uploadDropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    els.uploadDropzone.classList.remove("drag-over");
    if (e.dataTransfer?.files?.length) {
      uploadCatalogFile(e.dataTransfer.files[0]);
    }
  });

  els.recleanQueriesBtn.addEventListener("click", resetQueriesToAuto);
  els.catalogRunForm.addEventListener("submit", handleStartCatalogJob);
  els.pauseResumeBtn.addEventListener("click", handlePauseResume);
  els.cancelJobBtn.addEventListener("click", handleCancelJob);
  els.clearLogsBtn.addEventListener("click", () => {
    state.logs = [];
    renderLogs();
  });

  els.reviewSearchInput.addEventListener("input", renderReviewDashboard);
  els.reviewStatusFilter.addEventListener("change", renderReviewDashboard);
  els.processDriveExcelBtn.addEventListener("click", handleProcessDriveAndExportExcel);
  els.downloadExcelBtn.addEventListener("click", handleDownloadExcel);
  els.downloadZipBtn.addEventListener("click", handleDownloadZip);
  els.authLoginForm.addEventListener("submit", handleTeamLogin);
  els.authLogoutBtn.addEventListener("click", handleTeamLogout);

  els.addSourceBtn.addEventListener("click", () => openSourceModal(null));
  els.resetSourcesBtn.addEventListener("click", handleResetSources);
  els.sourceEditorForm.addEventListener("submit", handleSaveSourceForm);
  els.sourceModalCloseBtn.addEventListener("click", () => els.sourceModal.close());
  els.sourceModalCancelBtn.addEventListener("click", () => els.sourceModal.close());

  els.modalCloseBtn.addEventListener("click", () => els.imageModal.close());
  els.imageModal.addEventListener("close", restoreModalFocus);
  els.modalCopyBtn.addEventListener("click", copyModalUrl);
}

async function loadSources() {
  try {
    const res = await fetch("/api/sources");
    if (!res.ok) throw new Error("Gagal memuat pengaturan sumber.");
    const data = await res.json();
    state.sources = data.sources || [];
    renderActiveSourcesChecklist();
    renderSourcesSettings();
  } catch (err) {
    showErrorBanner(err.message);
  }
}

function renderActiveSourcesChecklist() {
  els.activeSourcesChecklist.innerHTML = "";
  for (const src of state.sources) {
    const label = document.createElement("label");
    label.className = "source-check-pill";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.value = src.id;
    cb.checked = !!src.enabled;
    cb.addEventListener("change", () => {
      src.enabled = cb.checked;
    });
    const text = document.createElement("span");
    text.textContent = `${src.priority}. ${src.name}`;
    label.append(cb, text);
    els.activeSourcesChecklist.appendChild(label);
  }
}

function renderSourcesSettings() {
  els.sourcesList.innerHTML = "";
  for (let i = 0; i < state.sources.length; i++) {
    const src = state.sources[i];
    const card = document.createElement("div");
    card.className = "source-config-card";

    const head = document.createElement("div");
    head.className = "source-card-head";

    const titleWrap = document.createElement("div");
    const badge = document.createElement("span");
    badge.className = "src-badge";
    badge.style.backgroundColor = src.badge_color || "#9D2B48";
    badge.textContent = `#${src.priority} ${src.name}`;
    titleWrap.appendChild(badge);

    const toggleLabel = document.createElement("label");
    toggleLabel.className = "checkbox-inline";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = !!src.enabled;
    cb.addEventListener("change", async () => {
      src.enabled = cb.checked;
      await persistSources();
    });
    const toggleTxt = document.createElement("span");
    toggleTxt.textContent = "Aktif";
    toggleLabel.append(cb, toggleTxt);

    head.append(titleWrap, toggleLabel);

    const urlMeta = document.createElement("p");
    urlMeta.className = "field-hint mono-input";
    urlMeta.textContent = src.search_url_template;

    const actions = document.createElement("div");
    actions.className = "source-card-actions";

    const upBtn = document.createElement("button");
    upBtn.type = "button";
    upBtn.className = "btn-ghost-sm";
    upBtn.textContent = "Naik";
    upBtn.disabled = i === 0;
    upBtn.addEventListener("click", () => moveSource(i, -1));

    const downBtn = document.createElement("button");
    downBtn.type = "button";
    downBtn.className = "btn-ghost-sm";
    downBtn.textContent = "Turun";
    downBtn.disabled = i === state.sources.length - 1;
    downBtn.addEventListener("click", () => moveSource(i, 1));

    const editBtn = document.createElement("button");
    editBtn.type = "button";
    editBtn.className = "btn-secondary-sm";
    editBtn.textContent = "Edit Selector";
    editBtn.addEventListener("click", () => openSourceModal(src));

    actions.append(upBtn, downBtn, editBtn);

    if (state.sources.length > 1) {
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn-ghost-sm";
      delBtn.textContent = "Hapus";
      delBtn.addEventListener("click", async () => {
        state.sources.splice(i, 1);
        await persistSources();
      });
      actions.appendChild(delBtn);
    }

    card.append(head, urlMeta, actions);
    els.sourcesList.appendChild(card);
  }
}

async function moveSource(index, delta) {
  const target = index + delta;
  if (target < 0 || target >= state.sources.length) return;
  const copy = [...state.sources];
  const [moved] = copy.splice(index, 1);
  copy.splice(target, 0, moved);
  copy.forEach((s, idx) => {
    s.priority = idx + 1;
  });
  state.sources = copy;
  await persistSources();
}

async function persistSources() {
  try {
    const res = await fetch("/api/sources", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sources: state.sources }),
    });
    if (!res.ok) throw new Error("Gagal menyimpan pengaturan sumber.");
    const data = await res.json();
    state.sources = data.sources || [];
    renderActiveSourcesChecklist();
    renderSourcesSettings();
  } catch (err) {
    showErrorBanner(err.message);
  }
}

async function handleResetSources() {
  try {
    const res = await fetch("/api/sources/reset", { method: "POST" });
    if (!res.ok) throw new Error("Gagal mereset sumber default.");
    const data = await res.json();
    state.sources = data.sources || [];
    renderActiveSourcesChecklist();
    renderSourcesSettings();
  } catch (err) {
    showErrorBanner(err.message);
  }
}

function openSourceModal(source) {
  if (source) {
    els.srcEditMode.value = "edit";
    els.srcId.value = source.id;
    els.srcId.readOnly = true;
    els.srcName.value = source.name;
    els.srcBaseUrl.value = source.base_url;
    els.srcBadgeColor.value = source.badge_color || "#475569";
    els.srcSearchTemplate.value = source.search_url_template;
    const sel = source.selectors || {};
    els.srcSelLinks.value = sel.product_links || "";
    els.srcSelName.value = sel.product_name || "";
    els.srcSelVariants.value = sel.variant_options || "";
    els.srcSelImages.value = sel.image_elements || "";
  } else {
    els.srcEditMode.value = "add";
    els.srcId.value = "";
    els.srcId.readOnly = false;
    els.srcName.value = "";
    els.srcBaseUrl.value = "";
    els.srcBadgeColor.value = "#475569";
    els.srcSearchTemplate.value = "";
    els.srcSelLinks.value = "a.product-card-link, .product-card a[href], a[href*='/product']";
    els.srcSelName.value = "h1.product-title, h1.product-name, h1";
    els.srcSelVariants.value = ".variant-item, [class*='swatch'] button, select option";
    els.srcSelImages.value = ".product-gallery img, [class*='gallery'] img, main img";
  }
  els.sourceModal.showModal();
}

async function handleSaveSourceForm(e) {
  e.preventDefault();
  const idVal = els.srcId.value.trim().toLowerCase().replace(/[^a-z0-9_-]/g, "_");
  if (!idVal) return;

  const existingIdx = state.sources.findIndex((s) => s.id === idVal);
  const existing = existingIdx >= 0 ? state.sources[existingIdx] : null;
  const payload = {
    id: idVal,
    name: els.srcName.value.trim() || idVal,
    base_url: els.srcBaseUrl.value.trim(),
    search_url_template: els.srcSearchTemplate.value.trim(),
    enabled: existing ? existing.enabled : true,
    priority: existing ? existing.priority : state.sources.length + 1,
    badge_color: els.srcBadgeColor.value.trim() || "#475569",
    notes: existing ? existing.notes : "Sumber kustom pengguna",
    selectors: {
      product_links: els.srcSelLinks.value.trim(),
      product_name: els.srcSelName.value.trim(),
      variant_container: existing?.selectors?.variant_container || ".variant-list, [class*='variant']",
      variant_options: els.srcSelVariants.value.trim(),
      image_elements: els.srcSelImages.value.trim(),
      next_page: existing?.selectors?.next_page || "a[rel='next']",
    },
  };

  if (existingIdx >= 0) {
    state.sources[existingIdx] = payload;
  } else {
    state.sources.push(payload);
  }
  await persistSources();
  els.sourceModal.close();
}

async function loadSampleCatalog() {
  clearUploadError();
  hideErrorBanner();
  try {
    const res = await fetch("/api/catalog/sample");
    if (!res.ok) throw new Error("Gagal memuat contoh katalog.");
    const data = await res.json();
    state.catalogQueue = data.items || [];
    state.workbookMeta = {
      sheet_name: data.sheet_name || "Informasi Penjualan",
      extra_sheets: data.extra_sheets || [],
    };
    els.uploadStatusText.textContent = `Dimuat: ${data.filename} (${state.catalogQueue.length} produk contoh)`;
    renderQueue();
    renderMetrics();
  } catch (err) {
    showUploadError(err.message);
  }
}

function handleFileSelect(e) {
  const file = e.target.files?.[0];
  if (file) uploadCatalogFile(file);
}

async function uploadCatalogFile(file) {
  clearUploadError();
  hideErrorBanner();
  const fd = new FormData();
  fd.append("file", file);
  try {
    const res = await fetch("/api/catalog/upload", { method: "POST", body: fd });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || "Gagal membaca file katalog.");
    }
    const data = await res.json();
    state.catalogQueue = data.items || [];
    state.workbookMeta = {
      sheet_name: data.sheet_name || "Informasi Penjualan",
      extra_sheets: data.extra_sheets || [],
    };
    els.uploadStatusText.textContent = `Berhasil unggah: ${data.filename} (${state.catalogQueue.length} produk)`;
    renderQueue();
    renderMetrics();
  } catch (err) {
    showUploadError(err.message);
  }
}

function showUploadError(msg) {
  els.uploadError.textContent = msg;
  els.uploadError.hidden = false;
}

function clearUploadError() {
  els.uploadError.hidden = true;
  els.uploadError.textContent = "";
}

function resetQueriesToAuto() {
  for (const item of state.catalogQueue) {
    if (item.auto_query) {
      item.search_query = item.auto_query;
    }
  }
  renderQueue();
}

function renderQueue() {
  const count = state.catalogQueue.length;
  els.queueSummaryText.textContent = `${count} produk siap dicari. Query dapat diedit manual sebelum atau sesudah scraping.`;
  els.recleanQueriesBtn.disabled = count === 0;

  if (count === 0) {
    els.queueEmptyState.hidden = false;
    els.queueTableWrap.hidden = true;
    return;
  }

  els.queueEmptyState.hidden = true;
  els.queueTableWrap.hidden = false;

  const frag = document.createDocumentFragment();
  for (const item of state.catalogQueue) {
    const tr = document.createElement("tr");

    const tdSku = document.createElement("td");
    tdSku.className = "queue-sku";
    tdSku.textContent = item.sku || "-";

    const tdName = document.createElement("td");
    const nameDiv = document.createElement("div");
    nameDiv.className = "queue-raw-name";
    nameDiv.textContent = item.product_name || "";
    const varSpan = document.createElement("span");
    varSpan.className = "queue-variant-pill";
    varSpan.textContent = `${item.brand || "-"} | ${item.variant || "Default"}`;
    tdName.append(nameDiv, varSpan);

    const tdQuery = document.createElement("td");
    const qInput = document.createElement("input");
    qInput.type = "text";
    qInput.className = "inline-query-input";
    qInput.value = item.search_query || "";
    qInput.setAttribute("aria-label", `Query pencarian untuk ${item.sku}`);
    qInput.addEventListener("input", () => {
      item.search_query = qInput.value;
    });
    tdQuery.appendChild(qInput);

    const tdOld = document.createElement("td");
    if (item.old_image_url) {
      const img = document.createElement("img");
      img.className = "queue-old-thumb";
      img.src = item.old_image_url;
      img.alt = `Foto lama ${item.sku}`;
      img.width = 44;
      img.height = 44;
      img.referrerPolicy = "no-referrer";
      img.addEventListener("error", () => {
        img.replaceWith(document.createTextNode("URL Lama"));
      });
      tdOld.appendChild(img);
    } else {
      tdOld.textContent = "-";
    }

    tr.append(tdSku, tdName, tdQuery, tdOld);
    frag.appendChild(tr);
  }
  els.queueTbody.innerHTML = "";
  els.queueTbody.appendChild(frag);
}

async function handleStartCatalogJob(e) {
  e.preventDefault();
  clearUploadError();
  hideErrorBanner();

  if (state.catalogQueue.length === 0) {
    showUploadError("Unggah file katalog atau muat contoh katalog terlebih dahulu.");
    return;
  }

  const checkedSources = Array.from(
    els.activeSourcesChecklist.querySelectorAll("input[type='checkbox']:checked")
  ).map((cb) => cb.value);

  if (checkedSources.length === 0) {
    showErrorBanner("Aktifkan minimal 1 sumber website sebelum memulai pencarian.");
    return;
  }

  const payload = {
    items: state.catalogQueue.map((item) => ({
      item_id: item.item_id,
      id: item.id || "",
      sku: item.sku,
      brand: item.brand,
      raw_brand: item.raw_brand ?? item.brand ?? "",
      product_name: item.product_name,
      product_status: item.product_status || "",
      kategori: item.kategori || "",
      deskripsi: item.deskripsi || "",
      kandungan: item.kandungan || "",
      cara_pakai: item.cara_pakai || "",
      variant: item.variant,
      old_image_url: item.old_image_url || "",
      existing_photos: item.existing_photos || [],
      search_query: item.search_query,
    })),
    sheet_name: state.workbookMeta.sheet_name || "Informasi Penjualan",
    extra_sheets: state.workbookMeta.extra_sheets || [],
    search_mode: els.searchModeSelect.value,
    source_ids: checkedSources,
    delay_seconds: Number(els.delaySeconds.value) || 0,
    concurrency: Number(els.concurrencyInput.value) || 1,
    min_hd_px: Number(els.minHdPx.value) || 500,
    headless: els.headlessToggle.checked,
    scrape_variants: els.matchVariantsToggle.checked,
  };

  closeEventStream();
  state.activeJobId = null;
  state.jobItems = [];
  state.logs = [];
  state.serverlessPaused = false;
  state.serverlessCancelled = false;
  if (els.driveResultBanner) els.driveResultBanner.hidden = true;
  state.status = "running";
  renderMetrics();
  renderLogs();
  renderReviewDashboard();
  setRunButtons("running");
  setGlobalStatus("running", "Sedang mencari foto HD...");

  const engineChoice = els.engineModeSelect ? els.engineModeSelect.value : "auto";
  const useFastHttp =
    engineChoice === "fast_http" ||
    (engineChoice === "auto" && (state.capabilities.serverless_mode || !state.capabilities.playwright_available));

  if (useFastHttp) {
    await runFastHttpBatch(payload);
    return;
  }

  try {
    const res = await fetch("/api/catalog-jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || "Gagal memulai job scraping.");
    }
    const job = await res.json();
    state.activeJobId = job.job_id;
    subscribeToCatalogJob(job.job_id);
  } catch (err) {
    state.status = "failed";
    setRunButtons("failed");
    setGlobalStatus("failed", "Gagal memulai job");
    showErrorBanner(err.message);
    renderReviewDashboard();
  }
}

function appendClientLog(level, message) {
  const now = new Date();
  const ts = now.toTimeString().slice(0, 8);
  state.logs.push({ timestamp: ts, level, message });
  renderLogs();
}

async function waitWhileServerlessPaused(runToken) {
  while (state.serverlessPaused && !state.serverlessCancelled && state.serverlessRunToken === runToken) {
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
}

async function runFastHttpBatch(payload) {
  const runToken = ++state.serverlessRunToken;
  const total = payload.items.length;
  const concurrency = Math.min(Math.max(Number(payload.concurrency) || 2, 1), 4);
  const minHdPx = Number(payload.min_hd_px) || 500;
  const shopifyDomain = (els.shopifyDomainInput?.value || "").trim();

  updateProgressUI(0, total, "Memulai pencarian API cepat multi-sumber...");
  appendClientLog("INFO", `Mode Cloud API Cepat dimulai untuk ${total} produk (concurrency=${concurrency}).`);

  let nextIdx = 0;
  let completed = 0;

  async function worker() {
    while (state.serverlessRunToken === runToken && !state.serverlessCancelled) {
      await waitWhileServerlessPaused(runToken);
      if (state.serverlessCancelled || state.serverlessRunToken !== runToken) break;

      const idx = nextIdx++;
      if (idx >= total) break;
      const rawItem = payload.items[idx];
      updateProgressUI(completed, total, `Mencari [${idx + 1}/${total}] ${rawItem.sku} | ${rawItem.search_query}`);

      try {
        const res = await fetch("/api/sku/search", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            item: rawItem,
            source_ids: payload.source_ids,
            min_hd_px: minHdPx,
            shopify_domain: shopifyDomain,
            search_mode: payload.search_mode || "priority_fallback",
          }),
        });
        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || `HTTP ${res.status}`);
        }
        const data = await res.json();
        if (data.item) {
          upsertJobItem(data.item);
          appendClientLog(
            data.item.status === "not_found" ? "WARNING" : "INFO",
            `[${data.item.sku}] ${data.item.status} (${(data.item.candidates || []).length} kandidat)`
          );
        }
      } catch (err) {
        appendClientLog("ERROR", `[${rawItem.sku}] Gagal mencari: ${err.message}`);
      }

      completed += 1;
      updateProgressUI(completed, total, `Diproses ${completed} / ${total} SKU`);
      renderMetrics();
      renderReviewDashboard();

      if (payload.delay_seconds > 0 && nextIdx < total) {
        await new Promise((resolve) => setTimeout(resolve, Math.min(payload.delay_seconds * 250, 1500)));
      }
    }
  }

  await Promise.all(Array.from({ length: concurrency }, () => worker()));
  if (state.serverlessRunToken !== runToken) return;

  if (state.serverlessCancelled) {
    state.status = "cancelled";
    setGlobalStatus("cancelled", statusLabel("cancelled"));
    appendClientLog("WARNING", "Proses pencarian dihentikan oleh pengguna.");
  } else {
    state.status = "completed";
    setGlobalStatus("completed", statusLabel("completed"));
    updateProgressUI(total, total, "Pencarian selesai. Siap review visual & upload ke Google Drive.");
    appendClientLog("INFO", `Selesai memproses ${total} produk.`);
  }
  setRunButtons(state.status);
  renderMetrics();
  renderReviewDashboard();
}

async function handlePauseResume() {
  if (!state.activeJobId) {
    state.serverlessPaused = !state.serverlessPaused;
    state.status = state.serverlessPaused ? "paused" : "running";
    setRunButtons(state.status);
    setGlobalStatus(state.status, statusLabel(state.status));
    return;
  }
  const endpoint = state.status === "paused" ? "resume" : "pause";
  try {
    const res = await fetch(`/api/catalog-jobs/${state.activeJobId}/${endpoint}`, { method: "POST" });
    if (!res.ok) return;
    const job = await res.json();
    state.status = job.status;
    setRunButtons(job.status);
    setGlobalStatus(job.status, statusLabel(job.status));
  } catch (_) {}
}

async function handleCancelJob() {
  if (!state.activeJobId) {
    state.serverlessCancelled = true;
    state.serverlessPaused = false;
    els.cancelJobBtn.disabled = true;
    return;
  }
  els.cancelJobBtn.disabled = true;
  try {
    await fetch(`/api/catalog-jobs/${state.activeJobId}/cancel`, { method: "POST" });
  } catch (_) {}
}

function subscribeToCatalogJob(jobId) {
  closeEventStream();
  const es = new EventSource(`/api/catalog-jobs/${jobId}/events`);
  state.eventSource = es;

  es.addEventListener("snapshot", (ev) => {
    applyJobSnapshot(JSON.parse(ev.data));
  });
  es.addEventListener("status", (ev) => {
    const job = JSON.parse(ev.data);
    state.status = job.status;
    setRunButtons(job.status);
    setGlobalStatus(job.status, statusLabel(job.status));
    updateProgressUI(job.progress_current, job.progress_total, job.stage);
  });
  es.addEventListener("progress", (ev) => {
    const p = JSON.parse(ev.data);
    updateProgressUI(p.progress_current, p.progress_total, p.stage);
    els.reviewLoadingDetail.textContent = p.stage || "Memproses...";
  });
  es.addEventListener("log", (ev) => {
    state.logs.push(JSON.parse(ev.data));
    renderLogs();
  });
  es.addEventListener("item", (ev) => {
    const item = JSON.parse(ev.data);
    upsertJobItem(item);
    renderMetrics();
    renderReviewDashboard();
  });
  es.addEventListener("item_updated", (ev) => {
    const item = JSON.parse(ev.data);
    upsertJobItem(item);
    renderMetrics();
    renderReviewDashboard();
  });
  es.addEventListener("done", (ev) => {
    applyJobSnapshot(JSON.parse(ev.data));
    closeEventStream();
  });

  es.onerror = () => {
    closeEventStream();
    if (["running", "paused", "queued"].includes(state.status) && state.activeJobId) {
      startPolling(state.activeJobId);
    }
  };
}

function upsertJobItem(newItem) {
  const idx = state.jobItems.findIndex((it) => it.item_id === newItem.item_id);
  if (idx >= 0) {
    state.jobItems[idx] = newItem;
  } else {
    state.jobItems.push(newItem);
  }
}

function startPolling(jobId) {
  stopPolling();
  state.pollTimer = setInterval(async () => {
    try {
      const res = await fetch(`/api/catalog-jobs/${jobId}`);
      if (!res.ok) return;
      const job = await res.json();
      applyJobSnapshot(job);
      if (["completed", "cancelled", "failed"].includes(job.status)) {
        stopPolling();
      }
    } catch (_) {}
  }, 1500);
}

function stopPolling() {
  if (state.pollTimer) {
    clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

function closeEventStream() {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
  stopPolling();
}

function applyJobSnapshot(job) {
  state.status = job.status;
  if (Array.isArray(job.items)) state.jobItems = job.items;
  if (Array.isArray(job.logs)) state.logs = job.logs;

  updateProgressUI(job.progress_current, job.progress_total, job.stage);
  setRunButtons(job.status);
  setGlobalStatus(job.status, statusLabel(job.status));

  if (job.status === "failed" && job.error_message) {
    showErrorBanner(job.error_message);
  }
  renderMetrics();
  renderLogs();
  renderReviewDashboard();
}

function setRunButtons(status) {
  const active = status === "running" || status === "paused" || status === "queued";
  els.startJobBtn.disabled = active;
  els.pauseResumeBtn.disabled = !active;
  els.pauseResumeBtn.textContent = status === "paused" ? "Resume" : "Pause";
  els.cancelJobBtn.disabled = !active;
}

function setGlobalStatus(stateKey, text) {
  els.globalStatusPill.dataset.state = stateKey;
  els.globalStatusText.textContent = text;
}

function statusLabel(status) {
  const map = {
    idle: "Siap dijalankan",
    queued: "Dalam antrean",
    running: "Sedang berjalan",
    paused: "Dijeda",
    completed: "Selesai",
    cancelled: "Dibatalkan",
    failed: "Gagal",
  };
  return map[status] || status;
}

function updateProgressUI(current, total, stage) {
  const safeTotal = Math.max(total || 1, 1);
  const safeCur = Math.min(Math.max(current || 0, 0), safeTotal);
  const pct = Math.round((safeCur / safeTotal) * 100);
  els.stageLabel.textContent = stage || "Memproses";
  els.progressRatio.textContent = `${safeCur} / ${safeTotal} (${pct}%)`;
  els.progressFill.style.width = `${pct}%`;
  els.progressBar.setAttribute("aria-valuenow", String(pct));
}

function hasAnySelectedImage(item) {
  return Boolean(item.selected_cover_url) || (item.selected_gallery_urls?.length || 0) > 0;
}

function resolveSelectedSourceName(item) {
  const candidates = item.candidates || [];
  const refUrl = item.selected_cover_url || (item.selected_gallery_urls || [])[0] || "";
  if (!refUrl) return "-";
  const match = candidates.find((c) => c.url === refUrl);
  return match ? match.source_name : item.selected_source_name || "-";
}

function renderMetrics() {
  const totalCatalog = state.catalogQueue.length || state.jobItems.length;
  const processed = state.jobItems.length;
  const covered = state.jobItems.filter((it) => Boolean(it.selected_cover_url)).length;
  const anySelected = state.jobItems.filter(hasAnySelectedImage).length;
  const candCount = state.jobItems.reduce((acc, it) => acc + (it.candidates?.length || 0), 0);

  els.metricTotalCatalog.textContent = String(totalCatalog);
  els.metricProcessed.textContent = String(processed);
  els.metricCovered.textContent = String(covered);
  els.metricCandidates.textContent = String(candCount);

  const hasExportable = state.jobItems.length > 0;
  els.downloadExcelBtn.disabled = !hasExportable;
  els.downloadZipBtn.disabled = anySelected === 0;
  if (els.processDriveExcelBtn) {
    els.processDriveExcelBtn.disabled = covered === 0 || state.status === "running";
  }
}

function renderLogs() {
  if (!state.logs.length) {
    els.logConsole.innerHTML = '<p class="log-empty">Log proses akan muncul di sini saat pencarian HD dimulai.</p>';
    return;
  }
  const frag = document.createDocumentFragment();
  for (const entry of state.logs) {
    const line = document.createElement("div");
    line.className = "log-line";

    const ts = document.createElement("span");
    ts.className = "log-time";
    ts.textContent = `[${entry.timestamp || "--:--:--"}]`;

    const lvl = document.createElement("span");
    lvl.className = "log-lvl";
    lvl.dataset.lvl = entry.level || "INFO";
    lvl.textContent = entry.level || "INFO";

    const msg = document.createElement("span");
    msg.textContent = entry.message || "";

    line.append(ts, lvl, msg);
    frag.appendChild(line);
  }
  els.logConsole.innerHTML = "";
  els.logConsole.appendChild(frag);
  els.logConsole.scrollTop = els.logConsole.scrollHeight;
}

function renderReviewDashboard() {
  if (state.jobItems.length === 0) {
    els.reviewCardsList.hidden = true;
    if (state.status === "running" || state.status === "paused" || state.status === "queued") {
      els.reviewEmptyState.hidden = true;
      els.reviewLoadingState.hidden = false;
    } else {
      els.reviewLoadingState.hidden = true;
      els.reviewEmptyState.hidden = false;
    }
    els.reviewSummaryText.textContent = "Belum ada hasil pencarian untuk direview.";
    return;
  }

  els.reviewEmptyState.hidden = true;
  els.reviewLoadingState.hidden = true;
  els.reviewCardsList.hidden = false;

  const q = els.reviewSearchInput.value.trim().toLowerCase();
  const statusFilter = els.reviewStatusFilter.value;

  const filtered = state.jobItems.filter((item) => {
    if (statusFilter === "skipped") {
      if (hasAnySelectedImage(item)) return false;
    } else if (statusFilter !== "all" && item.status !== statusFilter) {
      return false;
    }
    if (!q) return true;
    return (
      (item.sku || "").toLowerCase().includes(q) ||
      (item.product_name || "").toLowerCase().includes(q) ||
      (item.search_query || "").toLowerCase().includes(q)
    );
  });

  els.reviewSummaryText.textContent = `Menampilkan ${filtered.length} dari ${state.jobItems.length} produk.`;

  if (filtered.length === 0) {
    els.reviewCardsList.innerHTML = '<div class="state-box"><h3>Tidak Ada Produk yang Cocok</h3><p>Ubah kata kunci pencarian atau filter status di atas.</p></div>';
    return;
  }

  const frag = document.createDocumentFragment();
  for (const item of filtered) {
    frag.appendChild(buildProductReviewCard(item));
  }
  els.reviewCardsList.innerHTML = "";
  els.reviewCardsList.appendChild(frag);
}

function buildProductReviewCard(item) {
  const card = document.createElement("article");
  card.className = "product-review-card";

  // Top Header
  const top = document.createElement("div");
  top.className = "review-card-top";

  const titleGroup = document.createElement("div");
  titleGroup.className = "review-card-title-group";

  const metaLine = document.createElement("div");
  metaLine.className = "review-meta-line";

  const skuTag = document.createElement("span");
  skuTag.className = "sku-tag";
  skuTag.textContent = item.sku || "-";

  const varTag = document.createElement("span");
  varTag.className = "queue-variant-pill";
  varTag.textContent = item.variant || "Default";

  const statusTag = document.createElement("span");
  statusTag.className = "status-badge";
  statusTag.dataset.status = item.status || "not_found";
  statusTag.textContent =
    item.status === "found_hd"
      ? "HD Ditemukan"
      : item.status === "low_res"
      ? "Resolusi Rendah"
      : "Tidak Ditemukan";

  metaLine.append(skuTag, varTag, statusTag);
  if (!hasAnySelectedImage(item)) {
    const skipTag = document.createElement("span");
    skipTag.className = "status-badge";
    skipTag.dataset.status = "skipped";
    skipTag.textContent = "Di-skip (Tidak Berubah)";
    metaLine.appendChild(skipTag);
  }

  const prodHeading = document.createElement("h3");
  prodHeading.className = "review-product-name";
  prodHeading.textContent = item.product_name || "Tanpa Nama";

  titleGroup.append(metaLine, prodHeading);

  // Re-scrape Bar
  const rescrapeBar = document.createElement("div");
  rescrapeBar.className = "rescrape-bar";

  const qInput = document.createElement("input");
  qInput.type = "text";
  qInput.className = "inline-query-input";
  qInput.value = item.search_query || "";
  qInput.setAttribute("aria-label", `Edit query untuk ${item.sku}`);

  const rescrapeBtn = document.createElement("button");
  rescrapeBtn.type = "button";
  rescrapeBtn.className = "btn-secondary-sm";
  rescrapeBtn.textContent = "Cari Ulang";
  rescrapeBtn.addEventListener("click", async () => {
    const newQ = qInput.value.trim();
    if (!newQ) return;
    rescrapeBtn.disabled = true;
    rescrapeBtn.textContent = "Mencari...";
    try {
      let data;
      if (state.activeJobId) {
        const res = await fetch(`/api/catalog-jobs/${state.activeJobId}/items/${item.item_id}/rescrape`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ search_query: newQ }),
        });
        if (!res.ok) throw new Error("Gagal mencari ulang.");
        data = await res.json();
      } else {
        const res = await fetch("/api/sku/search", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            item: {
              item_id: item.item_id,
              id: item.id || "",
              sku: item.sku,
              brand: item.brand || "",
              raw_brand: item.raw_brand ?? item.brand ?? "",
              product_name: item.product_name,
              product_status: item.product_status || "",
              kategori: item.kategori || "",
              deskripsi: item.deskripsi || "",
              kandungan: item.kandungan || "",
              cara_pakai: item.cara_pakai || "",
              variant: item.variant || "Default",
              old_image_url: item.old_image_url || "",
              existing_photos: item.existing_photos || [],
              search_query: newQ,
            },
            min_hd_px: Number(els.minHdPx.value) || 500,
            shopify_domain: (els.shopifyDomainInput?.value || "").trim(),
            search_mode: els.searchModeSelect?.value || "priority_fallback",
          }),
        });
        if (!res.ok) throw new Error("Gagal mencari ulang SKU.");
        data = await res.json();
      }
      if (data.item) {
        upsertJobItem(data.item);
        renderMetrics();
        renderReviewDashboard();
      }
    } catch (err) {
      showErrorBanner(err.message);
      rescrapeBtn.disabled = false;
      rescrapeBtn.textContent = "Cari Ulang";
    }
  });

  rescrapeBar.append(qInput, rescrapeBtn);
  top.append(titleGroup, rescrapeBar);

  // Split Comparison: Left = Foto Lama, Right = Kandidat HD
  const split = document.createElement("div");
  split.className = "comparison-split";

  // Left: Old Photo
  const oldPane = document.createElement("div");
  oldPane.className = "old-photo-pane";

  const oldHeading = document.createElement("p");
  oldHeading.className = "pane-heading";
  oldHeading.textContent = "Foto Lama (beautykendari.id)";

  const oldFrame = document.createElement("div");
  oldFrame.className = "square-frame";
  if (item.old_image_url) {
    const oldImg = document.createElement("img");
    oldImg.src = item.old_image_url;
    oldImg.alt = `Foto lama ${item.product_name}`;
    oldImg.width = 210;
    oldImg.height = 210;
    oldImg.loading = "lazy";
    oldImg.referrerPolicy = "no-referrer";
    oldImg.addEventListener("error", () => {
      oldFrame.innerHTML = '<span class="empty-photo-placeholder">Foto lama gagal dimuat dari URL</span>';
    });
    oldFrame.appendChild(oldImg);
  } else {
    oldFrame.innerHTML = '<span class="empty-photo-placeholder">Tidak ada URL foto lama</span>';
  }

  const oldDimBadge = document.createElement("span");
  oldDimBadge.className = "res-badge";
  oldDimBadge.textContent =
    item.old_width > 0 && item.old_height > 0
      ? `${item.old_width} × ${item.old_height} px`
      : item.old_image_url
      ? "Dimensi belum dicek"
      : "Kosong";

  oldPane.append(oldHeading, oldFrame, oldDimBadge);

  // Right: HD Candidates
  const candPane = document.createElement("div");
  candPane.className = "candidates-pane";

  const candidates = item.candidates || [];
  const activeSourceFilter = state.cardSourceFilters[item.item_id] || "all";
  const uniqueSources = Array.from(new Map(candidates.map((c) => [c.source_id, c.source_name])).entries());

  const candHead = document.createElement("div");
  candHead.className = "candidates-pane-head";

  const hasSelection = hasAnySelectedImage(item);
  const candTitle = document.createElement("p");
  candTitle.className = "pane-heading";
  candTitle.textContent = hasSelection
    ? `Kandidat Foto HD (${candidates.length}) | Terpilih: ${item.selected_source_name || "-"}`
    : `Kandidat Foto HD (${candidates.length}) | Tidak ada foto dipilih (SKU di-skip)`;

  const headControls = document.createElement("div");
  headControls.className = "candidates-head-controls";

  const filterTabs = document.createElement("div");
  filterTabs.className = "source-filter-tabs";
  if (uniqueSources.length > 1) {
    const allBtn = document.createElement("button");
    allBtn.type = "button";
    allBtn.className = "source-tab-btn";
    allBtn.textContent = `Semua (${candidates.length})`;
    allBtn.setAttribute("aria-pressed", String(activeSourceFilter === "all"));
    allBtn.addEventListener("click", () => {
      state.cardSourceFilters[item.item_id] = "all";
      renderReviewDashboard();
    });
    filterTabs.appendChild(allBtn);

    for (const [sid, sname] of uniqueSources) {
      const cnt = candidates.filter((c) => c.source_id === sid).length;
      const sBtn = document.createElement("button");
      sBtn.type = "button";
      sBtn.className = "source-tab-btn";
      sBtn.textContent = `${sname} (${cnt})`;
      sBtn.setAttribute("aria-pressed", String(activeSourceFilter === sid));
      sBtn.addEventListener("click", () => {
        state.cardSourceFilters[item.item_id] = sid;
        renderReviewDashboard();
      });
      filterTabs.appendChild(sBtn);
    }
  }
  headControls.appendChild(filterTabs);

  if (candidates.length > 0) {
    const skipBtn = document.createElement("button");
    skipBtn.type = "button";
    skipBtn.className = "btn-skip-sku";
    skipBtn.textContent = hasSelection ? "Skip SKU (Lepas Foto)" : "SKU Di-skip";
    skipBtn.disabled = !hasSelection;
    skipBtn.addEventListener("click", async () => {
      item.selected_cover_url = "";
      item.selected_gallery_urls = [];
      item.selected_source_name = "-";
      renderMetrics();
      renderReviewDashboard();
      await syncItemSelection(item);
    });
    headControls.appendChild(skipBtn);
  }

  candHead.append(candTitle, headControls);

  const visibleCandidates =
    activeSourceFilter === "all"
      ? candidates
      : candidates.filter((c) => c.source_id === activeSourceFilter);

  candPane.appendChild(candHead);

  if (visibleCandidates.length === 0) {
    const emptyBox = document.createElement("div");
    emptyBox.className = "state-box";
    emptyBox.innerHTML = "<p>Belum ada kandidat foto ditemukan. Edit kolom Query Pencarian di atas lalu klik <strong>Cari Ulang</strong>.</p>";
    candPane.appendChild(emptyBox);
  } else {
    const grid = document.createElement("div");
    grid.className = "candidates-grid";

    for (const cand of visibleCandidates) {
      const isCover = item.selected_cover_url === cand.url;
      const galleryList = item.selected_gallery_urls || [];
      const galIdx = galleryList.indexOf(cand.url);
      const isInGallery = galIdx >= 0;

      const cCard = document.createElement("div");
      cCard.className = `candidate-card${isCover ? " is-cover" : ""}`;

      const thumbBtn = document.createElement("button");
      thumbBtn.type = "button";
      thumbBtn.className = "candidate-thumb-btn";
      thumbBtn.setAttribute("aria-label", `Perbesar foto dari ${cand.source_name}`);

      const frame = document.createElement("div");
      frame.className = "square-frame";
      const img = document.createElement("img");
      img.src = cand.url;
      img.alt = `${item.search_query} - ${cand.source_name}`;
      img.width = 240;
      img.height = 240;
      img.loading = "lazy";
      img.referrerPolicy = "no-referrer";
      frame.appendChild(img);
      thumbBtn.appendChild(frame);
      thumbBtn.addEventListener("click", (ev) => {
        openImageModal(item, cand, ev.currentTarget);
      });

      const badges = document.createElement("div");
      badges.className = "candidate-badges";

      const srcBadge = document.createElement("span");
      srcBadge.className = "src-badge";
      srcBadge.style.backgroundColor = cand.badge_color || "#9D2B48";
      srcBadge.textContent = cand.source_name;

      const resBadge = document.createElement("span");
      resBadge.className = `res-badge ${cand.is_hd ? "is-hd" : "is-low"}`;
      resBadge.textContent =
        cand.width > 0 && cand.height > 0 ? `${cand.width}×${cand.height}px` : "Dimensi N/A";

      badges.append(srcBadge, resBadge);
      if (cand.is_white_bg) {
        const whiteBadge = document.createElement("span");
        whiteBadge.className = "white-bg-badge";
        whiteBadge.textContent = "White BG";
        badges.appendChild(whiteBadge);
      }

      const actions = document.createElement("div");
      actions.className = "candidate-actions";

      const coverBtn = document.createElement("button");
      coverBtn.type = "button";
      coverBtn.className = `btn-cover-select${isCover ? " active" : ""}`;
      coverBtn.textContent = isCover ? "Sampul Utama (URL 1)" : "Jadikan Sampul";
      coverBtn.addEventListener("click", async () => {
        if (isCover) {
          item.selected_cover_url = "";
          item.selected_source_name = resolveSelectedSourceName(item);
        } else {
          item.selected_cover_url = cand.url;
          item.selected_source_name = cand.source_name;
          item.selected_gallery_urls = (item.selected_gallery_urls || []).filter((u) => u !== cand.url);
        }
        renderMetrics();
        renderReviewDashboard();
        await syncItemSelection(item);
      });

      const galLabel = document.createElement("label");
      galLabel.className = "gallery-check-label";
      const galCb = document.createElement("input");
      galCb.type = "checkbox";
      galCb.checked = isInGallery;
      const maxGallery = item.selected_cover_url ? 9 : 10;
      const atPhotoLimit = galleryList.length >= maxGallery;
      galCb.disabled = isCover || (!isInGallery && atPhotoLimit);
      galCb.addEventListener("change", async () => {
        const list = [...(item.selected_gallery_urls || [])];
        if (galCb.checked) {
          if (!list.includes(cand.url) && cand.url !== item.selected_cover_url && list.length < maxGallery) {
            list.push(cand.url);
          }
        } else {
          const pos = list.indexOf(cand.url);
          if (pos >= 0) list.splice(pos, 1);
        }
        item.selected_gallery_urls = list;
        item.selected_source_name = resolveSelectedSourceName(item);
        renderMetrics();
        renderReviewDashboard();
        await syncItemSelection(item);
      });
      const galSpan = document.createElement("span");
      const gallerySlot = item.selected_cover_url ? galIdx + 2 : galIdx + 1;
      galSpan.textContent = isCover
        ? "Dipakai sebagai Sampul"
        : isInGallery
        ? `Galeri (foto_${gallerySlot})`
        : atPhotoLimit
        ? "Maks 10 foto tercapai"
        : "Tambah ke Galeri";
      galLabel.append(galCb, galSpan);

      actions.append(coverBtn, galLabel);
      cCard.append(thumbBtn, badges, actions);
      grid.appendChild(cCard);
    }

    candPane.appendChild(grid);
  }

  // Manual URL Override Row (for Google Images copy-paste fallback)
  const customRow = document.createElement("div");
  customRow.className = "custom-url-row";
  const customInput = document.createElement("input");
  customInput.type = "url";
  customInput.placeholder = "Atau tempel URL gambar manual (https://...)";
  customInput.setAttribute("aria-label", `URL gambar manual untuk ${item.sku}`);
  const customBtn = document.createElement("button");
  customBtn.type = "button";
  customBtn.className = "btn-ghost-sm";
  customBtn.textContent = "Pakai URL Ini";
  customBtn.addEventListener("click", async () => {
    const manualUrl = customInput.value.trim();
    if (!manualUrl.startsWith("http://") && !manualUrl.startsWith("https://")) {
      showErrorBanner("Masukkan URL gambar yang valid (http:// atau https://).");
      return;
    }
    item.candidates = [
      {
        url: manualUrl,
        source_id: "manual",
        source_name: "URL Manual",
        badge_color: "#0F766E",
        width: 0,
        height: 0,
        is_hd: true,
        is_white_bg: false,
        resolution_label: "Manual URL",
        score: 999,
      },
      ...(item.candidates || []).filter((c) => c.url !== manualUrl),
    ];
    item.selected_cover_url = manualUrl;
    item.selected_source_name = "URL Manual";
    item.status = "found_hd";
    renderMetrics();
    renderReviewDashboard();
    await syncItemSelection(item);
  });
  customRow.append(customInput, customBtn);
  candPane.appendChild(customRow);

  split.append(oldPane, candPane);
  card.append(top, split);
  return card;
}

async function syncItemSelection(item) {
  if (!state.activeJobId) return;
  try {
    await fetch(`/api/catalog-jobs/${state.activeJobId}/items/${item.item_id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        selected_cover_url: item.selected_cover_url,
        selected_gallery_urls: item.selected_gallery_urls,
        selected_source_name: item.selected_source_name,
        search_query: item.search_query,
      }),
    });
  } catch (_) {}
}

async function handleDownloadExcel() {
  if (!state.jobItems.length) return;
  try {
    const res = await fetch("/api/export-catalog", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        items: state.jobItems,
        search_mode: els.searchModeSelect.value,
        sheet_name: state.workbookMeta.sheet_name || "Informasi Penjualan",
        extra_sheets: state.workbookMeta.extra_sheets || [],
      }),
    });
    if (!res.ok) throw new Error("Gagal mengekspor Excel.");
    const blob = await res.blob();
    triggerBlobDownload(blob, "informasi_penjualan_updated.xlsx");
  } catch (err) {
    showErrorBanner(err.message);
  }
}

async function handleDownloadZip() {
  if (!state.jobItems.length) return;
  const origText = els.downloadZipBtn.textContent;
  els.downloadZipBtn.disabled = true;
  els.downloadZipBtn.textContent = "Memproses ZIP...";
  try {
    const res = await fetch("/api/export-zip", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        items: state.jobItems,
        convert_square: els.zipSquareToggle.checked,
        auto_remove_bg: els.zipRemoveBgToggle.checked,
        image_format: els.zipFormatSelect.value,
      }),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || "Gagal membuat arsip ZIP gambar.");
    }
    const blob = await res.blob();
    const suffix = els.zipSquareToggle.checked ? "1080x1080" : "original";
    triggerBlobDownload(blob, `beautykendari_hd_covers_${suffix}.zip`);
  } catch (err) {
    showErrorBanner(err.message);
  } finally {
    els.downloadZipBtn.textContent = origText;
    renderMetrics();
  }
}

let _bgRemovalModulePromise = null;

async function getBrowserBgRemover() {
  if (!_bgRemovalModulePromise) {
    _bgRemovalModulePromise = import("https://cdn.jsdelivr.net/npm/@imgly/background-removal@1.5.5/+esm");
  }
  const mod = await _bgRemovalModulePromise;
  return mod.removeBackground || mod.default;
}

function loadBlobAsImage(blob) {
  return new Promise((resolve, reject) => {
    const objUrl = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      URL.revokeObjectURL(objUrl);
      resolve(img);
    };
    img.onerror = (err) => {
      URL.revokeObjectURL(objUrl);
      reject(err);
    };
    img.src = objUrl;
  });
}

function areImageCornersWhite(img, threshold = 248) {
  const c = document.createElement("canvas");
  c.width = img.naturalWidth || img.width;
  c.height = img.naturalHeight || img.height;
  const ctx = c.getContext("2d", { willReadFrequently: true });
  ctx.fillStyle = "#FFFFFF";
  ctx.fillRect(0, 0, c.width, c.height);
  ctx.drawImage(img, 0, 0);
  const w = c.width;
  const h = c.height;
  const pts = [
    [2, 2],
    [Math.max(w - 3, 0), 2],
    [2, Math.max(h - 3, 0)],
    [Math.max(w - 3, 0), Math.max(h - 3, 0)],
  ];
  for (const [px, py] of pts) {
    const d = ctx.getImageData(px, py, 1, 1).data;
    if (d[0] < threshold || d[1] < threshold || d[2] < threshold) return false;
  }
  return true;
}

function getOpaqueBoundingBox(ctx, width, height, alphaThreshold = 15) {
  const data = ctx.getImageData(0, 0, width, height).data;
  let minX = width;
  let minY = height;
  let maxX = -1;
  let maxY = -1;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const a = data[(y * width + x) * 4 + 3];
      if (a > alphaThreshold) {
        if (x < minX) minX = x;
        if (x > maxX) maxX = x;
        if (y < minY) minY = y;
        if (y > maxY) maxY = y;
      }
    }
  }
  if (maxX < minX || maxY < minY) return { x: 0, y: 0, w: width, h: height };
  return { x: minX, y: minY, w: maxX - minX + 1, h: maxY - minY + 1 };
}

async function processImageBlobToSquare1080(rawBlob, useRemoveBg) {
  const origImg = await loadBlobAsImage(rawBlob);
  let activeImg = origImg;
  let trimTransparent = false;

  if (useRemoveBg && !areImageCornersWhite(origImg, 248)) {
    try {
      const removeBackground = await getBrowserBgRemover();
      const cutoutBlob = await removeBackground(rawBlob, { output: { format: "image/png", quality: 0.92 } });
      activeImg = await loadBlobAsImage(cutoutBlob);
      trimTransparent = true;
    } catch (err) {
      appendClientLog("WARNING", `Hapus BG browser fallback ke kanvas putih: ${err?.message || err}`);
    }
  }

  const srcW = activeImg.naturalWidth || activeImg.width;
  const srcH = activeImg.naturalHeight || activeImg.height;
  const srcCanvas = document.createElement("canvas");
  srcCanvas.width = srcW;
  srcCanvas.height = srcH;
  const srcCtx = srcCanvas.getContext("2d", { willReadFrequently: true });
  srcCtx.drawImage(activeImg, 0, 0);

  const box = trimTransparent
    ? getOpaqueBoundingBox(srcCtx, srcW, srcH)
    : { x: 0, y: 0, w: srcW, h: srcH };

  const outCanvas = document.createElement("canvas");
  outCanvas.width = 1080;
  outCanvas.height = 1080;
  const outCtx = outCanvas.getContext("2d");
  outCtx.fillStyle = "#FFFFFF";
  outCtx.fillRect(0, 0, 1080, 1080);

  const maxTarget = trimTransparent ? 930 : 970;
  const scale = Math.min(maxTarget / box.w, maxTarget / box.h);
  const drawW = Math.round(box.w * scale);
  const drawH = Math.round(box.h * scale);
  const offsetX = Math.round((1080 - drawW) / 2);
  const offsetY = Math.round((1080 - drawH) / 2);
  outCtx.imageSmoothingEnabled = true;
  outCtx.imageSmoothingQuality = "high";
  outCtx.drawImage(srcCanvas, box.x, box.y, box.w, box.h, offsetX, offsetY, drawW, drawH);

  return await new Promise((resolve, reject) => {
    outCanvas.toBlob(
      (blob) => (blob ? resolve(blob) : reject(new Error("Gagal mengonversi kanvas 1080×1080 JPG."))),
      "image/jpeg",
      0.93
    );
  });
}

function slugifyNameClient(text) {
  return (text || "produk")
    .replace(/[^A-Za-z0-9._-]+/g, "_")
    .replace(/_+/g, "_")
    .replace(/^[_.]|[_.]$/g, "")
    .slice(0, 48) || "produk";
}

async function handleProcessDriveAndExportExcel() {
  const targets = state.jobItems.filter((it) => Boolean(it.selected_cover_url));
  if (!targets.length) {
    showErrorBanner("Belum ada produk dengan foto sampul terpilih.");
    return;
  }
  if (!state.capabilities?.drive_status?.configured) {
    showErrorBanner(
      "Google Drive belum dikonfigurasi di Vercel Environment Variables (GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN). " +
      "Gunakan 'Unduh ZIP Gambar' atau atur Env Var Drive terlebih dahulu."
    );
    return;
  }

  hideErrorBanner();
  if (els.driveResultBanner) els.driveResultBanner.hidden = true;
  const origLabel = els.processDriveExcelBtn.textContent;
  els.processDriveExcelBtn.disabled = true;
  els.processDriveExcelBtn.textContent = "Membuat folder Drive...";
  state.serverlessPaused = false;
  state.serverlessCancelled = false;
  const runToken = ++state.serverlessRunToken;
  setRunButtons("running");
  setGlobalStatus("running", "Memproses 1:1 putih & mengunggah ke Drive...");

  const today = new Date().toISOString().slice(0, 10);
  const folderName = (els.driveFolderInput?.value || "").trim() || `BeautyKendari_1x1_${today}`;

  try {
    const folderRes = await fetch("/api/drive/init-folder", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ folder_name: folderName }),
    });
    if (!folderRes.ok) {
      const errData = await folderRes.json().catch(() => ({}));
      throw new Error(errData.detail || "Gagal membuat folder publik Google Drive.");
    }
    const folderInfo = await folderRes.json();
    appendClientLog("INFO", `Folder Google Drive siap: ${folderInfo.folder_name} (${folderInfo.folder_url})`);

    const useRemoveBg = Boolean(els.zipRemoveBgToggle?.checked);
    const total = targets.length;
    let uploadedCount = 0;

    for (let i = 0; i < targets.length; i++) {
      await waitWhileServerlessPaused(runToken);
      if (state.serverlessCancelled) break;

      const item = targets[i];
      const coverUrl = String(item.selected_cover_url || "").trim();
      updateProgressUI(i, total, `Memproses 1:1 putih & upload [${i + 1}/${total}] ${item.sku}`);

      if (coverUrl.startsWith("https://drive.google.com/uc?export=view&id=")) {
        uploadedCount += 1;
        continue;
      }

      try {
        const proxyRes = await fetch(`/api/image-proxy?url=${encodeURIComponent(coverUrl)}`);
        if (!proxyRes.ok) throw new Error(`HTTP ${proxyRes.status} saat unduh gambar sumber`);
        const rawBlob = await proxyRes.blob();
        const processedBlob = await processImageBlobToSquare1080(rawBlob, useRemoveBg);

        const slug = slugifyNameClient(item.product_name || item.search_query);
        const filename = `${item.sku}_${slug}_01_cover.jpg`;
        const form = new FormData();
        form.append("file", processedBlob, filename);
        form.append("filename", filename);
        form.append("folder_id", folderInfo.folder_id);
        form.append("convert_square", "true");

        const upRes = await fetch("/api/drive/upload-image", { method: "POST", body: form });
        if (!upRes.ok) {
          const errData = await upRes.json().catch(() => ({}));
          throw new Error(errData.detail || `HTTP ${upRes.status}`);
        }
        const upData = await upRes.json();
        item.selected_cover_url = upData.direct_url;
        item.selected_source_name = `${item.selected_source_name || "HD"} -> Google Drive 1:1`;
        uploadedCount += 1;
        appendClientLog("INFO", `[${item.sku}] Terunggah 1:1 putih -> ${upData.direct_url}`);
      } catch (err) {
        appendClientLog("ERROR", `[${item.sku}] Gagal proses/upload Drive: ${err.message}`);
      }

      updateProgressUI(i + 1, total, `Terunggah ${uploadedCount} / ${total} ke Google Drive`);
      renderMetrics();
      if (i + 1 < targets.length) {
        await new Promise((resolve) => setTimeout(resolve, 350));
      }
    }

    if (!state.serverlessCancelled) {
      await handleDownloadExcel();
      if (els.driveResultBanner) {
        els.driveResultText.textContent = `Berhasil mengunggah ${uploadedCount}/${total} gambar 1:1 putih ke Google Drive & mengekspor Excel!`;
        els.driveResultLink.href = folderInfo.folder_url;
        els.driveResultBanner.hidden = false;
      }
      setGlobalStatus("completed", "Selesai Upload Drive & Export Excel");
    } else {
      setGlobalStatus("cancelled", statusLabel("cancelled"));
    }
  } catch (err) {
    showErrorBanner(err.message);
    setGlobalStatus("failed", "Gagal upload Drive");
  } finally {
    els.processDriveExcelBtn.textContent = origLabel;
    state.status = state.serverlessCancelled ? "cancelled" : "completed";
    setRunButtons(state.status);
    renderMetrics();
    renderReviewDashboard();
  }
}

function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function openImageModal(item, cand, triggerEl) {
  state.lastFocusBeforeModal = triggerEl;
  const bgNote = cand.is_white_bg ? " | White BG" : "";
  els.modalSubtitle.textContent = `${item.sku} | ${cand.source_name} | ${cand.resolution_label || ""}${bgNote}`;
  els.modalImg.src = cand.url;
  els.modalImg.alt = `${item.product_name} (${cand.source_name})`;
  els.modalUrlInput.value = cand.url;
  els.modalOpenLink.href = cand.url;
  els.modalCopyFeedback.textContent = "";
  els.imageModal.showModal();
  els.modalCloseBtn.focus();
}

function restoreModalFocus() {
  if (state.lastFocusBeforeModal && typeof state.lastFocusBeforeModal.focus === "function") {
    state.lastFocusBeforeModal.focus();
  }
  state.lastFocusBeforeModal = null;
}

async function copyModalUrl() {
  const url = els.modalUrlInput.value;
  if (!url) return;
  try {
    await navigator.clipboard.writeText(url);
    els.modalCopyFeedback.textContent = "URL berhasil disalin ke clipboard.";
  } catch (_) {
    els.modalUrlInput.select();
    els.modalCopyFeedback.textContent = "Pilih teks URL lalu tekan Ctrl+C.";
  }
}

function showErrorBanner(msg) {
  els.errorBannerText.textContent = msg;
  els.errorBanner.hidden = false;
}

function hideErrorBanner() {
  els.errorBanner.hidden = true;
  els.errorBannerText.textContent = "";
}

document.addEventListener("DOMContentLoaded", initApp);
