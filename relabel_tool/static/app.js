const state = {
  rows: [],
  filtered: [],
  stats: null,
  config: null,
  currentId: null,
  renderedVideoPhysicalId: null,
  selected: new Set(),
  sameTrajectoryMode: localStorage.getItem("sameTrajectoryMode") === "true",
  autoPreferenceGroupByTask: localStorage.getItem("autoPreferenceGroupByTask") === "true",
  rightScrollTop: Number(localStorage.getItem("rightPaneScrollTop") || 0),
  dirty: false,
  saveTimer: null,
  syncLeader: null,
};

const els = {
  statsLine: document.getElementById("statsLine"),
  refreshBtn: document.getElementById("refreshBtn"),
  exportBtn: document.getElementById("exportBtn"),
  searchInput: document.getElementById("searchInput"),
  qualityFilter: document.getElementById("qualityFilter"),
  statusFilter: document.getElementById("statusFilter"),
  trajectoryList: document.getElementById("trajectoryList"),
  detailTitle: document.getElementById("detailTitle"),
  detailSubtitle: document.getElementById("detailSubtitle"),
  detailBadges: document.getElementById("detailBadges"),
  videoGrid: document.getElementById("videoGrid"),
  exportPanel: document.getElementById("exportPanel"),
  labelForm: document.getElementById("labelForm"),
  taskInput: document.getElementById("taskInput"),
  qualityButtons: document.getElementById("qualityButtons"),
  partialSlider: document.getElementById("partialSlider"),
  partialInput: document.getElementById("partialInput"),
  cameraInput: document.getElementById("cameraInput"),
  dataSourceInput: document.getElementById("dataSourceInput"),
  isRobotInput: document.getElementById("isRobotInput"),
  preferenceGroupInput: document.getElementById("preferenceGroupInput"),
  preferenceRankInput: document.getElementById("preferenceRankInput"),
  autoPreferenceGroupInput: document.getElementById("autoPreferenceGroupInput"),
  autoFailOtherTasksInput: document.getElementById("autoFailOtherTasksInput"),
  framesInput: document.getElementById("framesInput"),
  notesInput: document.getElementById("notesInput"),
  dropInput: document.getElementById("dropInput"),
  insufficientInfoInput: document.getElementById("insufficientInfoInput"),
  registryTaskList: document.getElementById("registryTaskList"),
  variantList: document.getElementById("variantList"),
  addNegativeVariantBtn: document.getElementById("addNegativeVariantBtn"),
  addPositiveVariantBtn: document.getElementById("addPositiveVariantBtn"),
  validationBox: document.getElementById("validationBox"),
  saveBtn: document.getElementById("saveBtn"),
  prevBtn: document.getElementById("prevBtn"),
  nextBtn: document.getElementById("nextBtn"),
  selectVisibleBtn: document.getElementById("selectVisibleBtn"),
  clearSelectionBtn: document.getElementById("clearSelectionBtn"),
  selectPhysicalBtn: document.getElementById("selectPhysicalBtn"),
  sameTrajectoryModeInput: document.getElementById("sameTrajectoryModeInput"),
  applyBatchBtn: document.getElementById("applyBatchBtn"),
  batchTaskInput: document.getElementById("batchTaskInput"),
  batchSourceInput: document.getElementById("batchSourceInput"),
  selectionLine: document.getElementById("selectionLine"),
  taskShortcutBar: document.getElementById("taskShortcutBar"),
  addTaskShortcutBtn: document.getElementById("addTaskShortcutBtn"),
};

function currentRow() {
  return state.rows.find((row) => row.id === state.currentId) || null;
}

function rowSearchText(row) {
  return [
    row.id,
    row.camera,
    row.task,
    row.trajectory_dir,
    row.frames,
    row.data_source,
    row.quality_label,
    ...(row.registry_tasks || []).map((item) => item.task),
  ]
    .join(" ")
    .toLowerCase();
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function badge(text, kind = "") {
  return `<span class="badge ${kind}">${escapeHtml(text)}</span>`;
}

function formatMb(bytes) {
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

async function loadRows(keepCurrent = true) {
  await saveCurrent();
  const res = await fetch("/api/trajectories");
  if (!res.ok) throw new Error(`Failed to load: ${res.status}`);
  const data = await res.json();
  state.rows = data.rows;
  state.stats = data.stats;
  state.config = data.config;
  if (!keepCurrent || !state.rows.some((row) => row.id === state.currentId)) {
    state.currentId = state.rows[0]?.id || null;
  }
  updateStats();
  renderTaskShortcuts();
  applyFilters();
  renderList();
  renderDetail();
}

function updateStats() {
  const s = state.stats || {};
  els.statsLine.textContent =
    `${s.physical_trajectories ?? 0} physical trajectories, ` +
    `${s.camera_rows ?? 0} camera rows, ` +
    `${s.exportable_rows ?? 0} exportable, ` +
    `${s.dropped_rows ?? 0} dropped, ` +
    `${s.insufficient_info_rows ?? 0} insufficient info, ` +
    `${s.registry_rows ?? 0} registry tasks, ` +
    `${s.physical_without_mp4 ?? 0} missing MP4, ` +
    `${s.h5_open_errors ?? 0} H5 errors`;
}

function applyFilters() {
  const q = els.searchInput.value.trim().toLowerCase();
  const quality = els.qualityFilter.value;
  const status = els.statusFilter.value;
  state.filtered = state.rows.filter((row) => {
    if (q && !rowSearchText(row).includes(q)) return false;
    if (quality && row.quality_label !== quality) return false;
    if (status === "needs_review" && row.annotation_status !== "needs_review") return false;
    if (status === "reviewed" && row.annotation_status !== "reviewed") return false;
    if (status === "missing_video" && !row.is_placeholder) return false;
    if (status === "h5_error" && !row.h5_read_error) return false;
    if (status === "invalid" && row.validation_errors.length === 0) return false;
    if (status === "dropped" && !row.drop) return false;
    if (status === "insufficient_info" && !row.insufficient_info) return false;
    return true;
  });
}

function renderList() {
  const html = state.filtered
    .map((row) => {
      const active = row.id === state.currentId ? "active" : "";
      const rowSelected = isRowSelected(row);
      const selected = rowSelected ? "selected" : "";
      const invalid = row.validation_errors.length ? "invalid" : "";
      const dropped = row.drop ? "dropped" : "";
      const insufficient = row.insufficient_info ? "insufficient" : "";
      const completed =
        row.annotation_status === "reviewed" && row.exportable && !row.drop && !row.insufficient_info
          ? "completed"
          : "";
      const checked = rowSelected ? "checked" : "";
      const badges = [
        badge(row.camera, "camera"),
        badge(row.quality_label, row.quality_label),
        row.registry_tasks?.length ? badge(`${row.registry_tasks.length} tasks`, "registry") : "",
        row.insufficient_info ? badge("not enough info", "insufficient") : "",
        row.drop ? badge("drop", "drop") : "",
        row.annotation_status === "needs_review" ? badge("review", "warning") : badge("reviewed", "successful"),
        row.is_placeholder ? badge("missing video", "error") : "",
        row.h5_read_error ? badge("h5 error", "warning") : "",
      ].join("");
      const titleTasks = Array.isArray(row.selected_tasks) && row.selected_tasks.length ? row.selected_tasks : [row.task];
      const title = titleTasks.filter(Boolean).join(", ") || "(empty task)";
      return `
        <article class="trajectory-item ${active} ${selected} ${completed} ${invalid} ${dropped} ${insufficient}" data-id="${escapeHtml(row.id)}">
          <div class="item-top">
            <input type="checkbox" data-select-id="${escapeHtml(row.id)}" ${checked} />
            <div class="item-title">${escapeHtml(title)}</div>
          </div>
          <div class="item-subtitle">${escapeHtml(row.trajectory_dir)}</div>
          <div class="badges">${badges}</div>
        </article>`;
    })
    .join("");
  els.trajectoryList.innerHTML = html || `<div class="empty-state">No matching rows.</div>`;
  updateSelectionLine();
}

function renderTaskShortcuts() {
  const shortcuts = state.config?.task_shortcuts || [];
  if (!shortcuts.length) {
    els.taskShortcutBar.innerHTML = `<div class="shortcut-empty">No task shortcuts yet.</div>`;
    return;
  }
  const row = currentRow();
  const selectedKeys = new Set(selectedShortcutTasksForRow(row).map((task) => normalizeTaskKey(task)));
  els.taskShortcutBar.innerHTML = shortcuts
    .map(
      (task, index) => {
        const active = selectedKeys.has(normalizeTaskKey(task));
        return `
        <div class="shortcut-chip" title="${escapeHtml(task)}">
          <button type="button" class="shortcut-select ${active ? "active" : ""}" data-task-shortcut="${index}" aria-pressed="${active ? "true" : "false"}">
            <span class="shortcut-check">${active ? "&#10003;" : ""}</span>
            <span class="shortcut-text">${escapeHtml(task)}</span>
          </button>
          <button type="button" data-remove-shortcut="${index}" aria-label="Remove task shortcut">x</button>
        </div>`;
      }
    )
    .join("");
}

function rememberRightScroll() {
  state.rightScrollTop = els.labelForm.scrollTop;
  localStorage.setItem("rightPaneScrollTop", String(state.rightScrollTop));
}

function restoreRightScroll() {
  const target = state.rightScrollTop;
  requestAnimationFrame(() => {
    els.labelForm.scrollTop = Math.min(target, els.labelForm.scrollHeight);
  });
}

function renderDetail() {
  rememberRightScroll();
  const row = currentRow();
  state.dirty = false;
  clearTimeout(state.saveTimer);
  if (!row) {
    els.detailTitle.textContent = "Select a trajectory";
    els.detailSubtitle.textContent = "";
    els.detailBadges.innerHTML = "";
    els.videoGrid.className = "video-grid empty-state";
    els.videoGrid.textContent = "Select a row to preview its cameras.";
    state.renderedVideoPhysicalId = null;
    els.labelForm.querySelectorAll("input, textarea, button").forEach((el) => (el.disabled = true));
    return;
  }
  els.labelForm.querySelectorAll("input, textarea, button").forEach((el) => (el.disabled = false));
  els.detailTitle.textContent = row.task || "(empty task)";
  els.detailSubtitle.textContent = `${row.trajectory_dir} · camera ${row.camera}`;
  els.detailBadges.innerHTML = [
    badge(row.quality_label, row.quality_label),
    row.registry_tasks?.length ? badge(`${row.registry_tasks.length} tasks`, "registry") : "",
    row.insufficient_info ? badge("not enough info", "insufficient") : "",
    row.drop ? badge("drop", "drop") : "",
    badge(row.exportable ? "exportable" : "not exportable", row.exportable ? "successful" : "error"),
    row.h5_read_error ? badge("h5 metadata issue", "warning") : "",
  ].join("");
  if (state.renderedVideoPhysicalId === row.physical_id) {
    updateVideoSelection(row);
  } else {
    renderVideos(row);
  }
  fillForm(row);
  restoreRightScroll();
}

function renderVideos(row) {
  state.syncLeader = null;
  if (!row.videos.length) {
    els.videoGrid.className = "video-grid empty-state";
    els.videoGrid.textContent = "No MP4 video found for this physical trajectory.";
    state.renderedVideoPhysicalId = row.physical_id;
    return;
  }
  els.videoGrid.className = "video-grid";
  els.videoGrid.innerHTML = row.videos
    .map((video) => {
      const primary = video.camera === row.camera ? "primary-camera" : "";
      return `
        <div class="video-card ${primary}" data-camera="${escapeHtml(video.camera)}">
          <div class="video-label">
            <span data-video-title>${escapeHtml(video.camera)}${video.camera === row.camera ? " · export row" : ""}</span>
            <span>${formatMb(video.bytes)}</span>
          </div>
          <video controls preload="metadata" src="${escapeHtml(video.preview_url || video.url)}"></video>
        </div>`;
    })
    .join("");
  state.renderedVideoPhysicalId = row.physical_id;
  installVideoSync();
}

function updateVideoSelection(row) {
  for (const card of els.videoGrid.querySelectorAll(".video-card")) {
    const camera = card.dataset.camera || "";
    const selected = camera === row.camera;
    card.classList.toggle("primary-camera", selected);
    const title = card.querySelector("[data-video-title]");
    if (title) title.textContent = `${camera}${selected ? " · export row" : ""}`;
  }
}

function installVideoSync() {
  const videos = Array.from(els.videoGrid.querySelectorAll("video"));
  const suppressFor = (video, ms = 1500) => {
    video.dataset.syncSuppressUntil = String(performance.now() + ms);
  };
  const isSuppressed = (video) => Number(video.dataset.syncSuppressUntil || 0) > performance.now();
  const clampTime = (video, time) => {
    if (!Number.isFinite(time)) return 0;
    if (Number.isFinite(video.duration) && video.duration > 0) {
      return Math.min(Math.max(time, 0), Math.max(video.duration - 0.05, 0));
    }
    return Math.max(time, 0);
  };
  const setVideoTime = (video, time) => {
    const target = clampTime(video, time);
    if (Math.abs(video.currentTime - target) <= 0.25) return;
    suppressFor(video);
    video.currentTime = target;
  };
  const alignVideo = (source, other, shouldPlay) => {
    const align = () => {
      setVideoTime(other, source.currentTime);
      if (shouldPlay && other.paused) {
        suppressFor(other, 2500);
        other.play().catch(() => {});
      }
    };
    if (other.readyState === 0) {
      other.addEventListener("loadedmetadata", align, { once: true });
    } else {
      align();
    }
  };
  for (const video of videos) {
    video.addEventListener("play", () => {
      if (isSuppressed(video)) return;
      state.syncLeader = video;
      for (const other of videos) {
        if (other !== video) alignVideo(video, other, true);
      }
    });
    video.addEventListener("pause", () => {
      if (isSuppressed(video)) return;
      if (state.syncLeader && state.syncLeader !== video) return;
      for (const other of videos) {
        if (other !== video && !other.paused) {
          suppressFor(other);
          other.pause();
        }
      }
    });
    video.addEventListener("seeking", () => {
      if (isSuppressed(video)) return;
      state.syncLeader = video;
      for (const other of videos) {
        if (other !== video) alignVideo(video, other, false);
      }
    });
    video.addEventListener("ratechange", () => {
      if (isSuppressed(video)) return;
      for (const other of videos) {
        if (other !== video && other.playbackRate !== video.playbackRate) {
          suppressFor(other, 500);
          other.playbackRate = video.playbackRate;
        }
      }
    });
  }
}

function fillForm(row) {
  const selectedTasks = Array.isArray(row.selected_tasks) ? row.selected_tasks : [];
  els.taskInput.value = selectedTasks[0] || row.task || "";
  els.partialSlider.value = row.partial_success;
  els.partialInput.value = row.partial_success;
  els.cameraInput.value = row.camera;
  els.dataSourceInput.value = row.data_source || "";
  els.isRobotInput.checked = Boolean(row.is_robot);
  els.preferenceGroupInput.value = row.preference_group_id || "";
  els.preferenceRankInput.value = row.preference_rank ?? "";
  els.autoPreferenceGroupInput.checked = state.autoPreferenceGroupByTask;
  els.autoFailOtherTasksInput.checked = state.config?.auto_fail_other_shortcuts_on_success !== false;
  els.preferenceGroupInput.readOnly = state.autoPreferenceGroupByTask;
  syncPreferenceGroupFromTask(false);
  els.framesInput.value = row.frames || "";
  els.notesInput.value = row.notes || "";
  els.dropInput.checked = Boolean(row.drop);
  els.insufficientInfoInput.checked = row.required_info_check !== false;
  renderVideoTaskSummary(row);
  renderTaskShortcuts();
  for (const button of els.qualityButtons.querySelectorAll("button")) {
    button.classList.toggle("active", button.dataset.quality === row.quality_label);
  }
  renderValidation(row);
}

function normalizeTaskKey(task) {
  return String(task || "").trim().replace(/\s+/g, " ").toLowerCase();
}

function uniqueTasks(values) {
  const tasks = [];
  const seen = new Set();
  for (const item of values) {
    const task = String(item || "").trim();
    const key = normalizeTaskKey(task);
    if (!task || seen.has(key)) continue;
    tasks.push(task);
    seen.add(key);
  }
  return tasks;
}

function selectedShortcutTasksForRow(row = currentRow()) {
  const selected = uniqueTasks(Array.isArray(row?.selected_tasks) ? row.selected_tasks : []);
  if (selected.length) return selected;

  const fallback = String(els.taskInput?.value || row?.task || "").trim();
  const fallbackKey = normalizeTaskKey(fallback);
  if (!fallbackKey) return [];

  const shortcut = (state.config?.task_shortcuts || []).find((task) => normalizeTaskKey(task) === fallbackKey);
  return shortcut ? [shortcut] : [];
}

function clampPartial(value) {
  const partial = Number(value);
  if (!Number.isFinite(partial)) return 0;
  return Math.max(0, Math.min(1, partial));
}

function qualityForPartial(value) {
  const partial = clampPartial(value);
  if (partial === 1) return "successful";
  if (partial === 0) return "failure";
  return "suboptimal";
}

function setActiveQuality(quality) {
  for (const item of els.qualityButtons.querySelectorAll("button")) {
    item.classList.toggle("active", item.dataset.quality === quality);
  }
}

function setPartialValue(value) {
  const partial = clampPartial(value);
  els.partialInput.value = String(partial);
  els.partialSlider.value = String(partial);
  setActiveQuality(qualityForPartial(partial));
}

function applyQualityChoice(quality) {
  if (quality === "successful") {
    setPartialValue(1);
    return;
  }
  if (quality === "failure") {
    setPartialValue(0);
    return;
  }
  const current = clampPartial(els.partialInput.value);
  setPartialValue(current <= 0 || current >= 1 ? 0.5 : current);
}

function taskPreferenceGroupId(task) {
  const normalized = String(task || "").trim().replace(/\s+/g, " ");
  return normalized ? `task:${normalized}` : "";
}

function syncPreferenceGroupFromTask(mark = false) {
  if (!state.autoPreferenceGroupByTask) return;
  els.preferenceGroupInput.value = taskPreferenceGroupId(els.taskInput.value);
  if (mark) markDirty();
}

function addTaskSummary(map, task, qualityLabel, partialSuccess, source, updatedAt = "", exportKey = "") {
  const key = normalizeTaskKey(task);
  if (!key) return;
  const existing =
    map.get(key) ||
    {
      task,
      quality_label: qualityLabel,
      partial_success: partialSuccess,
      sources: new Set(),
      export_keys: [],
      updated_at: updatedAt,
    };
  existing.task = existing.task || task;
  existing.quality_label = existing.quality_label || qualityLabel;
  existing.partial_success = existing.partial_success ?? partialSuccess;
  if (updatedAt && !existing.updated_at) existing.updated_at = updatedAt;
  if (exportKey && !existing.export_keys.includes(exportKey)) existing.export_keys.push(exportKey);
  existing.sources.add(source);
  map.set(key, existing);
}

function taskSummariesForRow(row) {
  const tasks = new Map();
  const currentTasks =
    Array.isArray(row.selected_tasks) && row.selected_tasks.length ? row.selected_tasks : [row.task];
  for (const task of currentTasks) {
    addTaskSummary(
      tasks,
      task,
      row.quality_label,
      row.partial_success,
      row.drop ? "current drop" : "current"
    );
  }
  for (const item of row.registry_tasks || []) {
    addTaskSummary(
      tasks,
      item.task,
      item.quality_label,
      item.partial_success,
      "exported",
      item.updated_at || "",
      item.export_key || ""
    );
  }
  return Array.from(tasks.values()).map((item) => ({
    ...item,
    sources: Array.from(item.sources),
  }));
}

function formatTaskMeta(item) {
  const parts = [];
  if (item.quality_label) parts.push(item.quality_label);
  if (item.partial_success !== undefined && item.partial_success !== null) {
    parts.push(`partial ${Number(item.partial_success).toFixed(2)}`);
  }
  if (item.updated_at) parts.push(`exported ${item.updated_at.slice(0, 10)}`);
  return parts.join(" · ");
}

function renderVideoTaskSummary(row) {
  const tasks = taskSummariesForRow(row);
  if (!tasks.length) {
    els.registryTaskList.innerHTML = `<div class="shortcut-empty">No tasks on this video yet.</div>`;
    return;
  }
  els.registryTaskList.innerHTML = tasks
    .map(
      (item) => {
        const exportKey = item.export_keys?.[0] || "";
        return `
        <article class="video-task-item" data-export-key="${escapeHtml(exportKey)}">
          <div class="video-task-top">
            <div class="video-task-text" title="${escapeHtml(item.task)}">${escapeHtml(item.task)}</div>
            ${
              exportKey
                ? `<button type="button" class="delete-exported-task" data-delete-export-key="${escapeHtml(exportKey)}" title="Same trajectory mode deletes this task from all cameras in the trajectory" aria-label="Delete exported task">Delete</button>`
                : ""
            }
          </div>
          <div class="video-task-meta">${escapeHtml(formatTaskMeta(item))}</div>
          <div class="video-task-sources">
            ${item.sources.map((source) => `<span class="source-pill">${escapeHtml(source)}</span>`).join("")}
          </div>
        </article>`;
      }
    )
    .join("");
}

function renderVariants(variants) {
  if (!variants.length) {
    els.variantList.innerHTML = `<div class="shortcut-empty">No extra task variants.</div>`;
    return;
  }
  els.variantList.innerHTML = variants
    .map(
      (variant, index) => `
        <article class="variant-card ${variant.drop ? "dropped" : ""}" data-variant-index="${index}" data-variant-id="${escapeHtml(variant.variant_id || `variant_${index + 1}`)}">
          <div class="variant-top">
            <span class="variant-type">${escapeHtml(variant.variant_type || "variant")}</span>
            <button type="button" data-variant-remove="${index}">Remove</button>
          </div>
          <label>
            Variant task
            <textarea rows="3" data-variant-field="task">${escapeHtml(variant.task || "")}</textarea>
          </label>
          <div class="variant-controls">
            <select data-variant-field="quality_label">
              <option value="successful" ${variant.quality_label === "successful" ? "selected" : ""}>successful</option>
              <option value="suboptimal" ${variant.quality_label === "suboptimal" ? "selected" : ""}>suboptimal</option>
              <option value="failure" ${variant.quality_label === "failure" ? "selected" : ""}>failure</option>
            </select>
            <input type="number" min="0" max="1" step="0.05" data-variant-field="partial_success" value="${escapeHtml(variant.partial_success ?? 0)}" />
          </div>
          <div class="variant-actions">
            <label class="checkbox-row">
              <input type="checkbox" data-variant-field="drop" ${variant.drop ? "checked" : ""} />
              Drop variant
            </label>
            <input type="text" data-variant-field="notes" placeholder="variant notes" value="${escapeHtml(variant.notes || "")}" />
          </div>
        </article>`
    )
    .join("");
}

function variantPayloadFromDom() {
  return Array.from(els.variantList.querySelectorAll("[data-variant-index]")).map((card, index) => {
    const field = (name) => card.querySelector(`[data-variant-field="${name}"]`);
    const quality = field("quality_label")?.value || "failure";
    return {
      variant_id: card.dataset.variantId || `variant_${index + 1}`,
      variant_type: card.querySelector(".variant-type")?.textContent || "negative",
      task: field("task")?.value.trim() || "",
      quality_label: quality,
      partial_success: Number(field("partial_success")?.value || 0),
      drop: Boolean(field("drop")?.checked),
      notes: field("notes")?.value || "",
    };
  });
}

function addVariant(variantType) {
  const row = currentRow();
  if (!row) return;
  const variants = variantPayloadFromDom();
  const suffix = `${variantType}_${Date.now().toString(36)}`;
  variants.push({
    variant_id: suffix,
    variant_type: variantType,
    task: variantType === "positive" ? els.taskInput.value.trim() : "",
    quality_label: variantType === "positive" ? "successful" : "failure",
    partial_success: variantType === "positive" ? 1.0 : 0.0,
    drop: false,
    notes: "",
  });
  renderVariants(variants);
  markDirty();
}

function renderValidation(row) {
  const items = [
    ...row.validation_errors.map((text) => ({ text, kind: "error" })),
    ...row.validation_warnings.map((text) => ({ text, kind: "warning" })),
  ];
  els.validationBox.innerHTML = items
    .map((item) => `<div class="validation-item ${item.kind}">${escapeHtml(item.text)}</div>`)
    .join("");
}

function formPayload() {
  const quality = els.qualityButtons.querySelector("button.active")?.dataset.quality || "failure";
  const rank = els.preferenceRankInput.value.trim();
  return {
    task: els.taskInput.value.trim(),
    quality_label: quality,
    partial_success: Number(els.partialInput.value),
    frames: els.framesInput.value,
    data_source: els.dataSourceInput.value.trim(),
    is_robot: els.isRobotInput.checked,
    preference_group_id: els.preferenceGroupInput.value.trim() || null,
    preference_rank: rank ? Number(rank) : null,
    notes: els.notesInput.value,
    primary_camera: els.cameraInput.value,
    reviewed: true,
    drop: els.dropInput.checked,
    required_info_check: els.insufficientInfoInput.checked,
    selected_tasks: selectedShortcutTasksForRow(),
  };
}

function markDirty() {
  if (!state.currentId) return;
  state.dirty = true;
  clearTimeout(state.saveTimer);
  state.saveTimer = setTimeout(() => saveCurrent(), 700);
}

async function saveCurrent() {
  if (!state.dirty || !state.currentId) return;
  clearTimeout(state.saveTimer);
  const id = state.currentId;
  if (state.sameTrajectoryMode) {
    const payload = formPayload();
    delete payload.frames;
    delete payload.primary_camera;
    const targetIds = physicalIdsFor(id);
    const res = await fetch("/api/batch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ids: targetIds, patch: payload }),
    });
    if (!res.ok) throw new Error(`Batch save failed: ${res.status}`);
    const body = await res.json();
    for (const updated of body.rows || []) {
      const index = state.rows.findIndex((row) => row.id === updated.id);
      if (index >= 0) state.rows[index] = updated;
    }
  } else {
    const res = await fetch(`/api/annotations/${encodeURIComponent(id)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(formPayload()),
    });
    if (!res.ok) throw new Error(`Save failed: ${res.status}`);
    const updated = await res.json();
    const index = state.rows.findIndex((row) => row.id === id);
    if (index >= 0) state.rows[index] = updated;
  }
  state.dirty = false;
  applyFilters();
  renderList();
  const latest = currentRow();
  if (latest) {
    renderValidation(latest);
    renderVideoTaskSummary(latest);
    renderTaskShortcuts();
    els.insufficientInfoInput.checked = latest.required_info_check !== false;
  }
  updateStatsAfterLocalSave();
}

async function patchRows(ids, patch) {
  const res = await fetch("/api/batch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids, patch }),
  });
  if (!res.ok) throw new Error(`Batch update failed: ${res.status}`);
  const body = await res.json();
  for (const updated of body.rows || []) {
    const index = state.rows.findIndex((row) => row.id === updated.id);
    if (index >= 0) state.rows[index] = updated;
  }
  applyFilters();
  renderList();
  const latest = currentRow();
  if (latest) {
    renderValidation(latest);
    renderVideoTaskSummary(latest);
    els.dropInput.checked = Boolean(latest.drop);
    els.insufficientInfoInput.checked = latest.required_info_check !== false;
  }
  updateStatsAfterLocalSave();
}

async function applyDropChange() {
  const ids = currentOperationIds();
  const drop = els.dropInput.checked;
  if (ids.length) {
    await saveCurrent();
    await patchRows(ids, { drop, reviewed: true });
    return;
  }
  markDirty();
  await saveCurrent();
}

async function applyRequiredInfoCheckChange() {
  const ids = currentOperationIds();
  const requiredInfoCheck = els.insufficientInfoInput.checked;
  if (ids.length) {
    await saveCurrent();
    await patchRows(ids, { required_info_check: requiredInfoCheck, reviewed: true });
    return;
  }
  markDirty();
  await saveCurrent();
}

function updateStatsAfterLocalSave() {
  if (!state.stats) return;
  state.stats.exportable_rows = state.rows.filter((row) => row.exportable).length;
  state.stats.dropped_rows = state.rows.filter((row) => row.drop).length;
  state.stats.insufficient_info_rows = state.rows.filter((row) => row.insufficient_info).length;
  state.stats.invalid_rows = state.rows.filter((row) => row.validation_errors.length).length;
  state.stats.unlabeled_rows = state.rows.filter((row) => row.annotation_status === "needs_review").length;
  updateStats();
}

async function selectRow(id) {
  if (id === state.currentId) return;
  rememberRightScroll();
  await saveCurrent();
  state.currentId = id;
  renderList();
  renderDetail();
}

function move(delta) {
  if (!state.filtered.length) return;
  const currentIndex = Math.max(0, state.filtered.findIndex((row) => row.id === state.currentId));
  const next = state.filtered[Math.min(state.filtered.length - 1, Math.max(0, currentIndex + delta))];
  if (next) selectRow(next.id).catch(showError);
}

function updateSelectionLine() {
  const mode = state.sameTrajectoryMode ? " · same trajectory mode" : "";
  els.selectionLine.textContent = `${effectiveSelectedIds().length} selected${mode}`;
}

function physicalIdsFor(id) {
  const row = state.rows.find((item) => item.id === id);
  if (!row) return [id];
  return state.rows.filter((item) => item.physical_id === row.physical_id).map((item) => item.id);
}

function isRowSelected(row) {
  if (state.selected.has(row.id)) return true;
  if (!state.sameTrajectoryMode) return false;
  return state.rows.some((item) => item.physical_id === row.physical_id && state.selected.has(item.id));
}

function effectiveSelectedIds() {
  const ids = new Set();
  for (const id of state.selected) {
    for (const targetId of selectionIdsFor(id)) ids.add(targetId);
  }
  return Array.from(ids);
}

function currentOperationIds() {
  if (state.sameTrajectoryMode && state.currentId) return physicalIdsFor(state.currentId);
  return effectiveSelectedIds();
}

function selectionIdsFor(id) {
  return state.sameTrajectoryMode ? physicalIdsFor(id) : [id];
}

function setSelectedFor(id, selected) {
  for (const targetId of selectionIdsFor(id)) {
    if (selected) state.selected.add(targetId);
    else state.selected.delete(targetId);
  }
}

function showError(error) {
  console.error(error);
  els.exportPanel.classList.remove("hidden");
  els.exportPanel.innerHTML = `<strong>Error</strong><pre>${escapeHtml(error.message || error)}</pre>`;
}

async function exportLabels() {
  await saveCurrent();
  const res = await fetch("/api/export", { method: "POST" });
  if (!res.ok) throw new Error(`Export failed: ${res.status}`);
  const data = await res.json();
  els.exportPanel.classList.remove("hidden");
  els.exportPanel.innerHTML = `
    <strong>Export complete</strong>
    <p>${data.stats.exported_rows} manifest rows, ${data.stats.upserted_registry_rows} registry upserts, ${data.stats.removed_registry_rows} removals, ${data.stats.skipped_rows} current rows skipped.</p>
    <p>Registry: <code>${escapeHtml(data.files.registry)}</code></p>
    <p>Manifest: <code>${escapeHtml(data.files.manifest)}</code></p>
    <p>Labels: <code>${escapeHtml(data.files.labels)}</code></p>
    <p>Cutoff: <code>${escapeHtml(data.files.cutoff)}</code></p>
    <pre>${escapeHtml(JSON.stringify(data.invalid_preview, null, 2))}</pre>`;
  await loadRows(true);
}

async function deleteExportedTask(exportKey) {
  if (!exportKey) return;
  await saveCurrent();
  const samePhysical = state.sameTrajectoryMode ? "?same_physical=true" : "";
  const res = await fetch(`/api/export_registry/${encodeURIComponent(exportKey)}${samePhysical}`, { method: "DELETE" });
  if (!res.ok) throw new Error(`Delete exported task failed: ${res.status}`);
  const data = await res.json();
  if (Array.isArray(data.rows)) {
    state.rows = data.rows;
    state.stats = data.stats || state.stats;
    applyFilters();
    renderList();
    renderDetail();
  } else {
    await loadRows(true);
  }
}

async function applyBatch() {
  const ids = effectiveSelectedIds();
  if (!ids.length) return;
  await saveCurrent();
  const patch = {};
  const task = els.batchTaskInput.value.trim();
  const dataSource = els.batchSourceInput.value.trim();
  if (task) {
    patch.task = task;
    if (state.autoPreferenceGroupByTask) patch.preference_group_id = taskPreferenceGroupId(task);
  }
  if (dataSource) patch.data_source = dataSource;
  if (!Object.keys(patch).length) return;
  const res = await fetch("/api/batch", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ids, patch }),
  });
  if (!res.ok) throw new Error(`Batch update failed: ${res.status}`);
  await loadRows(true);
}

async function saveConfigPatch(patch) {
  const res = await fetch("/api/config", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
  if (!res.ok) throw new Error(`Config save failed: ${res.status}`);
  state.config = await res.json();
  els.autoFailOtherTasksInput.checked = state.config?.auto_fail_other_shortcuts_on_success !== false;
  renderTaskShortcuts();
}

async function addCurrentTaskShortcut() {
  const task = els.taskInput.value.trim();
  if (!task) return;
  const existing = state.config?.task_shortcuts || [];
  const next = [task, ...existing.filter((item) => item !== task)].slice(0, 30);
  await saveConfigPatch({ task_shortcuts: next });
}

async function removeTaskShortcut(index) {
  const existing = state.config?.task_shortcuts || [];
  const next = existing.filter((_, itemIndex) => itemIndex !== index);
  await saveConfigPatch({ task_shortcuts: next });
}

function applyTaskShortcut(index) {
  const task = state.config?.task_shortcuts?.[index];
  if (!task) return;
  const row = currentRow();
  const current = selectedShortcutTasksForRow(row);
  const key = normalizeTaskKey(task);
  const isSelected = current.some((item) => normalizeTaskKey(item) === key);
  const next = isSelected ? current.filter((item) => normalizeTaskKey(item) !== key) : [...current, task];
  if (row) row.selected_tasks = next;
  els.taskInput.value = next[0] || "";
  renderTaskShortcuts();
  syncPreferenceGroupFromTask(false);
  if (row) renderVideoTaskSummary(row);
  markDirty();
}

function wireEvents() {
  els.sameTrajectoryModeInput.checked = state.sameTrajectoryMode;
  els.labelForm.addEventListener("scroll", rememberRightScroll);
  els.refreshBtn.addEventListener("click", () => loadRows(true).catch(showError));
  els.exportBtn.addEventListener("click", () => exportLabels().catch(showError));
  els.sameTrajectoryModeInput.addEventListener("change", () => {
    state.sameTrajectoryMode = els.sameTrajectoryModeInput.checked;
    localStorage.setItem("sameTrajectoryMode", String(state.sameTrajectoryMode));
    renderList();
  });
  els.autoPreferenceGroupInput.addEventListener("change", () => {
    state.autoPreferenceGroupByTask = els.autoPreferenceGroupInput.checked;
    localStorage.setItem("autoPreferenceGroupByTask", String(state.autoPreferenceGroupByTask));
    els.preferenceGroupInput.readOnly = state.autoPreferenceGroupByTask;
    if (state.autoPreferenceGroupByTask) syncPreferenceGroupFromTask(true);
  });
  els.autoFailOtherTasksInput.addEventListener("change", () => {
    saveConfigPatch({
      auto_fail_other_shortcuts_on_success: els.autoFailOtherTasksInput.checked,
    }).catch(showError);
  });
  els.searchInput.addEventListener("input", () => {
    applyFilters();
    renderList();
  });
  els.qualityFilter.addEventListener("change", () => {
    applyFilters();
    renderList();
  });
  els.statusFilter.addEventListener("change", () => {
    applyFilters();
    renderList();
  });
  els.trajectoryList.addEventListener("click", (event) => {
    const checkbox = event.target.closest("[data-select-id]");
    if (checkbox) {
      const id = checkbox.dataset.selectId;
      setSelectedFor(id, checkbox.checked);
      renderList();
      return;
    }
    const item = event.target.closest(".trajectory-item");
    if (item) selectRow(item.dataset.id).catch(showError);
  });
  els.qualityButtons.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-quality]");
    if (!button) return;
    applyQualityChoice(button.dataset.quality);
    markDirty();
  });
  for (const input of [
    els.taskInput,
    els.partialInput,
    els.dataSourceInput,
    els.isRobotInput,
    els.preferenceGroupInput,
    els.preferenceRankInput,
    els.notesInput,
  ]) {
    input.addEventListener("input", markDirty);
    input.addEventListener("change", markDirty);
  }
  els.taskInput.addEventListener("input", () => {
    const row = currentRow();
    if (row) row.selected_tasks = [];
    syncPreferenceGroupFromTask(false);
    renderTaskShortcuts();
  });
  els.taskInput.addEventListener("change", () => syncPreferenceGroupFromTask(false));
  els.dropInput.addEventListener("change", () => applyDropChange().catch(showError));
  els.insufficientInfoInput.addEventListener("change", () => applyRequiredInfoCheckChange().catch(showError));
  els.partialSlider.addEventListener("input", () => {
    setPartialValue(els.partialSlider.value);
    markDirty();
  });
  els.partialInput.addEventListener("input", () => {
    setPartialValue(els.partialInput.value);
  });
  els.labelForm.addEventListener("submit", (event) => {
    event.preventDefault();
    state.dirty = true;
    saveCurrent().catch(showError);
  });
  els.prevBtn.addEventListener("click", () => move(-1));
  els.nextBtn.addEventListener("click", () => move(1));
  els.selectVisibleBtn.addEventListener("click", () => {
    for (const row of state.filtered) state.selected.add(row.id);
    renderList();
  });
  els.clearSelectionBtn.addEventListener("click", () => {
    state.selected.clear();
    renderList();
  });
  els.selectPhysicalBtn.addEventListener("click", () => {
    const row = currentRow();
    if (!row) return;
    for (const item of state.rows) {
      if (item.physical_id === row.physical_id) state.selected.add(item.id);
    }
    renderList();
  });
  els.applyBatchBtn.addEventListener("click", () => applyBatch().catch(showError));
  els.addTaskShortcutBtn.addEventListener("click", () => addCurrentTaskShortcut().catch(showError));
  els.addNegativeVariantBtn.addEventListener("click", () => addVariant("negative"));
  els.addPositiveVariantBtn.addEventListener("click", () => addVariant("positive"));
  els.variantList.addEventListener("input", (event) => {
    if (event.target.closest("[data-variant-field]")) markDirty();
  });
  els.variantList.addEventListener("change", (event) => {
    const field = event.target.closest("[data-variant-field]");
    if (!field) return;
    if (field.dataset.variantField === "quality_label") {
      const card = field.closest("[data-variant-index]");
      const partial = card?.querySelector('[data-variant-field="partial_success"]');
      if (partial) {
        if (field.value === "successful") partial.value = "1";
        else if (Number(partial.value) === 1) partial.value = "0";
      }
    }
    markDirty();
  });
  els.variantList.addEventListener("click", (event) => {
    const remove = event.target.closest("[data-variant-remove]");
    if (!remove) return;
    const index = Number(remove.dataset.variantRemove);
    const variants = variantPayloadFromDom().filter((_, itemIndex) => itemIndex !== index);
    renderVariants(variants);
    markDirty();
  });
  els.registryTaskList.addEventListener("click", (event) => {
    const button = event.target.closest("[data-delete-export-key]");
    if (!button) return;
    event.preventDefault();
    event.stopPropagation();
    deleteExportedTask(button.dataset.deleteExportKey).catch(showError);
  });
  els.taskShortcutBar.addEventListener("click", (event) => {
    const remove = event.target.closest("[data-remove-shortcut]");
    if (remove) {
      removeTaskShortcut(Number(remove.dataset.removeShortcut)).catch(showError);
      return;
    }
    const shortcut = event.target.closest("[data-task-shortcut]");
    if (shortcut) applyTaskShortcut(Number(shortcut.dataset.taskShortcut));
  });
  window.addEventListener("beforeunload", () => {
    if (state.dirty) saveCurrent().catch(() => {});
  });
}

wireEvents();
loadRows(false).catch(showError);
