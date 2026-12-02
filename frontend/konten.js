/* Client-side controller for Menu 2: Isi Deskripsi, Kandungan & Cara Pakai */

const state = {
  items: [],
  workbookMeta: {
    sheet_name: "Informasi Penjualan",
    extra_sheets: [],
  },
  aiInfo: { provider: "smart_id", model: "web-extractor-id", configured: false },
  running: false,
  paused: false,
  cancelled: false,
  baseCache: new Map(),
};

const els = {
  aiModePill: document.getElementById("ai-mode-pill"),
  globalStatusPill: document.getElementById("global-status-pill"),
  globalStatusText: document.getElementById("global-status-text"),
  authLogoutBtn: document.getElementById("auth-logout-btn"),
  authGateModal: document.getElementById("auth-gate-modal"),
  authLoginForm: document.getElementById("auth-login-form"),
  authPasswordInput: document.getElementById("auth-password-input"),
  authErrorMsg: document.getElementById("auth-error-msg"),
  loadSampleBtn: document.getElementById("load-sample-btn"),
  catalogFileInput: document.getElementById("catalog-file-input"),
  uploadDropzone: document.getElementById("upload-dropzone"),
  uploadStatusText: document.getElementById("upload-status-text"),
  uploadError: document.getElementById("upload-error"),
  contentRunForm: document.getElementById("content-run-form"),
  shopifyDomainInput: document.getElementById("shopify-domain-input"),
  fillOnlyEmptyToggle: document.getElementById("fill-only-empty-toggle"),
  shareVariantsToggle: document.getElementById("share-variants-toggle"),
  useAiRow: document.getElementById("use-ai-row"),
  useAiToggle: document.getElementById("use-ai-toggle"),
  startBtn: document.getElementById("start-btn"),
  pauseBtn: document.getElementById("pause-btn"),
  cancelBtn: document.getElementById("cancel-btn"),
  exportExcelBtn: document.getElementById("export-excel-btn"),
  mTotal: document.getElementById("m-total"),
  mComplete: document.getElementById("m-complete"),
  mGenerated: document.getElementById("m-generated"),
  mPreserved: document.getElementById("m-preserved"),
  stageLabel: document.getElementById("stage-label"),
  progressRatio: document.getElementById("progress-ratio"),
  progressFill: document.getElementById("progress-fill"),
  errorBanner: document.getElementById("error-banner"),
  errorBannerText: document.getElementById("error-banner-text"),
  logConsole: document.getElementById("log-console"),
  editorSummary: document.getElementById("editor-summary"),
  searchFilterInput: document.getElementById("search-filter-input"),
  statusFilterSelect: document.getElementById("status-filter-select"),
  cardsContainer: document.getElementById("cards-container"),
};

async function initKontenPage() {
  bindEvents();
  await checkAuthAndHealth();
  renderAll();
}

function bindEvents() {
  els.authLoginForm.addEventListener("submit", handleLogin);
  els.authLogoutBtn.addEventListener("click", handleLogout);
  els.loadSampleBtn.addEventListener("click", loadSampleCatalog);
  els.catalogFileInput.addEventListener("change", (e) => {
    if (e.target.files?.length) uploadFile(e.target.files[0]);
  });
  els.uploadDropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    els.uploadDropzone.classList.add("drag-over");
  });
  els.uploadDropzone.addEventListener("dragleave", () => els.uploadDropzone.classList.remove("drag-over"));
  els.uploadDropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    els.uploadDropzone.classList.remove("drag-over");
    if (e.dataTransfer?.files?.length) uploadFile(e.dataTransfer.files[0]);
  });

  els.contentRunForm.addEventListener("submit", handleStartGenerate);
  els.pauseBtn.addEventListener("click", () => {
    state.paused = !state.paused;
    els.pauseBtn.textContent = state.paused ? "Resume" : "Pause";
    setGlobalStatus(state.paused ? "paused" : "running", state.paused ? "Dijeda" : "Mengisi konten...");
  });
  els.cancelBtn.addEventListener("click", () => {
    state.cancelled = true;
    state.paused = false;
  });
  els.exportExcelBtn.addEventListener("click", handleExportExcel);
  els.searchFilterInput.addEventListener("input", renderCards);
  els.statusFilterSelect.addEventListener("change", renderCards);
}

async function checkAuthAndHealth() {
  try {
    const [healthRes, authRes] = await Promise.all([fetch("/api/health"), fetch("/api/auth/status")]);
    if (healthRes.ok) {
      const h = await healthRes.json();
      state.aiInfo = h.ai || state.aiInfo;
      if (state.aiInfo.configured) {
        els.aiModePill.textContent = `AI Aktif: ${state.aiInfo.provider.toUpperCase()} (${state.aiInfo.model})`;
        els.useAiRow.hidden = false;
        els.useAiToggle.checked = true;
      } else {
        els.aiModePill.textContent = "Siap Pakai Tanpa API Key (Ekstraktor Web + Sintesis ID)";
        els.useAiRow.hidden = true;
        els.useAiToggle.checked = false;
      }
    }
    const authData = authRes.ok ? await authRes.json() : { auth_required: false, authenticated: true };
    if (authData.auth_required && !authData.authenticated) {
      els.authGateModal.showModal();
    } else if (authData.auth_required && authData.authenticated) {
      els.authLogoutBtn.hidden = false;
    }
  } catch (_) {}
}

async function handleLogin(e) {
  e.preventDefault();
  els.authErrorMsg.hidden = true;
  const res = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password: els.authPasswordInput.value }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    els.authErrorMsg.textContent = err.detail || "Password salah.";
    els.authErrorMsg.hidden = false;
    return;
  }
  els.authGateModal.close();
  els.authLogoutBtn.hidden = false;
  await checkAuthAndHealth();
}

async function handleLogout() {
  await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
  els.authLogoutBtn.hidden = true;
  els.authPasswordInput.value = "";
  els.authGateModal.showModal();
}

async function loadSampleCatalog() {
  clearErrors();
  const res = await fetch("/api/catalog/sample");
  if (!res.ok) return showError("Gagal memuat contoh katalog.");
  const data = await res.json();
  applyLoadedCatalog(data, "Contoh Katalog (5 Produk)");
}

async function uploadFile(file) {
  clearErrors();
  const form = new FormData();
  form.append("file", file);
  els.uploadStatusText.textContent = `Mengunggah ${file.name}...`;
  const res = await fetch("/api/catalog/upload", { method: "POST", body: form });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    els.uploadError.textContent = err.detail || "Gagal membaca file.";
    els.uploadError.hidden = false;
    return;
  }
  const data = await res.json();
  applyLoadedCatalog(data, file.name);
}

function applyLoadedCatalog(data, label) {
  state.items = (data.items || []).map((it) => ({
    ...it,
    selected_cover_url: "",
    selected_gallery_urls: [],
    content_status:
      it.deskripsi?.trim() && it.kandungan?.trim() && it.cara_pakai?.trim() ? "existing" : "pending",
    content_source_info: "",
  }));
  state.workbookMeta = {
    sheet_name: data.sheet_name || "Informasi Penjualan",
    extra_sheets: data.extra_sheets || [],
  };
  state.baseCache.clear();
  els.uploadStatusText.textContent = `${label} dimuat (${state.items.length} SKU).`;
  els.logConsole.innerHTML = "";
  appendLog(`Katalog dimuat: ${state.items.length} SKU (kolom foto & sheet lain dipertahankan).`);
  renderAll();
}

function normalizeClientBaseKey(brand, nama) {
  const clean = String(nama || "")
    .replace(/\[[^\]]+\]/g, " ")
    .replace(/\([^)]+\)/g, " ")
    .replace(/\bG2G\b/gi, "Glad2Glow")
    .replace(/\s*[-–|]\s*(?:FULL|REFILL)?\s*\d{1,2}\.?\s*[A-Za-z ]+$/i, "")
    .replace(/\s*[-–|]\s*Shade\s*[^/]+$/i, "")
    .replace(/\b\d+(?:\.\d+)?\s?(?:ml|gr|g|mg|oz)\b/gi, " ")
    .replace(/\b(?:full|refill|mini|travel size)\b/gi, " ")
    .replace(/[^a-zA-Z0-9]+/g, " ")
    .trim()
    .toLowerCase();
  return `${String(brand || "").trim().toLowerCase()}|${clean}`;
}

async function handleStartGenerate(e) {
  e.preventDefault();
  if (!state.items.length || state.running) return;
  clearErrors();
  state.running = true;
  state.paused = false;
  state.cancelled = false;
  state.baseCache.clear();
  setButtons(true);
  setGlobalStatus("running", "Mengisi deskripsi, kandungan & cara pakai...");

  const fillOnlyEmpty = els.fillOnlyEmptyToggle.checked;
  const shareVariants = els.shareVariantsToggle.checked;
  const useAi = els.useAiToggle.checked;
  const shopifyDomain = els.shopifyDomainInput.value.trim();
  const total = state.items.length;

  for (let i = 0; i < total; i++) {
    while (state.paused && !state.cancelled) {
      await new Promise((r) => setTimeout(r, 250));
    }
    if (state.cancelled) break;

    const item = state.items[i];
    const nama = item.product_name || item.nama || "";
    const brand = item.raw_brand || item.brand || "";
    updateProgress(i, total, `Memproses [${i + 1}/${total}] ${item.sku} | ${nama}`);

    const allFilled = Boolean(item.deskripsi?.trim() && item.kandungan?.trim() && item.cara_pakai?.trim());
    if (fillOnlyEmpty && allFilled) {
      item.content_status = "preserved";
      item.content_source_info = "Dipertahankan (sudah terisi)";
      state.baseCache.set(normalizeClientBaseKey(brand, nama), {
        deskripsi: item.deskripsi,
        kandungan: item.kandungan,
        cara_pakai: item.cara_pakai,
        content_source_info: item.content_source_info,
      });
      updateProgress(i + 1, total, `Selesai [${i + 1}/${total}]`);
      renderMetrics();
      continue;
    }

    const bKey = normalizeClientBaseKey(brand, nama);
    if (shareVariants && state.baseCache.has(bKey)) {
      const cached = state.baseCache.get(bKey);
      if (!fillOnlyEmpty || !item.deskripsi?.trim()) item.deskripsi = cached.deskripsi;
      if (!fillOnlyEmpty || !item.kandungan?.trim()) item.kandungan = cached.kandungan;
      if (!fillOnlyEmpty || !item.cara_pakai?.trim()) item.cara_pakai = cached.cara_pakai;
      item.content_status = "done";
      item.content_source_info = `Disamakan dari varian sejenis (${cached.content_source_info})`;
      appendLog(`[${item.sku}] Disamakan otomatis dari varian sejenis.`);
      updateProgress(i + 1, total, `Selesai [${i + 1}/${total}]`);
      renderMetrics();
      continue;
    }

    try {
      const res = await fetch("/api/content/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item, shopify_domain: shopifyDomain, fill_only_empty: fillOnlyEmpty, use_ai: useAi }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${res.status}`);
      }
      const data = await res.json();
      if (data.item) {
        state.items[i] = data.item;
        const resolvedKey = data.base_key || bKey;
        state.baseCache.set(resolvedKey, {
          deskripsi: data.item.deskripsi,
          kandungan: data.item.kandungan,
          cara_pakai: data.item.cara_pakai,
          content_source_info: data.item.content_source_info,
        });
        appendLog(`[${data.item.sku}] OK -> ${data.item.content_source_info}`);
      }
    } catch (err) {
      appendLog(`[${item.sku}] ERROR: ${err.message}`);
    }

    updateProgress(i + 1, total, `Diproses ${i + 1} / ${total} SKU`);
    renderMetrics();
    renderCards();
  }

  state.running = false;
  setButtons(false);
  setGlobalStatus(state.cancelled ? "cancelled" : "completed", state.cancelled ? "Dibatalkan" : "Selesai");
  updateProgress(total, total, state.cancelled ? "Dihentikan oleh pengguna" : "Selesai mengisi deskripsi, kandungan & cara pakai.");
  renderAll();
}

async function regenerateSingleItem(idx) {
  const item = state.items[idx];
  if (!item) return;
  const res = await fetch("/api/content/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      item,
      shopify_domain: els.shopifyDomainInput.value.trim(),
      fill_only_empty: false,
      use_ai: els.useAiToggle.checked,
    }),
  });
  if (!res.ok) return showError("Gagal generate ulang SKU.");
  const data = await res.json();
  if (data.item) {
    state.items[idx] = data.item;
    appendLog(`[${data.item.sku}] Di-generate ulang -> ${data.item.content_source_info}`);
    renderAll();
  }
}

function applyToSiblingVariants(idx) {
  const src = state.items[idx];
  if (!src) return;
  const srcKey = normalizeClientBaseKey(src.raw_brand || src.brand, src.product_name || src.nama);
  let count = 0;
  for (let i = 0; i < state.items.length; i++) {
    if (i === idx) continue;
    const it = state.items[i];
    if (normalizeClientBaseKey(it.raw_brand || it.brand, it.product_name || it.nama) === srcKey) {
      it.deskripsi = src.deskripsi;
      it.kandungan = src.kandungan;
      it.cara_pakai = src.cara_pakai;
      it.content_status = "done";
      it.content_source_info = `Disalin manual dari SKU ${src.sku}`;
      count += 1;
    }
  }
  appendLog(`[${src.sku}] Konten disalin ke ${count} varian sejenis.`);
  renderAll();
}

async function handleExportExcel() {
  if (!state.items.length) return;
  const res = await fetch("/api/export-catalog", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      items: state.items,
      search_mode: "content_fill",
      sheet_name: state.workbookMeta.sheet_name || "Informasi Penjualan",
      extra_sheets: state.workbookMeta.extra_sheets || [],
    }),
  });
  if (!res.ok) return showError("Gagal mengekspor Excel.");
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "informasi_penjualan_konten_lengkap.xlsx";
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function renderAll() {
  renderMetrics();
  renderCards();
  setButtons(state.running);
}

function renderMetrics() {
  const total = state.items.length;
  const complete = state.items.filter((i) => i.deskripsi?.trim() && i.kandungan?.trim() && i.cara_pakai?.trim()).length;
  const generated = state.items.filter((i) => i.content_status === "done").length;
  const preserved = state.items.filter((i) => i.content_status === "preserved" || i.content_status === "existing").length;

  els.mTotal.textContent = String(total);
  els.mComplete.textContent = String(complete);
  els.mGenerated.textContent = String(generated);
  els.mPreserved.textContent = String(preserved);
  els.exportExcelBtn.disabled = total === 0 || state.running;
}

function renderCards() {
  const q = els.searchFilterInput.value.trim().toLowerCase();
  const st = els.statusFilterSelect.value;
  const filtered = state.items
    .map((item, idx) => ({ item, idx }))
    .filter(({ item }) => {
      const complete = Boolean(item.deskripsi?.trim() && item.kandungan?.trim() && item.cara_pakai?.trim());
      if (st === "pending" && complete) return false;
      if (st === "done" && item.content_status !== "done") return false;
      if (st === "preserved" && item.content_status !== "preserved" && item.content_status !== "existing") return false;
      if (!q) return true;
      return (
        String(item.sku || "").toLowerCase().includes(q) ||
        String(item.product_name || item.nama || "").toLowerCase().includes(q) ||
        String(item.brand || "").toLowerCase().includes(q)
      );
    });

  els.editorSummary.textContent = state.items.length
    ? `Menampilkan ${filtered.length} dari ${state.items.length} SKU.`
    : "Unggah file katalog di atas untuk menampilkan daftar SKU.";

  els.cardsContainer.innerHTML = "";
  const frag = document.createDocumentFragment();
  for (const { item, idx } of filtered) {
    const card = document.createElement("article");
    card.className = "product-review-card";

    const top = document.createElement("div");
    top.className = "review-card-top";

    const titleGroup = document.createElement("div");
    titleGroup.className = "review-card-title-group";

    const metaLine = document.createElement("div");
    metaLine.className = "review-meta-line";
    if (item.old_image_url) {
      const thumb = document.createElement("img");
      thumb.className = "content-thumb-mini";
      thumb.src = item.old_image_url;
      thumb.alt = item.sku;
      thumb.width = 48;
      thumb.height = 48;
      thumb.referrerPolicy = "no-referrer";
      thumb.onerror = () => thumb.remove();
      metaLine.appendChild(thumb);
    }

    const skuTag = document.createElement("span");
    skuTag.className = "sku-tag";
    skuTag.textContent = item.sku || "-";

    const brandTag = document.createElement("span");
    brandTag.className = "queue-variant-pill";
    brandTag.textContent = `${item.raw_brand || item.brand || "-"} | ${item.kategori || "-"}`;

    const isComplete = Boolean(item.deskripsi?.trim() && item.kandungan?.trim() && item.cara_pakai?.trim());
    const stTag = document.createElement("span");
    stTag.className = "status-badge";
    stTag.dataset.status = item.content_status === "done" ? "found_hd" : isComplete ? "low_res" : "not_found";
    stTag.textContent = item.content_status === "done" ? "Baru Diisi" : isComplete ? "Terisi / Dipertahankan" : "Belum Lengkap";

    metaLine.append(skuTag, brandTag, stTag);
    if (item.content_source_info) {
      const srcTag = document.createElement("span");
      srcTag.className = "queue-variant-pill";
      srcTag.textContent = item.content_source_info;
      metaLine.appendChild(srcTag);
    }

    const h3 = document.createElement("h3");
    h3.className = "review-product-name";
    h3.textContent = item.product_name || item.nama || "Tanpa Nama";
    titleGroup.append(metaLine, h3);

    const actions = document.createElement("div");
    actions.className = "rescrape-bar";
    const regenBtn = document.createElement("button");
    regenBtn.type = "button";
    regenBtn.className = "btn-secondary-sm";
    regenBtn.textContent = "Generate Ulang";
    regenBtn.addEventListener("click", async () => {
      regenBtn.disabled = true;
      regenBtn.textContent = "Memproses...";
      await regenerateSingleItem(idx);
    });

    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.className = "btn-ghost-sm";
    copyBtn.textContent = "Samakan Varian Sejenis";
    copyBtn.addEventListener("click", () => applyToSiblingVariants(idx));

    actions.append(regenBtn, copyBtn);
    top.append(titleGroup, actions);

    const grid = document.createElement("div");
    grid.className = "content-fields-grid";
    for (const [field, label] of [
      ["deskripsi", "Deskripsi"],
      ["kandungan", "Kandungan (• bullet)"],
      ["cara_pakai", "Cara Pakai (1. 2. 3.)"],
    ]) {
      const wrap = document.createElement("div");
      wrap.className = "field-group";
      const lbl = document.createElement("label");
      lbl.textContent = label;
      const ta = document.createElement("textarea");
      ta.value = item[field] || "";
      ta.addEventListener("input", () => {
        item[field] = ta.value;
        renderMetrics();
      });
      wrap.append(lbl, ta);
      grid.appendChild(wrap);
    }

    card.append(top, grid);
    frag.appendChild(card);
  }
  els.cardsContainer.appendChild(frag);
}

function setButtons(running) {
  els.startBtn.disabled = running || state.items.length === 0;
  els.pauseBtn.disabled = !running;
  els.cancelBtn.disabled = !running;
  els.exportExcelBtn.disabled = running || state.items.length === 0;
}

function setGlobalStatus(st, text) {
  els.globalStatusPill.dataset.state = st;
  els.globalStatusText.textContent = text;
}

function updateProgress(cur, total, label) {
  const safeTotal = Math.max(total || 1, 1);
  const pct = Math.round((Math.min(cur, safeTotal) / safeTotal) * 100);
  els.stageLabel.textContent = label;
  els.progressRatio.textContent = `${cur} / ${total} (${pct}%)`;
  els.progressFill.style.width = `${pct}%`;
}

function appendLog(msg) {
  if (els.logConsole.querySelector(".log-empty")) {
    els.logConsole.innerHTML = "";
  }
  const line = document.createElement("div");
  line.className = "log-line";
  line.textContent = `[${new Date().toTimeString().slice(0, 8)}] ${msg}`;
  els.logConsole.appendChild(line);
  els.logConsole.scrollTop = els.logConsole.scrollHeight;
}

function showError(msg) {
  els.errorBannerText.textContent = msg;
  els.errorBanner.hidden = false;
}

function clearErrors() {
  els.errorBanner.hidden = true;
  els.uploadError.hidden = true;
}

document.addEventListener("DOMContentLoaded", initKontenPage);
