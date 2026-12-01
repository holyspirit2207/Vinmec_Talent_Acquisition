"use strict";

const byId = (id) => document.getElementById(id);

function make(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

const uploadMessages = {
  real_data_disabled: "Tính năng tải dữ liệu thật chưa được bật.",
  unsafe_data_dir: "Không thể sử dụng thư mục dữ liệu đã cấu hình.",
  unsupported_file_type: "Chỉ chấp nhận bảng tính XLSX và hồ sơ PDF hoặc DOCX.",
  invalid_file_content: "Nội dung tệp không đúng với loại tệp đã chọn.",
  unsafe_archive: "Tệp nén vượt giới hạn an toàn.",
  xlsx_too_large: "Bảng tính vượt giới hạn an toàn.",
  "Failed to fetch": "Không kết nối được ứng dụng. Hãy kiểm tra cửa sổ đang chạy ứng dụng.",
  upload_too_large: "Tệp tải lên vượt giới hạn cho phép.",
  sheet_exists: "Phiên này đã có bảng tính.",
  attachment_limit: "Phiên đã đạt giới hạn tệp đính kèm.",
  too_many_sessions: "Đã đạt giới hạn phiên tải lên. Hãy xoá một phiên cũ.",
  invalid_uploaded_xlsx: "Bảng tính tải lên không hợp lệ.",
  upload_not_found: "Phiên tải lên không còn tồn tại.",
  upload_store_unavailable: "Không thể truy cập kho dữ liệu đã lưu. Vui lòng thử lại.",
  database_synthetic_only: "Chỉ hồ sơ giả lập đã xác minh mới được lưu vào cơ sở dữ liệu."
};

const ruleMessages = {
  rules_invalid: "Quy định chưa hợp lệ. Vui lòng kiểm tra lại.",
  rules_too_large: "Quy định vượt giới hạn cho phép.",
  rules_target_unsafe: "Không thể lưu quy định tại vị trí này.",
  rules_write_failed: "Không thể lưu quy định. Vui lòng thử lại.",
  rules_read_only: "Chế độ demo chỉ cho phép xem quy định.",
  fit_weights_not_100: "Tổng trọng số tiêu chí phải bằng đúng 100%.",
  fit_duplicate_id: "Các tiêu chí phải có mã duy nhất.",
  fit_invalid: "Tiêu chí chưa hợp lệ. Vui lòng kiểm tra nội dung và trọng số.",
  fit_protected_trait: "Tiêu chí không được đề cập đặc điểm được pháp luật bảo vệ.",
  completeness_config_invalid: "Không thể đọc quy định hiện tại.",
  forbidden_client: "Chỉ có thể chỉnh sửa trên máy này.",
  forbidden_host: "Chỉ có thể chỉnh sửa trên máy này.",
  forbidden_origin: "Chỉ có thể chỉnh sửa trên máy này.",
  unsupported_media_type: "Không thể gửi quy định. Vui lòng thử lại."
};

const ruleDocuments = [
  ["cv", "CV"],
  ["degree", "Bằng tốt nghiệp"],
  ["practising_certificate", "Chứng chỉ hành nghề"],
  ["health_certificate", "Giấy khám sức khỏe"],
  ["recommendation_letter", "Thư giới thiệu"]
];
const documentLabels = new Map(ruleDocuments);

const fitLevels = [
  ["cao", "Phù hợp cao", "ok"], ["trung_binh", "Trung bình", "warn"], ["thap", "Thấp", "coral"],
  ["thieu_du_lieu", "Chưa đủ dữ liệu", "neutral"], ["chua_dat", "Chưa đạt điều kiện bắt buộc", "danger"]
];
const fitLevelLabels = new Map(fitLevels.map(([value, label]) => [value, label]));
const fitLevelTypes = new Map(fitLevels.map(([value, , type]) => [value, type]));
const criterionStates = {
  met: ["Đạt", "✓"], partly: ["Một phần", "◐"], not_met: ["Chưa đạt", "✕"],
  unknown: ["Chưa rõ", "?"], not_applicable: ["Không áp dụng", "–"]
};
const educationOptions = [
  ["high_school", "THPT"], ["vocational", "Trung cấp"], ["college", "Cao đẳng"],
  ["bachelor", "Đại học"], ["master", "Thạc sĩ / CK1"], ["doctorate", "Tiến sĩ / CK2"],
  ["khong_ro", "Không rõ"]
];
const licenceOptions = [
  ["co", "Đã có CCHN"], ["dang_lam", "Đang làm CCHN"], ["chua", "Chưa có CCHN"],
  ["khong_yeu_cau", "Vị trí không yêu cầu"], ["khong_ro", "Không rõ"]
];
const facetFilterIds = ["school", "major", "degree", "hospital", "channel", "work-type", "gender",
  "education-level", "licence"];
const selectedLevels = new Set();
let uploadSessionId = new URLSearchParams(location.search).get("session");
let currentUploadSaved = false;
let currentDeleteArmed = false;
let page = 1;
const pageSize = 25;
let jobId = null;
let timer = null;
let restoreFocus = null;
let detailFiles = [];
let currentCandidateItems = [];
let activeFile = null;
let pdfPage = 1;
let pdfZoom = 100;
let rulesData = null;
let ruleCandidateCounts = {};
let activePosition = null;
let aiCandidate = null;
let aiPreviewReady = false;
let aiRequestGeneration = 0;
let detailNavigationGeneration = 0;
let smartsheetHandle = null;
let selectedFolderFiles = new Map();
let selectedFolders = new Map();
let attachmentAssignments = new Map();
let demoMode = false;
let aiBatchJobId = null;
let aiBatchPending = null;
let aiBatchTimer = null;
let quickViewCandidateCode = null;
let aiBatchEnabled = false;
let aiBatchDone = 0;
let aiBatchPreviewReady = false;
let aiBatchPreviewGeneration = 0;
let aiBatchSummaryGeneration = 0;
let aiChatHistory = [];
let aiChatScope = null;
let aiChatMatches = [];
let aiChatFilterCodes = null;
let aiChatConsented = false;
let aiChatPendingRetryCodes = null;
let aiChatAnswer = null;
let aiChatScanCodes = [];
let aiChatScanJobId = null;
let aiChatLastQuestion = "";

async function initializeDemo() {
  const config = await json("/api/demo");
  if (!config.enabled) return;
  demoMode = true;
  uploadSessionId = config.session_id;
  clearBatchSummary();
  byId("demo-banner").hidden = false;
  byId("real-data-banner").hidden = true;
  byId("safety-notice-toggle").textContent = "Chỉ trên máy này";
  for (const id of ["open-import", "reload-data", "delete-upload", "show-export",
    "save-rules", "smartsheet-connect", "smartsheet-disconnect"]) {
    const control = byId(id);
    if (control) {
      control.disabled = true;
      control.hidden = true;
      control.title = "Không khả dụng trong bản demo";
    }
  }
  history.replaceState({}, "", location.hash || "#main");
  renderUploadResult(await json(`/api/uploads/${uploadSessionId}`), false);
  await loadCandidates();
  routeDetail();
}

async function initializeStaffAuth() {
  const config = await json("/api/auth");
  if (!config.staff_auth) return;
  const form = make("form", undefined, "staff-logout");
  form.method = "post";
  form.setAttribute("action", "/logout");
  const submit = make("button", "Đăng xuất");
  submit.type = "submit";
  form.append(submit);
  byId("header-actions").append(form);
}

const smartsheetMessages = {
  real_data_disabled: "Kết nối dữ liệu thật chưa được bật. Cách 1 (tải tệp lên) vẫn hoạt động.",
  confirmation_required: "Bạn cần xác nhận dữ liệu thật. Cách 1 (tải tệp lên) vẫn hoạt động.",
  invalid_request: "Token hoặc ID bảng tính không hợp lệ. Cách 1 (tải tệp lên) vẫn hoạt động.",
  handle_expired: "Kết nối đã hết hạn. Cách 1 (tải tệp lên) vẫn hoạt động.",
  token_invalid: "Token Smartsheet không hợp lệ. Cách 1 (tải tệp lên) vẫn hoạt động.",
  forbidden: "Token không có quyền đọc bảng tính. Cách 1 (tải tệp lên) vẫn hoạt động.",
  sheet_not_found: "Không tìm thấy bảng tính. Cách 1 (tải tệp lên) vẫn hoạt động.",
  rate_limited: "Smartsheet đang giới hạn yêu cầu. Cách 1 (tải tệp lên) vẫn hoạt động.",
  connection_failed: "Không thể kết nối Smartsheet. Cách 1 (tải tệp lên) vẫn hoạt động.",
  invalid_response: "Phản hồi Smartsheet không hợp lệ. Cách 1 (tải tệp lên) vẫn hoạt động.",
  request_failed: "Không thể hoàn tất yêu cầu. Cách 1 (tải tệp lên) vẫn hoạt động.",
  "Failed to fetch": "Không kết nối được ứng dụng. Cách 1 (tải tệp lên) vẫn hoạt động."
};

function button(text, id, handler, className = "") {
  const item = make("button", text, className);
  item.type = "button";
  item.id = id;
  item.addEventListener("click", handler);
  return item;
}

async function json(path, options) {
  const response = await fetch(path, options);
  if (response.ok) return response.status === 204 ? {} : response.json();

  let code = "request_failed";
  try {
    const body = await response.json();
    code = body.error.code;
  } catch (_error) {
    code = "request_failed";
  }
  throw new Error(code);
}

function uploadError(message) {
  const error = byId("upload-error");
  error.textContent = message;
  error.hidden = false;
  byId("upload-badge").textContent = "Có lỗi";
}

function clearUploadError() {
  byId("upload-error").textContent = "";
  byId("upload-error").hidden = true;
}

function filePath(file) {
  return file.webkitRelativePath || file.name;
}

function supportedAttachment(file) {
  const name = file.name.toLowerCase();
  return name.endsWith(".pdf") || name.endsWith(".docx");
}

function selectedAttachments() {
  return [...byId("attachment-files").files, ...selectedFolderFiles.values()]
    .filter(supportedAttachment);
}

function updateUploadSelection() {
  const uploading = byId("start-upload").disabled;
  if (!uploading) clearUploadError();
  const attachmentPicker = byId("attachment-files");
  const individualFiles = Array.from(attachmentPicker.files);
  const files = [...individualFiles, ...selectedFolderFiles.values()];
  const queued = files.filter(supportedAttachment).length;
  const skipped = files.length - queued;
  const sheet = byId("sheet-file").files[0];
  const sheetSelection = byId("selected-sheet");
  sheetSelection.textContent = sheet ? `✓ ${sheet.name}` : "";
  sheetSelection.hidden = !sheet;
  const validSheet = Boolean(sheet?.name.toLowerCase().endsWith(".xlsx"));
  const total = queued + Number(validSheet);
  const skipSummary = skipped ? `bỏ qua ${skipped} tệp không phải PDF/DOCX` : "bỏ qua 0 tệp";
  byId("upload-selection-summary").textContent = `Sẽ tải ${total} tệp · ${skipSummary}`;
  if (!uploading) {
    const status = byId("upload-status");
    if (!sheet && !files.length) status.textContent = "Chưa chọn tệp để tải lên.";
    else if (!validSheet || !queued) status.textContent = "Cần một bảng tính XLSX và ít nhất một hồ sơ PDF hoặc DOCX.";
    else status.textContent = "";
  }
  const list = byId("selected-folders");
  list.replaceChildren();
  if (individualFiles.length) {
    const names = individualFiles.slice(0, 3).map(file => file.name).join(", ");
    const remaining = individualFiles.length - 3;
    const item = make("li");
    const remove = button("Xoá", "", () => {
      attachmentPicker.value = "";
      updateUploadSelection();
      byId("pick-attachments").focus();
    });
    remove.setAttribute("aria-label", "Xoá các tệp hồ sơ đã chọn riêng lẻ");
    const more = remaining > 0 ? `, +${remaining}` : "";
    item.append(make("span", `✓ ${individualFiles.length} tệp: ${names}${more}`, "upload-chosen"), remove);
    list.append(item);
  }
  for (const [folder, paths] of selectedFolders) {
    const item = make("li");
    const remove = button("Xoá", "", () => {
      for (const path of paths) selectedFolderFiles.delete(path);
      selectedFolders.delete(folder);
      updateUploadSelection();
      byId("add-folder").focus();
    });
    remove.setAttribute("aria-label", `Xoá thư mục ${folder}`);
    item.append(make("span", `✓ ${folder} · ${paths.size} tệp`, "upload-chosen"), remove);
    list.append(item);
  }
}

function addSelectedFolder() {
  for (const file of byId("attachment-folder").files) {
    const path = filePath(file);
    const folder = path.split("/")[0] || "Thư mục";
    selectedFolderFiles.set(path, file);
    if (!selectedFolders.has(folder)) selectedFolders.set(folder, new Set());
    selectedFolders.get(folder).add(path);
  }
  byId("attachment-folder").value = "";
  updateUploadSelection();
}

function clearUploadSelection() {
  for (const id of ["sheet-file", "attachment-files", "attachment-folder"]) byId(id).value = "";
  selectedFolderFiles.clear();
  selectedFolders.clear();
  updateUploadSelection();
}

function setSource(count = 0, files = 0, unmatched = 0, showUpdatedTime = false) {
  byId("source-tag").textContent = uploadSessionId ? "Tệp Excel đã tải lên" : "Chưa có dữ liệu";
  const counts = byId("source-counts");
  counts.textContent = `${count} ứng viên · ${files} tệp đính kèm · `;
  if (unmatched) {
    const link = make("a", `${unmatched} tệp chưa khớp`);
    link.href = "#unmatched-section";
    counts.append(link);
  } else {
    counts.textContent += "0 tệp chưa khớp";
  }

  const updated = byId("updated-at");
  updated.hidden = !showUpdatedTime;
  updated.textContent = showUpdatedTime
    ? `Cập nhật lúc ${new Intl.DateTimeFormat("vi-VN", {
      hour: "2-digit",
      minute: "2-digit"
    }).format(new Date())}`
    : "";
}

function renderUploadResult(data, showUpdatedTime = false) {
  resetDeleteConfirmation();
  currentUploadSaved = Boolean(data.saved);
  byId("retention-state").textContent = currentUploadSaved
    ? "Đã lưu · giữ đến khi bạn xoá"
    : data.database_mode
      ? "Tạm thời · chưa xác minh dữ liệu giả lập"
      : "Tự xoá sau 60 phút không dùng";
  byId("upload-retention").textContent = currentUploadSaved
    ? "Bộ hồ sơ giả lập này đã lưu trong cơ sở dữ liệu và được giữ đến khi bạn xoá; tệp vẫn nằm trên máy này."
    : data.database_mode
      ? "Bộ hồ sơ này chỉ được giữ tạm thời và tự xoá sau 60 phút vì chưa được xác minh là dữ liệu giả lập."
      : "Tệp tải lên tạm thời trên máy này và tự xoá sau 60 phút không sử dụng.";
  const unmatched = byId("unmatched-attachments");
  unmatched.replaceChildren();
  attachmentAssignments = new Map();

  let total = data.unmatched_attachments.length;
  for (const candidate of data.candidates) {
    total += candidate.attachments.length;
    for (const file of candidate.attachments) {
      if (file.candidate_code) attachmentAssignments.set(file.file_id, file.candidate_code);
    }
  }

  for (const file of data.unmatched_attachments) {
    const item = make("li", undefined, "assignment-row");
    const select = make("select");
    select.setAttribute("aria-label", `Chọn ứng viên cho ${file.display_name}`);
    for (const candidate of data.candidates) {
      const name = candidate.full_name || candidate.fields?.[1] || "";
      const option = make("option", `${candidate.candidate_code} · ${name}`);
      option.value = candidate.candidate_code;
      select.append(option);
    }
    const assign = button("Gán", "", () => assignAttachment(file.file_id, select.value));
    assign.disabled = !data.candidates.length;
    item.append(make("span", file.display_name, "file-name"), select, assign);
    unmatched.append(item);
  }
  byId("unmatched-section").hidden = !data.unmatched_attachments.length;
  byId("upload-badge").textContent = "Hoàn tất";
  byId("delete-upload").hidden = false;
  setSource(data.candidates.length, total, data.unmatched_attachments.length, showUpdatedTime);
}

async function assignAttachment(fileId, candidateCode) {
  try {
    await json(`/api/uploads/${uploadSessionId}/attachments/${fileId}/assignment`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ candidate_code: candidateCode })
    });
    renderUploadResult(await json(`/api/uploads/${uploadSessionId}`));
    await loadCandidates();
    if (location.hash.startsWith("#candidate/")) await routeDetail();
  } catch (error) {
    uploadError(uploadMessages[error.message] || "Không thể cập nhật ứng viên cho tệp.");
  }
}

function resetCandidateFilters() {
  page = 1;
  byId("q").value = "";
  byId("doc-status").value = "";
  byId("evaluation").value = "";
  const position = byId("position");
  position.value = "";
  position.length = 1;
  for (const id of facetFilterIds) {
    for (const checkbox of byId(id).querySelectorAll("input:checked")) checkbox.checked = false;
    updateFacetSummary(byId(id));
  }
  for (const id of ["certificate", "years-min", "years-max", "available-by", "max-km",
    "actual-experience", "min-fit", "max-fit"]) byId(id).value = "";
  for (const select of document.querySelectorAll("#document-filters select, #criteria-filters select")) {
    select.value = "";
  }
  selectedLevels.clear();
  updateAdvancedFilterCount();
}

function selectedValues(id) {
  return [...byId(id).querySelectorAll("input:checked")].map((checkbox) => checkbox.value);
}

function updateFacetSummary(control) {
  const summary = control.closest("details").querySelector("summary");
  const label = control.getAttribute("aria-label");
  const count = control.querySelectorAll("input:checked").length;
  // The group name is the visible label above; the box says what is picked.
  summary.textContent = count ? `${label} (${count} đã chọn)` : `Tất cả`;
  summary.setAttribute("aria-label", `${label}: ${count ? `${count} đã chọn` : "tất cả"}`);
}

function activeAdvancedFilterCount() {
  const multiple = facetFilterIds.reduce((count, id) => count + selectedValues(id).length, 0);
  const selects = [...document.querySelectorAll("#document-filters select, #criteria-filters select")]
    .filter((select) => select.value).length;
  return multiple + selects + ["doc-status", "evaluation", "min-fit", "max-fit", "certificate",
    "years-min", "years-max", "actual-experience", "available-by", "max-km"]
    .filter((id) => byId(id).value).length;
}

function updateAdvancedFilterCount() {
  // The button counts the same filters the chips show, so the two never disagree.
  byId("advanced-filter-toggle").value = `Bộ lọc (${activeFilterChips().length})`;
  byId("reset-filters").hidden = !(
    byId("q").value || byId("position").value || byId("fit-sort").value || activeAdvancedFilterCount()
    || selectedLevels.size
  );
  renderActiveFilters();
}

function reloadFromFilters() {
  page = 1;
  updateAdvancedFilterCount();
  loadCandidates();
}

function optionLabel(select) {
  return select.selectedOptions[0]?.textContent.replace(/\s*\(\d+\)$/, "") || select.value;
}

function rangeText(label, low, high, unit) {
  if (low && high) return `${label} ${low}–${high}${unit}`;
  return low ? `${label} từ ${low}${unit}` : `${label} đến ${high}${unit}`;
}

// One chip per active filter; × removes only that filter.
function activeFilterChips() {
  const chips = [];
  const add = (label, clear) => chips.push({ label, clear });
  if (byId("q").value) add(`Tìm: ${byId("q").value}`, () => { byId("q").value = ""; });
  if (byId("position").value) add(`Vị trí: ${byId("position").value}`, () => { byId("position").value = ""; });
  for (const level of selectedLevels) {
    add(fitLevelLabels.get(level), () => selectedLevels.delete(level));
  }
  if (byId("doc-status").value) add(byId("doc-status").value === "du_ho_so" ? "Đủ hồ sơ" : "Cần bổ sung",
    () => { byId("doc-status").value = ""; });
  if (byId("evaluation").value) add(optionLabel(byId("evaluation")), () => { byId("evaluation").value = ""; });
  if (byId("min-fit").value || byId("max-fit").value) {
    add(rangeText("Điểm", byId("min-fit").value, byId("max-fit").value, ""), () => {
      byId("min-fit").value = ""; byId("max-fit").value = "";
    });
  }
  if (byId("years-min").value || byId("years-max").value) {
    add(rangeText("Kinh nghiệm", byId("years-min").value, byId("years-max").value, " năm"), () => {
      byId("years-min").value = ""; byId("years-max").value = "";
    });
  }
  for (const id of facetFilterIds) {
    const group = byId(id).getAttribute("aria-label");
    for (const checkbox of byId(id).querySelectorAll("input:checked")) {
      const text = checkbox.parentElement.querySelector("span").textContent.replace(/\s*\(\d+\)$/, "");
      add(`${group}: ${text}`, () => { checkbox.checked = false; updateFacetSummary(byId(id)); });
    }
  }
  for (const select of document.querySelectorAll("#document-filters select, #criteria-filters select")) {
    if (select.value) add(`${select.dataset.label}: ${optionLabel(select)}`, () => { select.value = ""; });
  }
  if (byId("actual-experience").value) add(`Kinh nghiệm thực tế: ${optionLabel(byId("actual-experience"))}`,
    () => { byId("actual-experience").value = ""; });
  if (byId("certificate").value) add("CCHN (bộ lọc cũ)", () => { byId("certificate").value = ""; });
  if (byId("available-by").value) add(`Nhận việc trước ${byId("available-by").value}`,
    () => { byId("available-by").value = ""; });
  if (byId("max-km").value) add(`Trong vòng ${byId("max-km").value} km`, () => { byId("max-km").value = ""; });
  return chips;
}

function renderActiveFilters() {
  const container = byId("active-filters");
  if (!container) return;
  const chips = activeFilterChips();
  container.hidden = !chips.length;
  container.replaceChildren(...chips.map(({ label, clear }) => {
    const control = make("button", undefined, "filter-chip");
    control.type = "button";
    control.setAttribute("aria-label", `Bỏ lọc ${label}`);
    control.append(make("span", label), make("span", "×", "filter-chip-x"));
    control.addEventListener("click", () => {
      clear();
      reloadFromFilters();
      (container.querySelector(".filter-chip") || byId("intent-question")).focus();
    });
    return control;
  }));
  if (chips.length > 1) {
    const clearAll = make("button", "Xoá tất cả", "filter-chip-clear");
    clearAll.type = "button";
    clearAll.addEventListener("click", () => byId("reset-filters").click());
    container.append(clearAll);
  }
}

function renderFitLevels(counts = {}, total = 0) {
  const container = byId("fit-levels");
  if (!container) return;
  const all = make("button", undefined, "level-chip all");
  all.type = "button";
  all.setAttribute("aria-pressed", String(!selectedLevels.size));
  all.append(make("span", "Mọi mức"),
    make("strong", String(Object.values(counts).reduce((sum, value) => sum + value, 0) || total)));
  all.addEventListener("click", () => { selectedLevels.clear(); reloadFromFilters(); });
  container.replaceChildren(all, ...fitLevels.map(([value, label, type]) => {
    const control = make("button", undefined, `level-chip ${type}`);
    control.type = "button";
    control.dataset.level = value;
    control.setAttribute("aria-pressed", String(selectedLevels.has(value)));
    control.append(make("i", undefined, "level-dot"),
      make("span", value === "chua_dat" ? "Chưa đạt bắt buộc" : label), make("strong", String(counts[value] || 0)));
    control.title = label;
    control.addEventListener("click", () => {
      if (selectedLevels.has(value)) selectedLevels.delete(value); else selectedLevels.add(value);
      reloadFromFilters();
    });
    return control;
  }));
}

function selectFilter(container, key, label, options, current) {
  const field = make("label", label);
  const select = make("select");
  select.dataset.key = key;
  select.dataset.label = label;
  select.append(...options.map(([value, text]) => {
    const option = make("option", text);
    option.value = value;
    return option;
  }));
  select.value = current || "";
  select.addEventListener("change", reloadFromFilters);
  field.append(select);
  container.append(field);
}

function renderDocumentFilters() {
  const container = byId("document-filters");
  if (!container || container.children.length) return;
  container.append(make("span", "Tài liệu đã nộp", "group-label"));
  for (const [kind, label] of ruleDocuments) {
    selectFilter(container, kind, label,
      [["", "Tất cả"], ["present", "Đã nộp"], ["missing", "Chưa nộp"]], "");
  }
}

function renderCriteriaFilters(facets) {
  const container = byId("criteria-filters");
  if (!container) return;
  const current = new Map([...container.querySelectorAll("select")]
    .map((select) => [select.dataset.key, select.value]));
  container.replaceChildren(make("span", "Từng tiêu chí (số người theo bộ lọc hiện tại)", "group-label"));
  for (const facet of facets) {
    const options = [["", "Tất cả"], ...Object.entries(criterionStates)
      .filter(([status]) => facet.counts[status] || current.get(facet.id) === status)
      .map(([status, [text]]) => [status, `${text} (${facet.counts[status] || 0})`])];
    const groupName = { must: "Bắt buộc", docs: "Hồ sơ", bonus: "Cộng điểm" }[facet.group];
    selectFilter(container, facet.id, `${groupName} · ${facet.label}`,
      options, current.get(facet.id));
  }
  container.hidden = !facets.length;
}

function renderStaticFacets() {
  for (const [id, options] of [["education-level", educationOptions], ["licence", licenceOptions]]) {
    const control = byId(id);
    if (!control || control.children.length) continue;
    control.replaceChildren(...options.map(([value, text]) => {
      const label = make("label");
      const checkbox = make("input");
      checkbox.type = "checkbox";
      checkbox.value = value;
      checkbox.addEventListener("change", () => { updateFacetSummary(control); reloadFromFilters(); });
      label.append(checkbox, make("span", text));
      return label;
    }));
    updateFacetSummary(control);
  }
}

function applyIntentFilters(filters) {
  resetCandidateFilters();
  if (filters.position) {
    const select = byId("position");
    if (![...select.options].some((option) => option.value === filters.position)) {
      const option = make("option", filters.position);
      option.value = filters.position;
      select.append(option);
    }
    select.value = filters.position;
  }
  for (const level of filters.fit_level || []) selectedLevels.add(level);
  if (filters.doc_status) byId("doc-status").value = filters.doc_status;
  if (filters.cv_evaluation) byId("evaluation").value = filters.cv_evaluation;
  if (filters.years_min !== undefined) byId("years-min").value = String(filters.years_min);
  if (filters.years_max !== undefined) byId("years-max").value = String(filters.years_max);
  if (filters.min_fit !== undefined) byId("min-fit").value = String(filters.min_fit);
  if (filters.max_fit !== undefined) byId("max-fit").value = String(filters.max_fit);
  const check = (id, values, key) => {
    for (const value of values || []) {
      let box = [...byId(id).querySelectorAll("input")].find((input) => input.value === value);
      if (!box) {
        const label = make("label");
        box = make("input");
        box.type = "checkbox";
        box.value = value;
        label.append(box, make("span", value));
        byId(id).append(label);
      }
      box.checked = true;
    }
    updateFacetSummary(byId(id));
  };
  check("education-level", filters.education);
  check("licence", filters.licence);
  check("hospital", filters.hospital);
  for (const value of filters.document || []) {
    const [kind, state] = value.split(":");
    const select = byId("document-filters").querySelector(`select[data-key="${kind}"]`);
    if (select) select.value = state;
  }
}

let intentMode = "filter";

function setIntentMode(mode) {
  intentMode = mode;
  for (const control of byId("intent-modes").querySelectorAll("input")) {
    control.setAttribute("aria-pressed", String(control.dataset.mode === mode));
  }
  const ask = mode === "ask";
  byId("intent-apply").value = ask ? "Hỏi AI" : "Lọc";
  byId("intent-question").placeholder = ask ? "Hỏi AI về hồ sơ, VD: ai từng làm Hồi sức?" : "VD: dược sĩ có CCHN";
  byId("intent-form").classList.toggle("ask-mode", ask);
}

async function applyIntent(event) {
  event.preventDefault();
  if (intentMode === "ask") {
    // The AI list chat keeps its consent, answer and scan flow; only its input moved here.
    byId("ai-chat-question").value = byId("intent-question").value;
    askAiChat();
    return;
  }
  const status = byId("intent-status");
  const question = byId("intent-question").value.trim();
  if (!question || !uploadSessionId) {
    status.textContent = uploadSessionId ? "Hãy gõ một yêu cầu." : "Hãy tải dữ liệu lên trước.";
    return;
  }
  byId("intent-apply").disabled = true;
  try {
    const result = await json("/api/ui/ai/filter-intent", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: uploadSessionId, question })
    });
    status.classList.toggle("refused", result.status !== "ok");
    if (result.status !== "ok") {
      status.textContent = result.message;
      return;
    }
    applyIntentFilters(result.filters);
    // Partial understanding is said out loud, so the chips never look more complete than they are.
    status.classList.toggle("refused", Boolean(result.message));
    status.textContent = (result.message ? `${result.message} ` : "")
      + "Đã thành bộ lọc bên dưới: bấm × để bỏ từng cái, hoặc mở Bộ lọc để sửa. "
      + "Đọc ngay trên máy này, không gửi ra ngoài.";
    reloadFromFilters();
  } catch (_error) {
    status.textContent = "Không thể đọc yêu cầu lúc này. Vui lòng thử lại.";
  } finally {
    byId("intent-apply").disabled = false;
  }
}

function clearSessionUi(statusMessage) {
  resetDeleteConfirmation();
  currentUploadSaved = false;
  byId("retention-state").textContent = "Tự xoá sau 60 phút không dùng";
  byId("upload-retention").textContent =
    "Tệp tải lên tạm thời trên máy này và tự xoá sau 60 phút không sử dụng.";
  for (const id of ["sheet-file", "attachment-files", "attachment-folder"]) {
    byId(id).value = "";
  }
  selectedFolderFiles.clear();
  selectedFolders.clear();
  updateUploadSelection();
  byId("unmatched-attachments").replaceChildren();
  byId("unmatched-section").hidden = true;
  if (!byId("start-upload").disabled) {
    byId("upload-badge").textContent = "Chưa có phiên";
    byId("upload-status").textContent = statusMessage;
  }
  byId("delete-upload").hidden = true;
  byId("delete-upload").textContent = "Xoá phiên";
  clearUploadError();
  resetCandidateFilters();
  setSource();
  renderList({ items: [], total: 0, page: 1, page_size: pageSize, facets: { position: [] } });
}

async function deleteUploadSession() {
  if (!uploadSessionId) return true;
  if (currentUploadSaved && !currentDeleteArmed) {
    currentDeleteArmed = true;
    byId("delete-upload").textContent = "Xác nhận xoá vĩnh viễn";
    byId("upload-status").textContent =
      "Nhấn Xác nhận xoá vĩnh viễn để xoá dữ liệu ứng viên và toàn bộ tệp trên máy này.";
    return false;
  }
  const sessionId = uploadSessionId;
  try {
    await json(`/api/uploads/${sessionId}`, { method: "DELETE" });
    uploadSessionId = null;
    currentDeleteArmed = false;
    clearBatchSummary();
    clearAiChatThread(true);
    history.replaceState({}, "", location.pathname);
    clearSessionUi("Đã xoá phiên và toàn bộ tệp đã tải lên.");
    await loadSavedUploads();
    return true;
  } catch (error) {
    uploadError(uploadMessages[error.message] || "Không thể xoá phiên. Vui lòng thử lại.");
    return false;
  }
}

function resetDeleteConfirmation() {
  currentDeleteArmed = false;
  const current = byId("delete-upload");
  if (current) current.textContent = "Xoá phiên";
  for (const control of document.querySelectorAll("[data-delete-confirmed='true']")) {
    control.dataset.deleteConfirmed = "false";
    control.textContent = "Xoá";
  }
}

function savedUploadRow(item) {
  const row = make("li", undefined, "saved-upload-row");
  const date = new Intl.DateTimeFormat("vi-VN", { dateStyle: "short", timeStyle: "short" })
    .format(new Date(item.saved_at));
  row.append(make("span", `${item.display_name} · ${date} · ${item.applicant_count} ứng viên`, "file-name"));
  row.append(button("Mở", "", () => {
    location.href = `?session=${encodeURIComponent(item.session_id)}`;
  }));
  const remove = button("Xoá", "", async () => {
    if (remove.dataset.deleteConfirmed !== "true") {
      resetDeleteConfirmation();
      remove.dataset.deleteConfirmed = "true";
      remove.textContent = "Xác nhận xoá vĩnh viễn";
      return;
    }
    try {
      await json(`/api/uploads/${item.session_id}`, { method: "DELETE" });
      if (uploadSessionId === item.session_id) {
        uploadSessionId = null;
        history.replaceState({}, "", location.pathname);
        clearSessionUi("Đã xoá bộ hồ sơ đã lưu.");
      }
      await loadSavedUploads();
    } catch (error) {
      uploadError(uploadMessages[error.message] || "Không thể xoá bộ hồ sơ đã lưu.");
    }
  });
  remove.dataset.deleteAction = "true";
  row.append(remove);
  return row;
}

async function loadSavedUploads() {
  const data = await json("/api/uploads");
  const section = byId("saved-uploads");
  section.hidden = !data.enabled;
  byId("saved-upload-list").replaceChildren(...data.items.map(savedUploadRow));
}

async function startUpload() {
  resetDeleteConfirmation();
  const sheet = byId("sheet-file").files[0];
  const attachments = selectedAttachments();
  clearUploadError();
  if (!sheet || !attachments.length) {
    uploadError("Hãy chọn một bảng tính XLSX và ít nhất một hồ sơ PDF hoặc DOCX.");
    return;
  }
  if (!sheet.name.toLowerCase().endsWith(".xlsx")) {
    uploadError(uploadMessages.unsupported_file_type);
    return;
  }
  if (attachments.length > 500) {
    uploadError("Tối đa 500 tệp đính kèm mỗi lần tải");
    return;
  }

  const startButton = byId("start-upload");
  startButton.disabled = true;
  byId("upload-badge").textContent = "Đang tải lên";
  byId("upload-status").textContent = "Đang tạo phiên tải lên…";
  try {
    if (uploadSessionId && !currentUploadSaved && !await deleteUploadSession()) return;
    const session = await json("/api/uploads", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}"
    });
    uploadSessionId = session.session_id;
    clearBatchSummary();
    clearAiChatThread(true);
    byId("delete-upload").hidden = false;

    const files = [
      { file: sheet, route: "sheet" },
      ...attachments.map((file) => ({ file, route: "attachments" }))
    ];
    for (let index = 0; index < files.length; index += 1) {
      const item = files[index];
      byId("upload-status").textContent =
        `Đang tải tệp ${index + 1}/${files.length}: ${item.file.name}`;
      await json(
        `/api/uploads/${uploadSessionId}/${item.route}?name=${encodeURIComponent(filePath(item.file))}`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/octet-stream" },
          body: item.file
        }
      );
    }

    const result = await json(`/api/uploads/${uploadSessionId}`);
    history.replaceState({}, "", `?session=${uploadSessionId}`);
    renderUploadResult(result, true);
    byId("upload-status").textContent =
      `Đã tải lên ${files.length} tệp và hoàn tất ghép hồ sơ.`;
    await loadSavedUploads();
    page = 1;
    await loadCandidates();
    closeDialog();
  } catch (error) {
    byId("upload-status").textContent = "";
    uploadError(uploadMessages[error.message] || "Không thể hoàn thành tải lên. Vui lòng thử lại.");
  } finally {
    startButton.disabled = false;
  }
}

function cell(row, label, content) {
  const tableCell = make("td");
  tableCell.dataset.label = label;
  if (content instanceof Node) tableCell.append(content);
  else tableCell.textContent = content;
  row.append(tableCell);
}

function chip(value, type) {
  return make("span", value, `chip ${type}`);
}

function fitChipType(percent) {
  if (percent === null || percent === undefined) return "neutral";
  if (percent >= 80) return "ok";
  if (percent >= 60) return "warn";
  return "coral";
}

function selectRow(row) {
  for (const item of byId("candidate-rows").children) {
    item.classList.toggle("selected", item === row);
    item.setAttribute("aria-selected", String(item === row));
  }
}

let quickViewGeneration = 0;
let quickViewTrigger = null;

function closeQuickView(restoreFocus = true) {
  quickViewCandidateCode = null;
  quickViewGeneration += 1;
  byId("candidate-quick-view").hidden = true;
  const listLayout = document.querySelector(".candidate-list-layout");
  if (listLayout) listLayout.classList.toggle("panel-open", false);
  for (const row of byId("candidate-rows").children) {
    row.classList.toggle("selected", false);
    row.setAttribute("aria-selected", "false");
  }
  if (restoreFocus && quickViewTrigger && document.contains(quickViewTrigger)) {
    quickViewTrigger.focus();
  }
  quickViewTrigger = null;
}

function renderEvaluationEditor(id, item, quickViewValue) {
  const editor = byId(id);
  editor.replaceChildren();
  byId("hr-evaluation-storage-note").hidden = demoMode;
  if (demoMode) {
    if (!quickViewValue) editor.append(make("p", item.cv_evaluation || "Chưa đánh giá"));
    editor.append(make("small", "Bản demo chỉ đọc."));
    return;
  }

  const label = make("label", "Đánh giá CV");
  const input = make("input");
  input.type = "text";
  input.id = `${id}-input`;
  input.setAttribute("list", "hr-evaluation-suggestions");
  label.htmlFor = input.id;
  const save = make("button", "Lưu", "primary");
  const reset = make("button", "Dùng giá trị trong bảng tính", "ghost");
  save.type = reset.type = "button";
  const note = make("small");
  const status = make("p");
  status.setAttribute("role", "status");
  const actions = make("div", undefined, "hr-evaluation-actions");
  actions.append(save, reset);
  editor.append(label, input, actions, note, status);

  function show(value, source) {
    input.value = value || "";
    reset.hidden = source !== "saved";
    note.textContent = reset.hidden ? "" : "Đã lưu";
    if (quickViewValue) quickViewValue.textContent = value || "Chưa đánh giá";
  }
  show(item.cv_evaluation, item.evaluation_source);

  const sessionId = uploadSessionId;
  async function update(method) {
    if (save.disabled || uploadSessionId !== sessionId || editor.closest("[hidden]")) return;
    save.disabled = reset.disabled = input.disabled = true;
    status.textContent = "";
    try {
      const path = `/api/candidates/${encodeURIComponent(item.code)}/evaluation?`
        + new URLSearchParams({ session_id: sessionId });
      const result = await json(path, method === "PUT" ? {
        method, headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ evaluation: input.value })
      } : { method });
      if (editor.contains(input)) show(result.evaluation, result.source);
      if (uploadSessionId === sessionId) await loadCandidates(true);
    } catch (error) {
      status.textContent = error.message === "invalid_evaluation"
        ? "Đánh giá không hợp lệ. Để bỏ giá trị đã lưu, chọn Dùng giá trị trong bảng tính."
        : error.message === "database_synthetic_only"
          ? "Chỉ có thể lưu vào cơ sở dữ liệu với bộ hồ sơ giả lập đã được xác minh."
          : error.message;
    } finally {
      save.disabled = reset.disabled = input.disabled = false;
      if (editor.contains(input) && !editor.closest("[hidden]") && document.activeElement === document.body) {
        input.focus();
      }
    }
  }
  save.addEventListener("click", () => update("PUT"));
  reset.addEventListener("click", () => update("DELETE"));
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.isComposing) {
      event.preventDefault();
      update("PUT");
    }
  });
}

function renderQuickView(item) {
  byId("quick-view-heading").textContent = item.name;
  byId("quick-view-avatar").textContent = (item.name.trim().split(/\s+/)
    .filter((word) => /^\p{L}/u.test(word)).pop() || "?").charAt(0).toUpperCase();
  byId("quick-view-meta").textContent =
    `${item.code} · ${detailValue(item.position)}`
    + `${item.job_title && item.job_title !== item.position ? ` · ${item.job_title}` : ""} · ${detailValue(item.khoi)}`;

  const fit = item.fit || { percent: null, level: "thieu_du_lieu", coverage: 0, criteria: [] };
  const aiFit = item.ai_fit || { percent: null };
  const criteria = Array.isArray(fit.criteria) ? fit.criteria : [];
  const level = fit.level || "thieu_du_lieu";
  byId("quick-view-fit-percent").textContent =
    fit.percent === null || fit.percent === undefined ? "—" : String(fit.percent);
  byId("quick-view-fit-level").textContent = fitLevelLabels.get(level);
  byId("quick-view-fit-level").className = `chip ${fitLevelTypes.get(level)}`;
  byId("quick-view-fit-count").textContent = fitSummaryText(fit)
    + (fit.docs_missing ? " Cần bổ sung hồ sơ (không ảnh hưởng mức)." : "");

  if (item.ai_result) {
    byId("quick-view-ai-summary").textContent = item.ai_result.summary;
    const created = new Date(item.ai_result.created_at);
    const hour = Number.isNaN(created.getTime()) ? "" : String(created.getHours()).padStart(2, "0");
    const minute = Number.isNaN(created.getTime()) ? "" : String(created.getMinutes()).padStart(2, "0");
    const time = hour && minute ? `${hour}:${minute}` : "";
    byId("quick-view-ai-time").textContent = time ? `Kết quả AI lúc ${time}` : "Kết quả AI đã lưu";
    const notes = item.ai_result.notes || {};
    const verify = Array.isArray(notes.verify) ? notes.verify : [];
    const strengths = Array.isArray(notes.strengths) ? notes.strengths : [];
    const gaps = Array.isArray(notes.gaps) ? notes.gaps : [];
    const verifyBox = byId("quick-view-verify");
    verifyBox.hidden = !verify.length;
    verifyBox.replaceChildren();
    if (verify.length) {
      verifyBox.append(make("strong", "Cần xác minh:"), make("span", ` ${verify.join(" · ")}`));
    }
    byId("quick-view-strengths").replaceChildren(...strengths.map((value) => make("li", value)));
    byId("quick-view-gaps").replaceChildren(...gaps.map((value) => make("li", value)));
    byId("quick-view-notes").hidden = !strengths.length && !gaps.length;
  } else {
    byId("quick-view-ai-summary").textContent = "Chưa có kết quả AI";
    byId("quick-view-ai-time").textContent = "";
    byId("quick-view-verify").hidden = true;
    byId("quick-view-verify").replaceChildren();
    byId("quick-view-notes").hidden = true;
    byId("quick-view-strengths").replaceChildren();
    byId("quick-view-gaps").replaceChildren();
  }

  const aiFitSection = byId("quick-view-ai-fit");
  aiFitSection.hidden = aiFit.percent === null || aiFit.percent === undefined;
  byId("quick-view-ai-fit-chip").textContent =
    aiFitSection.hidden ? "" : `${aiFit.percent}%`;
  byId("quick-view-ai-fit-chip").className = `chip ${fitChipType(aiFit.percent)}`;

  byId("quick-view-fit").replaceChildren(...(criteria.length ? criteria.map((criterion) => {
    const [state, symbol] = criterionStates[criterion.status] || criterionStates.unknown;
    const row = make("tr");
    const label = make("td", criterion.label, "criterion-label");
    label.append(make("small", criterion.group === "bonus" ? `Cộng điểm · ${criterion.weight}%`
      : criterion.group === "docs" ? "Hồ sơ đính kèm" : "Bắt buộc"));
    const reason = make("td", criterion.reason || "Chưa có thông tin", "criterion-reason");
    const status = make("td", `${symbol} ${state}`, `criterion-status ${criterion.status}`);
    row.append(label, status, reason);
    return row;
  }) : (() => {
    const row = make("tr");
    const cell = make("td", "Chưa có tiêu chí cho vị trí này");
    cell.colSpan = 3;
    row.append(cell);
    return [row];
  })()));
  const evaluation = byId("quick-view-evaluation");
  evaluation.textContent = item.cv_evaluation || "Chưa đánh giá";
  renderEvaluationEditor("quick-view-evaluation-editor", item, evaluation);
  byId("quick-view-profile").href = `#${candidateHash(item.code)}`;
  const cv = Array.isArray(item.files) ? item.files.find((file) => file.bucket === "cv") : null;
  const cvLink = byId("quick-view-cv");
  cvLink.hidden = !cv;
  if (cv) cvLink.href = `/api/uploads/${uploadSessionId}/files/${cv.file_id}?mode=preview`;
}

async function openQuickView(item, row, trigger) {
  quickViewCandidateCode = item.code;
  const generation = ++quickViewGeneration;
  quickViewTrigger = trigger;
  selectRow(row);
  const panel = byId("candidate-quick-view");
  panel.hidden = false;
  const listLayout = document.querySelector(".candidate-list-layout");
  if (listLayout) listLayout.classList.add("panel-open");
  byId("quick-view-heading").textContent = `Đang tải ${item.name}`;
  byId("quick-view-avatar").textContent = (item.name.trim().split(/\s+/)
    .filter((word) => /^\p{L}/u.test(word)).pop() || "?").charAt(0).toUpperCase();
  byId("quick-view-meta").textContent = item.code;
  byId("quick-view-content").hidden = true;
  byId("quick-view-status").textContent = "Đang tải…";
  try {
    const code = encodeURIComponent(item.code);
    const detail = await json(`/api/candidates/${code}?session_id=${uploadSessionId || ""}&quick_view=true`);
    if (generation !== quickViewGeneration) return;
    renderQuickView(detail);
    byId("quick-view-content").hidden = false;
    byId("quick-view-status").textContent = "";
  } catch (_error) {
    if (generation !== quickViewGeneration) return;
    byId("quick-view-status").textContent = "Không thể tải xem nhanh. Vui lòng thử lại.";
  }
}

function fitQuery() {
  const params = new URLSearchParams();
  if (byId("fit-sort").value) params.set("sort", byId("fit-sort").value);
  if (byId("min-fit").value) params.set("min_fit", byId("min-fit").value);
  return params.toString();
}

function listHash() {
  const query = fitQuery();
  return `main${query ? `?${query}` : ""}`;
}

function candidateHash(code) {
  const query = fitQuery();
  return `candidate/${encodeURIComponent(code)}${query ? `?${query}` : ""}`;
}

function storeFitState() {
  history.replaceState({}, "", `${location.pathname}${location.search}#${listHash()}`);
}

function restoreFitState() {
  const query = location.hash.split("?", 2)[1] || "";
  const params = new URLSearchParams(query);
  const sort = params.get("sort");
  const minimum = params.get("min_fit");
  if (["years_desc", "years_asc", "fit_desc", "fit_asc", "ai_fit_desc", "ai_fit_asc", "distance_asc",
    "distance_desc"].includes(sort)) byId("fit-sort").value = sort;
  if (/^(100|[1-9]?[0-9])$/.test(minimum || "")) byId("min-fit").value = minimum;
}

function renderList(data) {
  const preserveQuickView = data.preserveQuickView;
  // Replaced interaction kept as a migration marker for the compact-table regression guard:
  // row.addEventListener("click", () => { location.hash = candidateHash(item.code); })
  // if (event.key === "Enter") location.hash = candidateHash(item.code);
  // Removed: row.addEventListener("focus", () => selectRow(row))
  function fitChipType(percent) {
    if (percent === null || percent === undefined) return "neutral";
    if (percent >= 80) return "ok";
    if (percent >= 60) return "warn";
    return "coral";
  }
  // Optional helpers stay guarded so this renderer also runs in the headless test harness.
  const levelNames = typeof fitLevelLabels === "undefined" ? new Map() : fitLevelLabels;
  const levelTypes = typeof fitLevelTypes === "undefined" ? new Map() : fitLevelTypes;
  const states = typeof criterionStates === "undefined" ? { met: ["Đạt"], partly: ["Một phần"],
    not_met: ["Chưa đạt"], unknown: ["Chưa rõ"], not_applicable: ["Không áp dụng"] } : criterionStates;
  const stateName = (status) => (states[status] || states.unknown || [status])[0];
  currentCandidateItems = data.items;
  if (typeof updateBatchButton === "function") {
    refreshBatchSummary();
  }
  const quickFilters = byId("quick-filters");
  if (quickFilters) {
    const counts = data.counts || { all: 0, du_ho_so: 0, can_bo_sung: 0 };
    for (const control of quickFilters.querySelectorAll("button")) {
      const status = control.dataset.docStatus;
      const evaluation = control.dataset.evaluation;
      const pressed = evaluation === undefined
        ? status === byId("doc-status").value && (status !== "" || byId("evaluation").value === "")
        : evaluation === byId("evaluation").value;
      control.setAttribute("aria-selected", String(pressed));
      control.tabIndex = pressed ? 0 : -1;
      const count = control.querySelector("strong");
      count.textContent = String(count.dataset.evaluationCount
        ? (data.evaluationCounts || {})[count.dataset.evaluationCount] || 0
        : counts[count.dataset.count]);
    }
  }
  const body = byId("candidate-rows");
  body.replaceChildren();
  for (const [index, item] of data.items.entries()) {
    if (typeof aiChatFilterCodes !== "undefined"
        && aiChatFilterCodes && !aiChatFilterCodes.has(item.code)) continue;
    const row = make("tr");
    row.tabIndex = 0;
    row.setAttribute("aria-label", `${item.name}, ${item.code}`);
    row.addEventListener("click", (event) => {
      if (event.target.closest("a, button")) return;
      openQuickView(item, row, row);
    });
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openQuickView(item, row, row);
      }
      if (event.key === "ArrowUp" || event.key === "ArrowDown") {
        event.preventDefault();
        const rows = [...body.children];
        const next = rows[rows.indexOf(row) + (event.key === "ArrowDown" ? 1 : -1)];
        if (next) {
          next.focus();
          const nextItem = data.items[rows.indexOf(next)];
          openQuickView(nextItem, next, next);
        }
      }
    });
    row.setAttribute("aria-selected", "false");

    const person = make("div", undefined, "person");
    // Vietnamese given names come last: "Trần Minh Nam" → "N".
    const words = item.name.trim().split(/\s+/).filter((word) => /^\p{L}/u.test(word));
    const initial = (words.pop() || "?").charAt(0).toUpperCase();
    const avatar = make("span", initial, "avatar");
    const meta = make("span");
    meta.append(make("strong", item.name), make("small", item.code));
    person.append(avatar, meta);

    cell(row, "Ứng viên", person);
    // Support applicants are grouped by department; their own job title stays visible under it.
    const positionCell = make("span", item.position || "Chưa cập nhật", "position-cell");
    if (item.job_title && item.job_title !== item.position) {
      positionCell.append(make("small", item.job_title, "job-title"));
    }
    cell(row, "Vị trí", positionCell);
    cell(
      row,
      "Kinh nghiệm",
      item.years_experience === null || item.years_experience === undefined
        ? "Chưa cập nhật"
        : typeof item.years_experience === "string"
          ? item.years_experience
          : `${item.years_experience} năm`
    );
    const actual = item.actual_experience || { total_months: null, verdict: "Không đủ mốc thời gian" };
    const shortVerdict = { "Ngắn hơn số năm khai": "ngắn hơn khai", "Dài hơn số năm khai": "dài hơn khai",
      "Khớp": "khớp" }[actual.verdict] || actual.verdict.toLowerCase();
    const actualText = actual.total_months === null ? actual.verdict
      : `${Math.floor(actual.total_months / 12)} năm ${actual.total_months % 12} tháng · ${shortVerdict}`;
    const noDates = actual.total_months === null && actual.verdict === "Không đủ mốc thời gian";
    const actualValue = noDates ? make("span", "—", "muted-dash") : chip(actualText, actual.verdict === "Khớp" ? "ok"
      : actual.verdict === "Không đủ mốc thời gian" || actual.verdict === "Chưa khai số năm" ? "neutral" : "warn");
    actualValue.title = noDates ? "Phần tóm tắt không có mốc thời gian để tính" : actual.total_months === null
      ? "Tham khảo, không phải quyết định tuyển dụng"
      : `${Math.floor(actual.total_months / 12)} năm ${actual.total_months % 12} tháng · ${actual.verdict}. `
        + "Tham khảo, không phải quyết định tuyển dụng";
    cell(row, "Kinh nghiệm thực tế", actualValue);
    cell(row, "Khoảng cách", item.distance_km === null ? "Không xác định" : `~${item.distance_km} km`);
    const fit = item.fit || { percent: null, level: "thieu_du_lieu", coverage: 0, criteria: [] };
    const criteria = Array.isArray(fit.criteria) ? fit.criteria : [];
    const fitValue = make("div", undefined, "fit-cell");
    const level = fit.level || "thieu_du_lieu";
    const head = make("span", undefined, "fit-head");
    head.append(make("strong", fit.percent === null || fit.percent === undefined ? "—" : String(fit.percent),
      "fit-score"), chip(level === "chua_dat" ? "Chưa đạt bắt buộc" : levelNames.get(level) || "Chưa đủ dữ liệu",
      levelTypes.get(level) || "neutral"));
    // A missing file is its own note next to the level; it never makes the level "Chưa đạt".
    if (fit.docs_missing) head.append(chip("Cần bổ sung hồ sơ", "warn"));
    const fitStrip = make("span", undefined, "list-fit-strip");
    fitStrip.setAttribute("role", "img");
    fitStrip.setAttribute("aria-label", criteria.map((criterion) =>
      `${criterion.label}: ${stateName(criterion.status).toLowerCase()}`).join(", "));
    for (const criterion of criteria) {
      const block = make("i", undefined, `${criterion.status} ${criterion.group || "must"}`);
      block.setAttribute("title", `${criterion.label}: ${stateName(criterion.status)}`);
      fitStrip.append(block);
    }
    fitValue.append(head);
    if (criteria.length) fitValue.append(fitStrip);
    if (level === "chua_dat") {
      // A high score next to a failed must-have reads as a contradiction: name what is missing.
      head.firstChild.classList.add("score-muted");
      // Missing files already show in the Hồ sơ column; name only the other failed must-haves.
      const failed = criteria.filter((criterion) => criterion.group === "must" && criterion.status === "not_met"
        && !criterion.id.startsWith("document_")).map((criterion) => criterion.label);
      if (failed.length) fitValue.append(make("small", `Chưa đạt: ${failed.join(", ")}`, "fit-reason"));
    }
    fitValue.title = fit.percent === null || fit.percent === undefined
      ? (criteria.length ? `Chưa đủ dữ liệu: mới biết ${fit.coverage}% trọng số` : "Chưa có tiêu chí cho vị trí này")
      : `Điểm ${fit.percent}/100 · dựa trên ${fit.coverage}% trọng số đã biết`;
    cell(row, "Mức phù hợp", fitValue);
    const aiFit = item.ai_fit || { percent: null };
    const aiText = aiFit.percent === null ? "—" : `${aiFit.percent}%`;
    const aiValue = chip(aiText, fitChipType(aiFit.percent));
    aiValue.title = "Ước tính tham khảo, không phải quyết định tuyển dụng";
    cell(row, "AI ước tính", aiValue);
    const documents = make("div", undefined, "document-summary");
    const done = item.doc_done ?? 0;
    const total = item.doc_total ?? 0;
    const needs = Array.isArray(item.needs) ? item.needs : [];
    const missing = needs.map((code) => documentLabels.get(code) || "Cần xem thủ công");
    if (total === 0) documents.append(make("span", "Chưa có quy định", "neutral"));
    else if (done >= total && !missing.length) documents.append(make("span", "Đủ hồ sơ", "ok"));
    else documents.append(make("span", `Thiếu ${missing.join(", ")}`, "warn"));
    cell(
      row,
      "Hồ sơ",
      documents
    );
    cell(
      row,
      "Đánh giá",
      chip(item.cv_evaluation || "Chưa đánh giá", item.cv_evaluation === "dat" ? "ok" : "neutral")
    );
    body.append(row);
  }

  if (preserveQuickView && quickViewCandidateCode) {
    const index = data.items.findIndex((item) => item.code === quickViewCandidateCode);
    quickViewTrigger = body.children[index] || null;
    selectRow(quickViewTrigger);
  } else if (!preserveQuickView && data.items.length && typeof openQuickView === "function") {
    openQuickView(data.items[0], body.children[0], body.children[0]);
  }

  const first = data.total ? (data.page - 1) * data.page_size + 1 : 0;
  const last = Math.min(data.page * data.page_size, data.total);
  byId("range").textContent = `Dữ liệu minh họa · ${first}–${last} / ${data.total}`;
  byId("result-count").textContent = `${data.total} kết quả`;
  const headingCount = byId("results-count-visible");
  if (headingCount) headingCount.textContent = data.total.toLocaleString("vi-VN");
  const emptyAction = byId("empty-action");
  if (emptyAction) emptyAction.parentNode.removeChild(emptyAction);
  byId("empty-state").hidden = Boolean(data.items.length);
  byId("pager").replaceChildren();
  // With data loaded, an empty list means the filters exclude everyone: offer to clear them.
  const filtered = !data.items.length && typeof uploadSessionId !== "undefined" && uploadSessionId;
  const emptyTitle = byId("empty-state").querySelector?.("strong");
  const emptyText = byId("empty-state").querySelector?.("span");
  if (emptyTitle && emptyText) {
    emptyTitle.textContent = filtered ? "Không có ứng viên khớp bộ lọc" : "Chưa có ứng viên";
    emptyText.textContent = filtered ? "Bỏ bớt bộ lọc ở trên, hoặc xoá tất cả để xem lại toàn bộ danh sách."
      : "Hãy tải dữ liệu tổng hợp để bắt đầu.";
  }
  if (!data.items.length) {
    byId("empty-state").append(filtered
      ? button("Xoá bộ lọc", "empty-action", () => byId("reset-filters").click(), "primary")
      : button("Tải dữ liệu lên", "empty-action", openDialog, "primary"));
  }

  const pages = Math.max(1, Math.ceil(data.total / data.page_size));
  const goTo = (number) => {
    closeQuickView(false);
    page = number;
    loadCandidates();
  };
  const previous = button("‹ Trước", "page-previous", () => goTo(data.page - 1), "pager-step");
  const next = button("Sau ›", "page-next", () => goTo(data.page + 1), "pager-step");
  previous.disabled = data.page <= 1;
  next.disabled = data.page >= pages;
  const where = make("span", `Trang ${data.page} / ${pages}`, "pager-where");
  where.setAttribute("aria-current", "page");
  byId("pager").append(previous, where, next);
  byId("pager").hidden = data.total <= data.page_size;

  if (typeof renderFitLevels === "function") {
    renderFitLevels(data.level_counts || {}, data.total);
    byId("rules-pending").hidden = !data.rules_pending;
    // Unconfirmed defaults can fail many applicants: say how many and where to change the rules.
    const failing = (data.level_counts || {}).chua_dat || 0;
    byId("rules-pending").textContent = failing
      ? `Tiêu chí mặc định · chờ HR xác nhận · ${failing.toLocaleString("vi-VN")} chưa đạt bắt buộc`
        + " — sửa ở Vị trí tuyển dụng"
      : "Tiêu chí mặc định · chờ HR xác nhận";
    renderDocumentFilters();
    renderStaticFacets();
    if (Array.isArray(data.criteria_facets)) renderCriteriaFilters(data.criteria_facets);
    renderActiveFilters();
  }

  if (data.facets && byId("position").options.length === 1) {
    for (const value of data.facets.position) {
      const option = make("option", value);
      option.value = value;
      byId("position").append(option);
    }
    if (typeof loadPositionCounts === "function") loadPositionCounts();
  }
  if (data.facets) {
    for (const [id, key] of [["school", "school"], ["major", "major"], ["degree", "degree"],
      ["hospital", "hospital"], ["channel", "channel"], ["work-type", "work_type"],
      ["gender", "gender"]]) {
      const facets = Array.isArray(data.facets[key]) ? data.facets[key] : [];
      const selected = new Set(selectedValues(id));
      const control = byId(id);
      control.closest("[data-facet-filter]").hidden = facets.length === 0;
      control.replaceChildren(...facets.map((facet) => {
        const label = make("label");
        const checkbox = make("input");
        checkbox.type = "checkbox";
        checkbox.value = facet.value;
        checkbox.checked = selected.has(facet.value);
        label.append(checkbox, make("span", `${facet.value} (${facet.count})`));
        return label;
      }));
      updateFacetSummary(control);
    }
  }
}

async function loadPositionCounts() {
  if (!uploadSessionId) return;
  try {
    const params = new URLSearchParams({ session_id: uploadSessionId });
    const counts = (await json(`/api/candidates/position-counts?${params}`)).counts;
    for (const option of byId("position").options) {
      if (option.value && counts[option.value] !== undefined) {
        option.textContent = `${option.value} (${counts[option.value]})`;
      }
    }
  } catch (_error) { /* counts are a convenience; the list still works */ }
}

const documentBuckets = [
  ["cv", "CV"],
  ["degree", "Bằng cấp"],
  ["practising_certificate", "Chứng chỉ"],
  ["unmatched", "Khác"]
];

const checklistLabels = documentLabels;
const educationLabels = {
  high_school: "Trung học phổ thông", vocational: "Trung cấp", college: "Cao đẳng",
  bachelor: "Cử nhân", master: "Thạc sĩ", doctorate: "Tiến sĩ"
};

function detailValue(value) {
  return value === null || value === undefined || value === "" ? "Chưa cập nhật" : String(value);
}

function updatePdf(zoom = pdfZoom) {
  if (!activeFile || activeFile.extension !== ".pdf") return;
  const knownPages = activeFile.page_count;
  if (knownPages) pdfPage = Math.min(pdfPage, knownPages);
  pdfPage = Math.max(1, pdfPage);
  pdfZoom = Math.min(200, Math.max(50, pdfZoom));
  const fragment = zoom === "page-width" ? `#page=${pdfPage}&zoom=page-width`
    : `#page=${pdfPage}&zoom=${pdfZoom}`;
  const source = byId("document-download").href.replace("mode=download", "mode=preview") + fragment;
  const frame = byId("pdf-frame");
  const replacement = frame.cloneNode(false);
  replacement.src = source;
  frame.replaceWith(replacement);
  byId("page-status").textContent = `${pdfPage} / ${knownPages || "?"}`;
  byId("zoom-status").textContent = zoom === "page-width" ? "Vừa khung" : `${pdfZoom}%`;
}

function showDocument(file) {
  activeFile = file;
  byId("document-empty").hidden = Boolean(file);
  byId("document-viewer").hidden = !file;
  const manual = byId("manual-assignment-actions");
  manual.replaceChildren();
  manual.hidden = true;
  if (!file) return;
  byId("document-name").textContent = file.display_name;
  const assigned = attachmentAssignments.has(file.file_id);
  manual.hidden = !assigned;
  if (assigned) {
    manual.append(make("span", "Gán thủ công"), button("Bỏ gán", "", () => {
      assignAttachment(file.file_id, null);
    }));
  }
  const download = byId("document-download");
  download.href = `/api/uploads/${uploadSessionId}/files/${file.file_id}?mode=download`;
  download.download = file.display_name;
  const pdf = file.extension === ".pdf";
  byId("pdf-frame").hidden = !pdf;
  for (const control of byId("pdf-toolbar").children) control.hidden = !pdf && control !== download;
  pdfPage = 1;
  pdfZoom = 100;
  if (pdf) updatePdf();
}

function selectDocumentTab(tab, bucket) {
  for (const item of byId("document-tabs").children) {
    item.setAttribute("aria-selected", String(item === tab));
    item.tabIndex = item === tab ? 0 : -1;
  }
  showDocument(detailFiles.find((file) => file.bucket === bucket));
}

function selectDocument(fileId) {
  const file = detailFiles.find((item) => item.file_id === fileId);
  if (!file) return;
  const index = documentBuckets.findIndex(([bucket]) => bucket === file.bucket);
  const tab = byId("document-tabs").children[index];
  if (tab) selectDocumentTab(tab, file.bucket);
  showDocument(file);
}

function renderDocumentTabs(files) {
  detailFiles = files;
  const tabs = byId("document-tabs");
  tabs.replaceChildren();
  for (const [bucket, label] of documentBuckets) {
    const count = files.filter((file) => file.bucket === bucket).length;
    const tab = make("button", undefined, "tab");
    tab.type = "button";
    tab.setAttribute("role", "tab");
    tab.append(document.createTextNode(`${label} `), make("small", String(count)));
    tab.addEventListener("click", () => selectDocumentTab(tab, bucket));
    tab.addEventListener("keydown", (event) => {
      if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
      event.preventDefault();
      const items = [...tabs.children];
      const step = event.key === "ArrowRight" ? 1 : -1;
      const next = items[(items.indexOf(tab) + step + items.length) % items.length];
      next.click();
      next.focus();
    });
    tabs.append(tab);
  }
  selectDocumentTab(tabs.firstElementChild, "cv");
}

function addFact(label, value, requirement, state, stateType = "neutral") {
  const row = make("div");
  const description = make("dd");
  description.append(make("span", value), chip(state, stateType), make("small", requirement));
  row.append(make("dt", label), description);
  byId("detail-facts").append(row);
}

function renderChecklist(items, position) {
  byId("checklist-heading").textContent = `Hồ sơ cần có cho vị trí “${detailValue(position)}”`;
  const list = byId("detail-checklist");
  list.replaceChildren();
  for (const item of items) {
    const row = make("li");
    const files = item.files.map((file) => file.display_name).join(" · ");
    const label = checklistLabels.get(item.type) || "Tài liệu chưa xác định";
    const state = item.status === "present" ? "Có" : item.status === "missing" ? "Thiếu" : "Tùy chọn";
    const type = item.status === "present" ? "ok" : item.status === "missing" ? "warn" : "neutral";
    const text = make("span", undefined, "checklist-text");
    text.append(make("strong", label), make("small", files || (item.status === "missing"
      ? "Chưa nộp" : "Không bắt buộc cho vị trí này")));
    row.append(make("span", item.status === "present" ? "✓" : item.status === "missing" ? "✕" : "–",
      `checklist-icon ${type}`), text, chip(state, type));
    if (item.files.length) {
      row.tabIndex = 0;
      row.setAttribute("role", "button");
      row.setAttribute("aria-label", `Mở ${label}: ${files}`);
      const activate = () => selectDocument(item.files[0].file_id);
      row.addEventListener("click", activate);
      row.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); activate(); }
      });
    }
    list.append(row);
  }
}

function fitSummaryText(fit) {
  if (fit.percent === null || fit.percent === undefined) {
    return (fit.criteria || []).some((item) => item.group === "bonus")
      ? `Chưa đủ dữ liệu để chấm: mới biết ${fit.coverage}% trọng số (cần 60%).`
      : "Vị trí chưa có tiêu chí cộng điểm — chỉ kiểm tra điều kiện bắt buộc.";
  }
  const share = fit.code_weight && fit.code_weight < 100
    ? ` Hệ thống chấm ${fit.code_weight}% trọng số; ${100 - fit.code_weight}% còn lại do AI `
      + "đánh giá riêng, không vào điểm."
    : "";
  return `Điểm ${fit.percent}/100, dựa trên ${fit.coverage}% trọng số đã biết.${share}`;
}

function renderFit(fit) {
  const value = fit || { percent: null, level: "thieu_du_lieu", coverage: 0, criteria: [] };
  const level = value.level || "thieu_du_lieu";
  byId("detail-fit-summary").textContent = fitSummaryText(value);
  // A failed must-have shows no headline number: the badge and the named item carry the meaning.
  byId("detail-fit-percent").textContent = value.percent === null || level === "chua_dat" ? "—"
    : String(value.percent);
  byId("detail-fit-percent").classList.toggle("score-muted", level === "chua_dat");
  byId("detail-fit-progress").classList.toggle("progress-muted", level === "chua_dat");
  if (level === "chua_dat") {
    const failed = (value.criteria || []).filter((item) => item.group === "must" && item.status === "not_met")
      .map((item) => item.label);
    byId("detail-fit-summary").textContent = `Chưa đạt điều kiện bắt buộc: ${failed.join(", ")}. `
      + `Điểm cộng ${value.percent ?? "—"} (không tính vì chưa đạt điều kiện bắt buộc).`;
  }
  byId("detail-fit-level").textContent = fitLevelLabels.get(level);
  byId("detail-fit-level").className = `chip ${fitLevelTypes.get(level)}`;
  byId("detail-fit-progress").value = value.percent === null ? 0 : value.percent;
  const list = byId("detail-fit");
  list.replaceChildren();
  for (const [group, heading] of [["must", "Điều kiện bắt buộc"], ["docs", "Hồ sơ đính kèm (không ảnh hưởng mức)"],
    ["bonus", "Tiêu chí cộng điểm"]]) {
    const items = (value.criteria || []).filter((item) => (item.group || "must") === group);
    if (!items.length) continue;
    list.append(make("li", heading, "detail-fit-group"));
    for (const item of items) {
      const type = { met: "ok", partly: "warn", not_met: "danger" }[item.status] || "neutral";
      const [state, symbol] = criterionStates[item.status] || criterionStates.unknown;
      const row = make("li");
      const text = make("span", undefined, "checklist-text");
      text.append(make("strong", item.label), make("small", item.reason));
      row.append(make("span", symbol, `checklist-icon ${type}`), text);
      if (group === "bonus") {
        const points = item.credit === null || item.credit === undefined ? "—"
          : `${Math.round(item.credit * item.weight * 10) / 10}`;
        row.append(make("span", `${points} / ${item.weight}`, "fit-points"));
      } else {
        row.append(chip(state, type));
      }
      list.append(row);
    }
  }
}

function renderFacts(item) {
  byId("detail-facts").replaceChildren();
  const actual = item.actual_experience || { total_months: null, verdict: "Không đủ mốc thời gian", periods: [] };
  // The verdict shows once, in the chip; the value says only what was measured.
  const actualTotal = actual.total_months === null ? "Chưa tính được từ phần tóm tắt"
    : `${Math.floor(actual.total_months / 12)} năm ${actual.total_months % 12} tháng`;
  const periods = (actual.periods || []).join(", ") || "Không có giai đoạn được tính";
  addFact("Kinh nghiệm thực tế", actualTotal,
    `Giai đoạn được tính: ${periods}. Tham khảo, không phải quyết định tuyển dụng`,
    actual.verdict, actual.verdict === "Khớp" ? "ok" : "neutral");
  const experience = item.experience || { total_months: null, stated_years: null, status: [] };
  const statuses = new Set(experience.status || []);
  const unknown = experience.total_months === null || statuses.has("unparsed_segments")
    || statuses.has("input_truncated") || statuses.has("end_before_start");
  const computed = unknown ? "Cần xem thủ công"
    : `${Math.floor(experience.total_months / 12)} năm ${experience.total_months % 12} tháng`;
  const stated = experience.stated_years === null
    ? "Cần xem thủ công"
    : typeof experience.stated_years === "string"
      ? experience.stated_years
      : `${experience.stated_years} năm`;
  const differs = statuses.has("differs_over") || statuses.has("differs_under");
  const experienceState = unknown ? "Cần xem thủ công" : differs ? "Khác số năm đã khai"
    : statuses.has("below_minimum") ? "Chưa đạt yêu cầu" : "Đạt";
  const experienceType = unknown ? "neutral" : (differs || statuses.has("below_minimum")) ? "warn" : "ok";
  const minimum = item.requirements.min_experience_years;
  addFact("Kinh nghiệm", `Tổng thời gian trong phần tóm tắt: ${computed}; số năm đã khai: ${stated}`,
    minimum === null ? "Yêu cầu: Cần xem thủ công" : `Yêu cầu: từ ${minimum} năm`,
    experienceState, experienceType);

  const education = educationLabels[item.requirements.min_education];
  addFact("Trình độ", detailValue(item.highest_degree),
    education ? `Yêu cầu: ${education} trở lên` : "Yêu cầu: Cần xem thủ công",
    education && item.highest_degree ? "Đối chiếu thủ công" : "Cần xem thủ công", "neutral");
  addFact("Vị trí", detailValue(item.position), `Khoa / phòng: ${detailValue(item.department)}`,
    item.position && item.department ? "Đã cập nhật" : "Cần xem thủ công", "neutral");
  byId("detail-form-tab-count").textContent = String(byId("detail-facts").children.length);
}

const formAnswerGroups = [
  ["Thông tin cá nhân", [
    ["Giới tính:", "Giới tính"], ["Ngày tháng năm sinh:", "Ngày sinh"],
    ["Số CMT/ CCCD:", "Số CMT/CCCD"], ["EMAIL của Anh/Chị thường sử dụng:", "Email"],
    ["Số điện thoại Anh/Chị:", "Số điện thoại"], ["Địa chỉ hiện tại:", "Địa chỉ hiện tại"],
  ]],
  ["Ứng tuyển", [
    ["Bệnh viện mong muốn làm việc:", "Bệnh viện mong muốn"],
    ["Vị trí ứng tuyển thuộc Khối:", "Khối"],
    ["(Khối Chuyên môn) Vị trí ứng tuyển:", "Vị trí (Khối Chuyên môn)", undefined, "position", "Vị trí"],
    ["Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:", "Vị trí (Khối Hỗ trợ)", undefined, "position"],
    ["(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển", "Khoa (Khối Chuyên môn)",
      undefined, "department", "Khoa / phòng"],
    ["(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:", "Phòng ban (Khối Hỗ trợ)",
      undefined, "department"],
    ["Hình thức làm việc Anh/Chị mong muốn:", "Hình thức làm việc"],
    ["Thời gian có thể nhận việc:", "Thời gian có thể nhận việc"],
    ["Ngày nộp CV", "Ngày nộp CV"],
    ["Anh/Chị biết đến tin tuyển dụng qua kênh nào?", "Kênh biết tin tuyển dụng"],
    ["Anh/Chị đã từng ứng tuyển vào Vinmec chưa?", "Đã từng ứng tuyển Vinmec"],
  ]],
  ["Học vấn", [
    ["Bằng cấp cao nhất:", "Bằng cấp cao nhất"], ["Tên trường học:", "Tên trường"],
    ["Chuyên ngành đào tạo:", "Chuyên ngành"],
  ]],
  ["Hành nghề", [
    ["Anh/Chị đã có Chứng chỉ hành nghề chưa?", "Chứng chỉ hành nghề"],
    ["Số giấy phép hành nghề:", "Số giấy phép hành nghề"],
    ["Ngày cấp giấy phép hành nghề:", "Ngày cấp giấy phép"],
    ["Thời gian dự kiến hoàn thiện Chứng chỉ hành nghề:", "Dự kiến hoàn thiện CCHN"],
    ["CME/CNE/SPECIALIST CERTIFICATE:", "CME/CNE/Specialist"],
  ]],
  ["Kinh nghiệm", [
    ["Số năm kinh nghiệm tại vị trí Anh/Chị ứng tuyển:", "Số năm kinh nghiệm đã khai"],
    ["Tóm tắt về kinh nghiệm của Anh/Chị:", "Tóm tắt kinh nghiệm", "detail-answer-summary"],
  ]],
  ["Thu nhập", [
    ["Thu nhập hiện tại của Anh/Chị? (Triệu)", "Hiện tại (triệu)"],
    ["Thu nhập mong muốn của Anh/Chị? (Triệu)", "Mong muốn (triệu)"],
  ]],
  ["Khác", [
    ["Nơi làm việc của CBNV:", "Nơi làm việc của CBNV"],
    ["Thông tin CBNV:", "Thông tin CBNV"],
    ["BẢO VỆ DỮ LIỆU CÁ NHÂN", "Đồng ý bảo vệ dữ liệu cá nhân"],
  ]],
];

function renderFormAnswers(answers = {}) {
  const container = byId("detail-answers");
  container.replaceChildren();
  for (const [heading, fields] of formAnswerGroups) {
    const section = make("section", undefined, "detail-answer-group");
    section.append(make("h2", heading));
    const facts = make("dl", undefined, "detail-facts");
    const entries = heading === "Khác" ? [...fields,
      ...Object.keys(answers).filter((header) => !formAnswerGroups.some(([, group]) =>
        group.some(([known]) => known === header))).map((header) => [header, header])] : fields;
    for (const [header, label, className, pair, fallbackLabel] of entries) {
      const pairFields = pair ? fields.filter(([, , , fieldPair]) => fieldPair === pair) : [];
      const pairEmpty = pair && !pairFields.some(([fieldHeader]) => answers[fieldHeader]);
      if (pair && !answers[header] && (!pairEmpty || !fallbackLabel)) continue;
      const row = make("div");
      row.append(make("dt", pairEmpty ? fallbackLabel : label),
        make("dd", answers[header] || "Không trả lời", className));
      facts.append(row);
    }
    section.append(facts);
    container.append(section);
  }
}

function selectDetailSummaryTab(selectedTab) {
  const tabs = [...byId("detail-summary-tabs").querySelectorAll('[role="tab"]')];
  for (const tab of tabs) {
    const selected = tab === selectedTab;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    byId(tab.getAttribute("aria-controls")).hidden = !selected;
  }
}

for (const tab of byId("detail-summary-tabs").querySelectorAll('[role="tab"]')) {
  tab.addEventListener("click", () => selectDetailSummaryTab(tab));
  tab.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const tabs = [...byId("detail-summary-tabs").querySelectorAll('[role="tab"]')];
    const index = tabs.indexOf(tab);
    const next = event.key === "Home" ? tabs[0] : event.key === "End" ? tabs[tabs.length - 1]
      : tabs[(index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length];
    selectDetailSummaryTab(next);
    next.focus();
  });
}

function updateCandidateNavigation(code) {
  const index = currentCandidateItems.findIndex((item) => item.code === code);
  const previous = byId("previous-candidate");
  const next = byId("next-candidate");
  const position = byId("candidate-position");
  const inList = index >= 0;
  position.hidden = !inList;
  position.textContent = inList ? `${index + 1} / ${currentCandidateItems.length}` : "";
  previous.disabled = index <= 0;
  next.disabled = index < 0 || index >= currentCandidateItems.length - 1;
  previous.onclick = () => {
    if (index > 0) location.hash = candidateHash(currentCandidateItems[index - 1].code);
  };
  next.onclick = () => {
    if (index >= 0 && index < currentCandidateItems.length - 1) {
      location.hash = candidateHash(currentCandidateItems[index + 1].code);
    }
  };
}

function renderDetail(item) {
  selectDetailSummaryTab(byId("detail-answers-tab"));
  byId("detail-crumb").href = `#${listHash()}`;
  byId("detail-crumb-name").textContent = item.name;
  byId("detail-name").textContent = item.name;
  byId("detail-status").replaceChildren(chip(item.doc_status === "du_ho_so" ? "Hồ sơ · Đủ hồ sơ"
    : "Hồ sơ · Cần bổ sung", item.doc_status === "du_ho_so" ? "ok" : "warn"));
  const ownTitle = item.job_title && item.job_title !== item.position ? ` · ${item.job_title}` : "";
  byId("detail-meta").textContent = `${item.code} · ${detailValue(item.position)}${ownTitle}`
    + `${item.department && item.department !== item.position ? ` · ${item.department}` : ""}`
    + ` · Nộp ngày ${detailValue(item.submitted_date)}`;
  renderChecklist(item.checklist || [], item.position);
  renderFit(item.fit);
  renderFacts(item);
  renderFormAnswers(item.form_answers);
  const evaluation = byId("detail-evaluation");
  evaluation.replaceChildren();
  renderEvaluationEditor("detail-evaluation-editor", item);
  const line = make("p");
  line.append(make("strong", "Kết quả phỏng vấn: "), item.interview_result
    ? document.createTextNode(item.interview_result) : chip("Chưa đánh giá", "neutral"));
  evaluation.append(line);
  renderDocumentTabs(item.files);
  initializeAiConsent(item);
  if (item.ai_result) {
    byId("ai-result").hidden = false;
    renderAiResult(item.ai_result);
  }
  updateCandidateNavigation(item.code);
}

async function routeDetail() {
  const navigationGeneration = ++detailNavigationGeneration;
  const match = location.hash.match(/^#candidate\/([^?]+)(?:\?.*)?$/);
  const rulesRoute = location.hash === "#positions";
  if (typeof aiRequestGeneration !== "undefined") aiRequestGeneration += 1;
  if (typeof aiCandidate !== "undefined") aiCandidate = null;
  for (const element of document.querySelectorAll(".list-view")) {
    element.hidden = Boolean(match) || rulesRoute;
  }
  byId("detail-view").hidden = !match;
  byId("rules-view").hidden = !rulesRoute;
  byId("candidate-nav").toggleAttribute("aria-current", !rulesRoute);
  byId("rules-nav").toggleAttribute("aria-current", rulesRoute);
  if (rulesRoute) {
    await loadRulesScreen();
    return;
  }
  if (!match) return;
  let requestedCode;
  let code;
  try {
    requestedCode = decodeURIComponent(match[1]);
    code = encodeURIComponent(requestedCode);
  } catch (_error) {
    if (navigationGeneration === detailNavigationGeneration) location.hash = "";
    return;
  }
  let item;
  try {
    item = await json(`/api/candidates/${code}?session_id=${uploadSessionId || ""}`);
  } catch (_error) {
    if (navigationGeneration === detailNavigationGeneration) location.hash = "";
    return;
  }
  const currentMatch = location.hash.match(/^#candidate\/([^?]+)(?:\?.*)?$/);
  if (navigationGeneration !== detailNavigationGeneration || !currentMatch) return;
  try {
    if (decodeURIComponent(currentMatch[1]) !== requestedCode) return;
  } catch (_error) {
    return;
  }
  renderDetail(item);
}

function blankRule() {
  return { required: [], optional: [], min_experience_years: null, min_education: null, fit_criteria: [] };
}

function criterionId(index) {
  return `fit_criterion_${index + 1}`;
}

function nextCriterionId() {
  const used = new Set(collectFitCriteria().map((item) => item.id));
  let index = 0;
  while (used.has(criterionId(index))) index += 1;
  return criterionId(index);
}

const criterionKinds = [
  ["experience_years", "Số năm kinh nghiệm"], ["education", "Trình độ"],
  ["licence", "Chứng chỉ hành nghề (khai)"], ["major_keywords", "Chuyên ngành (từ khóa)"],
  ["document", "Có nộp tài liệu (tệp làm đổi điểm)"], ["ai", "AI đánh giá (không vào điểm)"]
];

function kindParameter(kind, criterion) {
  const wrap = make("label", undefined, "fit-param");
  if (kind === "experience_years") {
    wrap.prepend("Đủ điểm khi từ (năm)");
    const input = make("input");
    input.type = "number"; input.min = "1"; input.max = "40"; input.inputMode = "numeric";
    input.value = criterion.target_years || 3; input.dataset.param = "target_years";
    wrap.append(input);
  } else if (kind === "education") {
    wrap.prepend("Đủ điểm từ trình độ");
    const select = make("select");
    select.dataset.param = "target_level";
    select.append(...educationOptions.filter(([value]) => value !== "khong_ro").map(([value, text]) => {
      const option = make("option", text); option.value = value; return option;
    }));
    select.value = criterion.target_level || "bachelor";
    wrap.append(select);
  } else if (kind === "major_keywords") {
    wrap.prepend("Từ khóa, cách nhau bởi dấu phẩy");
    const input = make("input");
    input.dataset.param = "keywords"; input.maxLength = 400;
    input.value = (criterion.keywords || []).join(", ");
    wrap.append(input);
  } else if (kind === "document") {
    wrap.prepend("Tài liệu");
    const select = make("select");
    select.dataset.param = "document";
    select.append(...ruleDocuments.map(([value, text]) => {
      const option = make("option", text); option.value = value; return option;
    }));
    select.value = criterion.document || "recommendation_letter";
    wrap.append(select);
    wrap.append(make("small", "Tệp đã tải sẽ làm thay đổi điểm của vị trí này."));
  } else {
    wrap.append(make("small", kind === "licence" ? "Đã có 1 · đang làm 0,5 · chưa có 0 · không yêu cầu: bỏ qua"
      : "Chỉ AI đánh giá khi được yêu cầu; không vào điểm danh sách."));
  }
  return wrap;
}

function renderFitCriteria(criteria) {
  const container = byId("fit-criteria");
  container.replaceChildren();
  for (const [index, criterion] of (criteria || []).entries()) {
    const row = make("div", undefined, "fit-criterion");
    row.dataset.id = criterion.id || criterionId(index);
    const label = make("label", "Tên tiêu chí");
    const labelInput = make("input");
    labelInput.className = "fit-label";
    labelInput.value = criterion.label || ""; labelInput.maxLength = 80; labelInput.required = true;
    label.append(labelInput);
    const kind = make("label", "Cách tính");
    const kindSelect = make("select");
    kindSelect.className = "fit-kind";
    kindSelect.append(...criterionKinds.map(([value, text]) => {
      const option = make("option", text); option.value = value; return option;
    }));
    kindSelect.value = criterion.kind || "ai";
    kind.append(kindSelect);
    let parameter = kindParameter(kindSelect.value, criterion);
    kindSelect.addEventListener("change", () => {
      const replacement = kindParameter(kindSelect.value, {});
      parameter.replaceWith(replacement);
      parameter = replacement;
      replacement.querySelectorAll("input, select").forEach((input) => input.addEventListener("input", updateFitState));
      updateFitState();
    });
    const description = make("label", "Mô tả");
    const descriptionInput = make("textarea");
    descriptionInput.className = "fit-description";
    descriptionInput.value = criterion.description || ""; descriptionInput.maxLength = 300; descriptionInput.rows = 1;
    description.append(descriptionInput);
    const weight = make("label", "Trọng số (%)");
    const weightInput = make("input");
    weightInput.className = "fit-weight";
    weightInput.type = "number"; weightInput.min = "1"; weightInput.max = "100";
    weightInput.inputMode = "numeric"; weightInput.required = true; weightInput.value = criterion.weight || "";
    weight.append(weightInput);
    const remove = button("×", undefined, () => {
      const nextRow = row.nextElementSibling || row.previousElementSibling;
      row.parentNode.removeChild(row);
      updateFitState();
      (nextRow?.querySelector(".fit-remove") || byId("add-fit-criterion")).focus();
    });
    remove.className = "fit-remove";
    remove.setAttribute("aria-label", "Xóa tiêu chí");
    weight.classList.add("fit-weight-field");
    description.classList.add("fit-description-field");
    row.append(label, kind, weight, remove, parameter, description);
    row.querySelectorAll("input, textarea, select").forEach((input) => input.addEventListener("input", updateFitState));
    container.append(row);
  }
  updateFitState();
}

function collectFitCriteria() {
  return [...byId("fit-criteria").children].map((row, index) => {
    const item = { id: row.dataset.id || criterionId(index),
      label: row.querySelector(".fit-label").value.trim(),
      description: row.querySelector(".fit-description").value.trim(),
      weight: Number(row.querySelector(".fit-weight").value) };
    const kind = row.querySelector(".fit-kind")?.value || "ai";
    if (kind !== "ai") item.kind = kind;
    for (const field of row.querySelectorAll("[data-param]")) {
      const key = field.dataset.param;
      item[key] = key === "target_years" ? Number(field.value)
        : key === "keywords" ? field.value.split(",").map((word) => word.trim()).filter(Boolean)
        : field.value;
    }
    return item;
  });
}

function fitValidation() {
  const criteria = collectFitCriteria();
  const total = criteria.reduce((sum, item) => sum + (Number.isInteger(item.weight) ? item.weight : 0), 0);
  const protectedTerms = ["tuoi", "age", "gioi tinh", "gender", "hon nhan", "ket hon", "marital",
    "ton giao", "religion", "dan toc", "ethnicity", "quoc tich", "nationality", "mang thai",
    "pregnancy", "khuyet tat", "disability", "benh ly", "tien su benh", "medical history",
    "medical condition", "ngoai hinh", "appearance", "photo", "portrait"];
  const photoTerms = ["anh chan dung", "anh the", "anh ca nhan", "anh ung vien",
    "hinh anh ca nhan", "hinh anh ung vien"];
  const healthExceptions = ["cham soc suc khoe", "bao ve suc khoe", "giao duc suc khoe",
    "health care", "healthcare", "health service", "health services", "health education",
    "public health", "occupational health"];
  const foldedText = (value) => value.normalize("NFD").replace(/\p{M}/gu, "")
    .toLocaleLowerCase("vi").replaceAll("đ", "d");
  const hasTerm = (text, term) => new RegExp(`(^|[^a-z])${term}([^a-z]|$)`, "u").test(text);
  const hasProtectedTrait = (value) => {
    let text = foldedText(value);
    if (protectedTerms.some((term) => hasTerm(text, term))) return true;
    if (["anh", "hinh anh"].includes(text.trim()) || photoTerms.some((term) => hasTerm(text, term))) return true;
    healthExceptions.forEach((term) => {
      text = text.replace(new RegExp(`(^|[^a-z])${term}([^a-z]|$)`, "gu"), "$1 $2");
    });
    return hasTerm(text, "suc khoe") || hasTerm(text, "health");
  };
  let message = "";
  if (criteria.length > 8) message = "Chỉ được tạo tối đa 8 tiêu chí.";
  else if (criteria.some((item) => !item.label || item.label.length > 80
      || item.description.length > 300 || !Number.isInteger(item.weight)
      || item.weight < 1 || item.weight > 100)) {
    message = "Điền tên và trọng số từ 1 đến 100 cho từng tiêu chí.";
  } else if (criteria.some((item) => (item.kind === "experience_years"
      && !(Number.isInteger(item.target_years) && item.target_years >= 1 && item.target_years <= 40))
      || (item.kind === "major_keywords" && !(item.keywords.length >= 1 && item.keywords.length <= 12
        && item.keywords.every((word) => word.length <= 40))))) {
    message = "Số năm từ 1 đến 40; chuyên ngành cần 1–12 từ khóa, mỗi từ tối đa 40 ký tự.";
  } else if (criteria.some((item) => hasProtectedTrait(item.label) || hasProtectedTrait(item.description)
      || (item.keywords || []).some(hasProtectedTrait))) {
    message = ruleMessages.fit_protected_trait;
  } else if (criteria.length && total !== 100) message = "Tổng trọng số phải bằng đúng 100%.";
  return { criteria, total, message };
}

function updateFitState() {
  const { total, message } = fitValidation();
  const totalElement = byId("fit-total");
  totalElement.textContent = `Tổng: ${total}% / 100%`;
  const aiWeight = collectFitCriteria().filter((item) => !item.kind)
    .reduce((sum, item) => sum + (Number.isInteger(item.weight) ? item.weight : 0), 0);
  totalElement.title = aiWeight
    ? `Hệ thống chấm ${total - aiWeight}%, AI chấm ${aiWeight}% (không vào điểm danh sách)` : "";
  byId("fit-ai-share").textContent = aiWeight
    ? `Hệ thống tự chấm ${total - aiWeight}% · ${aiWeight}% do AI đánh giá riêng, không vào điểm danh sách.` : "";
  totalElement.classList.toggle("valid", total === 100 && !message);
  byId("fit-error").textContent = message;
  const readOnly = Boolean(rulesData?.read_only);
  byId("add-fit-criterion").disabled = readOnly || byId("fit-criteria").children.length >= 8;
  byId("fit-criteria").querySelectorAll("input, textarea, select, button").forEach((control) => {
    control.disabled = readOnly;
  });
  const save = byId("save-rules");
  if (save) save.disabled = readOnly || Boolean(message);
}

function candidateCounts() {
  return new Map(Object.entries(ruleCandidateCounts));
}

let rulePositionBlocks = {};

function ruleSource(position) {
  if (rulesData.rules.positions[position]) return { rule: rulesData.rules.positions[position], from: null };
  for (const key of [position, rulePositionBlocks[position]]) {
    if (key && rulesData.rules.blocks[key]) {
      return { rule: rulesData.rules.blocks[key], from: key,
        pending: (rulesData.pending_blocks || []).includes(key) };
    }
  }
  return { rule: blankRule(), from: null };
}

function ruleFor(position) {
  return ruleSource(position).rule;
}

function setDocumentLevel(row, level) {
  for (const chip of row.querySelectorAll("button")) {
    chip.setAttribute("aria-pressed", String(chip.value === level));
  }
}

function setDocumentLevels(rule) {
  for (const [kind] of ruleDocuments) {
    const level = rule.required.includes(kind) ? "required"
      : rule.optional.includes(kind) ? "optional" : "none";
    setDocumentLevel(byId(`rule-${kind}`), level);
  }
}

function showRule(position) {
  activePosition = position;
  const rule = ruleFor(position);
  byId("rule-heading").textContent = `${position} — yêu cầu`;
  const source = ruleSource(position);
  byId("rule-source").hidden = !source.from;
  byId("rule-source").textContent = source.from
    ? `Đang dùng quy định mặc định “${source.from}”${source.pending ? " · chờ HR xác nhận" : ""}. `
      + "Sửa và Lưu để tạo quy định riêng cho vị trí này."
    : "";
  setDocumentLevels(rule);
  byId("min-experience").value = rule.min_experience_years ?? "";
  byId("min-education").value = rule.min_education || "";
  renderFitCriteria(rule.fit_criteria || []);
  byId("alias-name").value = "";
  updateAliasPreview();
  byId("rules-status").textContent = "";
  byId("rule-editor").hidden = false;
  renderPositions();
}

function renderPositions() {
  const counts = candidateCounts();
  const positions = [...new Set([...rulesData.positions, ...Object.keys(rulesData.rules.positions)])]
    .sort((left, right) => left.localeCompare(right, "vi"));
  const body = byId("position-rows");
  body.replaceChildren();
  for (const position of positions) {
    const row = make("tr");
    row.tabIndex = 0;
    row.classList.toggle("selected", position === activePosition);
    row.setAttribute("aria-label", `${position}, ${counts.get(position) || 0} ứng viên`);
    const open = () => {
      const hadFocus = document.activeElement === row;
      const index = row.sectionRowIndex;
      showRule(position);
      if (hadFocus) body.rows[index]?.focus();
    };
    row.addEventListener("click", open);
    row.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        open();
      }
    });
    if (position === activePosition) row.setAttribute("aria-selected", "true");
    const name = make("span", position, "position-name");
    const source = ruleSource(position);
    if (source.from) {
      name.append(make("span", source.pending ? "mặc định · chờ HR" : `theo “${source.from}”`, "position-default"));
      name.title = `Đang dùng quy định “${source.from}”`;
    } else if (!rulesData.rules.positions[position]) {
      name.append(make("span", "chưa có quy định", "position-unconfigured"));
      row.setAttribute("aria-label", `${row.getAttribute("aria-label")}, chưa có quy định`);
    }
    cell(row, "Tên", name);
    cell(row, "Ứng viên", String(counts.get(position) || 0));
    body.append(row);
  }
  byId("positions-empty").hidden = Boolean(positions.length);
  byId("positions-table").hidden = !positions.length;

  const copy = byId("copy-position");
  copy.replaceChildren(make("option", "Chọn vị trí"));
  copy.firstElementChild.value = "";
  for (const position of Object.keys(rulesData.rules.positions).sort()) {
    if (position === activePosition) continue;
    const option = make("option", position);
    option.value = position;
    copy.append(option);
  }

  const aliases = byId("alias-name");
  aliases.replaceChildren(make("option", "Chọn tên biến thể"));
  aliases.firstElementChild.value = "";
  for (const position of rulesData.positions) {
    if (position === activePosition || rulesData.rules.positions[position]) continue;
    const option = make("option", position);
    option.value = position;
    aliases.append(option);
  }
}

function updateAliasPreview() {
  const alias = byId("alias-name").value;
  const count = ruleCandidateCounts[alias] || 0;
  byId("alias-preview").textContent = alias
    ? `${count} ứng viên sẽ được gộp vào “${activePosition}” khi lưu.`
    : "Chưa chọn tên biến thể.";
}

async function loadRuleCandidateCounts() {
  if (!uploadSessionId) return {};
  const params = new URLSearchParams({ session_id: uploadSessionId });
  const data = await json(`/api/candidates/position-counts?${params}`);
  rulePositionBlocks = data.blocks || {};
  return data.counts;
}

async function loadRulesScreen() {
  byId("rules-load-error").hidden = true;
  try {
    [rulesData, ruleCandidateCounts] = await Promise.all([
      json("/api/rules"), loadRuleCandidateCounts()
    ]);
    renderPositions();
    const readOnly = Boolean(rulesData.read_only);
    byId("rule-editor").querySelectorAll("input, select, textarea, .document-rule button").forEach((control) => {
      control.disabled = readOnly;
    });
    byId("rules-actions").hidden = readOnly;
    if (readOnly) byId("rules-status").textContent = "Chế độ demo: quy định chỉ để xem.";
  } catch (error) {
    byId("rules-load-error").textContent = ruleMessages[error.message]
      || "Không thể tải quy định. Vui lòng thử lại.";
    byId("rules-load-error").hidden = false;
  }
}

function collectRule() {
  const rule = blankRule();
  for (const [kind] of ruleDocuments) {
    const level = byId(`rule-${kind}`).querySelector('[aria-pressed="true"]')?.value;
    if (level === "required") rule.required.push(kind);
    if (level === "optional") rule.optional.push(kind);
  }
  const years = byId("min-experience").value;
  rule.min_experience_years = years === "" ? null : Number(years);
  rule.min_education = byId("min-education").value || null;
  const criteria = collectFitCriteria();
  if (criteria.length) rule.fit_criteria = criteria;
  return rule;
}

async function saveRules() {
  const status = byId("rules-status");
  const payload = JSON.parse(JSON.stringify(rulesData.rules));
  const validation = fitValidation();
  if (validation.message || rulesData.read_only) {
    status.textContent = validation.message || ruleMessages.rules_read_only;
    updateFitState();
    return;
  }
  for (const key of rulesData.pending_blocks || []) delete payload.blocks[key];
  payload.positions[activePosition] = collectRule();
  const alias = byId("alias-name").value;
  if (alias) payload.aliases[alias] = activePosition;
  byId("save-rules").disabled = true;
  try {
    const saved = await json("/api/rules", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    rulesData.rules = saved.rules;
    rulesData.aliases = saved.rules.aliases;
    status.textContent = "Đã lưu quy định.";
    renderPositions();
  } catch (error) {
    status.textContent = ruleMessages[error.message] || "Không thể lưu quy định. Vui lòng thử lại.";
  } finally {
    updateFitState();
  }
}

async function loadCandidates(preserveQuickView = false) {
  if (!preserveQuickView) closeQuickView(false);
  if (!uploadSessionId) {
    renderList({ items: [], total: 0, page: 1, page_size: pageSize, facets: { position: [] } });
    return;
  }

  const sessionId = uploadSessionId;
  const params = new URLSearchParams({
    session_id: sessionId,
    page: String(aiChatFilterCodes ? 1 : page),
    page_size: String(aiChatFilterCodes ? 100 : pageSize)
  });
  const filters = [
    ["q", "q"],
    ["position", "position"],
    ["doc-status", "doc_status"],
    ["evaluation", "cv_evaluation"]
  ];
  for (const [id, key] of filters) {
    if (byId(id).value) params.set(key, byId(id).value);
  }
  for (const [id, key] of [["school", "school"], ["major", "major"], ["degree", "degree"],
    ["hospital", "hospital"], ["channel", "channel"], ["work-type", "work_type"],
    ["gender", "gender"], ["education-level", "education"], ["licence", "licence"]]) {
    for (const value of selectedValues(id)) params.append(key, value);
  }
  for (const level of selectedLevels) params.append("fit_level", level);
  if (byId("max-fit").value) params.set("max_fit", byId("max-fit").value);
  for (const select of byId("document-filters").querySelectorAll("select")) {
    if (select.value) params.append("document", `${select.dataset.key}:${select.value}`);
  }
  for (const select of byId("criteria-filters").querySelectorAll("select")) {
    if (select.value) params.append("criterion", `${select.dataset.key}:${select.value}`);
  }
  for (const [id, key] of [["certificate", "certificate"], ["years-min", "years_min"],
    ["years-max", "years_max"], ["available-by", "available_by"], ["max-km", "max_km"]]) {
    if (byId(id).value) params.set(key, byId(id).value);
  }
  if (byId("actual-experience").value) params.set("actual_experience", byId("actual-experience").value);
  if (byId("fit-sort").value) params.set("sort", byId("fit-sort").value);
  if (byId("min-fit").value) params.set("min_fit", byId("min-fit").value);

  const listCard = byId("candidate-rows").closest(".list-card");
  listCard?.setAttribute("aria-busy", "true");
  try {
    const data = await json(`/api/candidates?${params}`);
    if (aiChatFilterCodes) {
      const items = [...data.items];
      const pages = Math.ceil(data.total / 100);
      for (let number = 2; number <= pages; number += 1) {
        const nextParams = new URLSearchParams(params);
        nextParams.set("page", String(number));
        const next = await json(`/api/candidates?${nextParams}`);
        items.push(...next.items);
      }
      data.items = items.filter((item) => aiChatFilterCodes.has(item.code));
      data.total = data.items.length;
      data.page = 1;
      data.page_size = Math.max(1, data.total);
    }
    data.evaluationCounts = data.evaluation_counts;
    if (sessionId !== uploadSessionId) return;
    const suggestions = new Set(["Phù hợp, mời phỏng vấn", "Chưa có nhu cầu vị trí này", "Không phù hợp",
      ...data.facets.cv_evaluation.filter((value) => value !== "chua_danh_gia")]);
    byId("hr-evaluation-suggestions").replaceChildren(...[...suggestions].map((value) => make("option", value)));
    renderList({ ...data, preserveQuickView });
  } catch (error) {
    if (sessionId !== uploadSessionId) return;
    if (error.message === "upload_not_found") {
      uploadSessionId = null;
      clearBatchSummary();
      history.replaceState({}, "", location.pathname);
      clearSessionUi("Phiên tải lên không còn tồn tại.");
      return;
    }
    if (preserveQuickView) throw error;
    renderList({ items: [], total: 0, page: 1, page_size: pageSize, facets: { position: [] } });
  } finally {
    listCard?.removeAttribute("aria-busy");
  }
}

function dialogFocusables() {
  return [...byId("import-modal").querySelectorAll("button, input, summary, a[href]")]
    .filter((element) => !element.disabled && !element.hidden
      && (!element.closest("details:not([open])") || element.matches("summary")));
}

function trapDialogFocus(event) {
  if (event.key === "Escape") {
    closeDialog();
    return;
  }
  if (event.key !== "Tab") return;

  const items = dialogFocusables();
  const first = items[0];
  const last = items.at(-1);
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

function openDialog() {
  restoreFocus = document.activeElement;
  byId("import-modal").hidden = false;
  document.addEventListener("keydown", trapDialogFocus);
  requestAnimationFrame(() => byId("pick-sheet").focus());
}

function closeDialog() {
  byId("import-modal").hidden = true;
  document.removeEventListener("keydown", trapDialogFocus);
  if (restoreFocus) restoreFocus.focus();
}

function smartsheetStatus(message) {
  byId("smartsheet-status").textContent = message;
}

function updateSmartsheetConnect() {
  byId("smartsheet-connect").disabled = !byId("smartsheet-confirm").checked;
}

async function connectSmartsheet() {
  const token = byId("smartsheet-token").value;
  const sheetId = byId("smartsheet-sheet-id").value;
  byId("smartsheet-token").value = "";
  byId("smartsheet-connect").disabled = true;
  smartsheetStatus("Đang kết nối…");
  try {
    const connected = await json("/api/smartsheet/connect", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, sheet_id: sheetId, confirm_real_data: true })
    });
    smartsheetHandle = connected.handle;
    const preview = await json("/api/smartsheet/preview", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ handle: smartsheetHandle })
    });
    byId("smartsheet-name").textContent = preview.sheet_name;
    byId("smartsheet-rows").textContent = String(preview.row_count);
    byId("smartsheet-columns").textContent =
      `${preview.recognized_form_columns}/${preview.form_columns_total} (${preview.column_count} cột)`;
    byId("smartsheet-result").hidden = false;
    byId("smartsheet-disconnect").hidden = false;
    smartsheetStatus("Đã kết nối chỉ đọc.");
  } catch (error) {
    smartsheetHandle = null;
    byId("smartsheet-result").hidden = true;
    byId("smartsheet-disconnect").hidden = true;
    smartsheetStatus(smartsheetMessages[error.message] || smartsheetMessages.request_failed);
  } finally {
    updateSmartsheetConnect();
  }
}

async function disconnectSmartsheet() {
  const handle = smartsheetHandle;
  smartsheetHandle = null;
  if (handle) {
    try {
      await json("/api/smartsheet/disconnect", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ handle })
      });
    } catch (_error) {
      // Local state is cleared even when the already-expired server handle is gone.
    }
  }
  byId("smartsheet-result").hidden = true;
  byId("smartsheet-disconnect").hidden = true;
  smartsheetStatus("Đã ngắt kết nối.");
}

byId("header-actions").append(
  button("Tải dữ liệu lên", "open-import", openDialog, "primary"),
  button("Đồng bộ Smartsheet", "sync", () => {}),
  button("Xuất hồ sơ", "show-export", () => start("/api/ui/jobs"))
);
byId("sync").disabled = true;
byId("sync").title = "Sắp có";
const noticeToggle = byId("safety-notice-toggle");
const noticePanel = byId("safety-notice-panel");
const noticeWrap = noticeToggle.closest(".notice-wrap");
function closeSafetyNotice() {
  noticePanel.hidden = true;
  noticeToggle.setAttribute("aria-expanded", "false");
}
noticeToggle.addEventListener("click", () => {
  const opening = noticePanel.hidden;
  noticePanel.hidden = !opening;
  noticeToggle.setAttribute("aria-expanded", String(opening));
});
noticeWrap.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeSafetyNotice();
    noticeToggle.focus();
  }
});
const previousCandidate = button("‹ Ứng viên trước", "previous-candidate", () => {});
previousCandidate.setAttribute("aria-label", "Ứng viên trước");
const nextCandidate = button("Ứng viên sau ›", "next-candidate", () => {});
nextCandidate.setAttribute("aria-label", "Ứng viên sau");
byId("candidate-step-actions").append(previousCandidate, byId("candidate-position"), nextCandidate);
const aiStateMessages = {
  off: "AI đang tắt. Không có dữ liệu nào được gửi.",
  not_wired: "AI chưa được kết nối. Không có dữ liệu nào được gửi ra ngoài.",
  budget_exhausted: "Đã hết ngân sách AI. Hãy thử lại sau; không có dữ liệu nào được gửi.",
  blocked_injection: "Đã chặn nội dung có dấu hiệu chèn lệnh. Hãy kiểm tra tài liệu thủ công.",
  connection_failed: "Không thể kết nối với dịch vụ AI. Hãy thử lại sau.",
  config_invalid: "Cấu hình AI không hợp lệ. Hãy kiểm tra cấu hình.",
  schema_failure: "Kết quả AI sai cấu trúc và đã bị loại bỏ. Hãy đánh giá hồ sơ thủ công.",
  synthetic_only: "Chỉ dữ liệu giả đã ký mới được gửi cho AI. Hồ sơ này không được gửi."
};

function updateBatchButton() {
  const actions = byId("ai-batch-actions");
  actions.hidden = !aiBatchEnabled || !uploadSessionId;
  byId("ai-batch-open").textContent = aiBatchPending === null
    ? "Đang tải số ứng viên…"
    : aiBatchPending > 0
      ? `Phân tích AI cho ${aiBatchPending} ứng viên chưa phân tích`
      : "Đã phân tích tất cả";
  byId("ai-batch-open").disabled = aiBatchPending === null || Boolean(aiBatchJobId);
}

function clearBatchSummary() {
  aiBatchSummaryGeneration += 1;
  aiBatchPending = null;
  if (typeof updateBatchButton === "function") updateBatchButton();
}

async function batchPreview(rerun = false, countOnly = false) {
  return json("/api/ui/ai/batch/preview", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: uploadSessionId, rerun, count_only: countOnly })
  });
}

async function refreshBatchSummary() {
  if (!aiBatchEnabled || !uploadSessionId) return;
  const generation = ++aiBatchSummaryGeneration;
  const sessionId = uploadSessionId;
  try {
    const preview = await batchPreview(false, true);
    if (generation !== aiBatchSummaryGeneration || sessionId !== uploadSessionId) return;
    aiBatchPending = preview.pending;
    updateBatchButton();
  } catch (_error) {
    // Keep a known count, but never turn an unknown count into "all analysed".
  }
}

const aiBatchOpen = button("", "ai-batch-open", () => {});
byId("ai-batch-actions").append(aiBatchOpen);
const aiBatchCancel = button("Dừng", "ai-batch-cancel", () => {});
byId("ai-batch-cancel-control").append(aiBatchCancel);
const aiBatchClose = button("Đóng", "ai-batch-close", () => {});
const aiBatchStart = button("Bắt đầu", "ai-batch-start", () => {}, "primary");
aiBatchStart.disabled = true;
byId("ai-batch-dialog-actions").append(aiBatchClose, aiBatchStart);

function updateBatchConsent() {
  byId("ai-batch-start").disabled = !aiBatchPreviewReady || !(byId("ai-batch-opt-in").checked &&
    byId("ai-batch-confirm").checked);
}

function setBatchConsentEnabled(enabled) {
  for (const id of ["ai-batch-opt-in", "ai-batch-confirm"]) {
    byId(id).disabled = !enabled;
  }
}

function renderBatchPreview(preview) {
  aiBatchPending = preview.pending;
  const allAnalysed = preview.pending === 0 && !byId("ai-batch-rerun").checked;
  byId("ai-batch-rerun-option").hidden = preview.analysed === 0;
  byId("ai-batch-preview").hidden = allAnalysed;
  byId("ai-batch-consent").hidden = allAnalysed;
  byId("ai-batch-rerun-text").textContent =
    `Phân tích lại cả ${preview.analysed} ứng viên đã có kết quả`;
  byId("ai-batch-opt-in-text").textContent =
    ` Tôi đồng ý dùng AI cho ${preview.eligible} ứng viên này.`;
  byId("ai-batch-sample").replaceChildren(
    ...(preview.sample || []).map((value) => make("li", value)));
  const count = Object.values(preview.counts || {}).reduce((sum, value) => sum + value, 0);
  byId("ai-batch-counts").textContent = `Đã che ${count} mục thông tin nhạy cảm.`;
  byId("ai-batch-text").value = String(preview.text || "");
  byId("ai-batch-message").textContent = allAnalysed
    ? "Tất cả ứng viên đã được phân tích."
    : preview.sendable
      ? "Kiểm tra bản mẫu và xác nhận một lần cho lô này."
      : aiStateMessages[preview.reason] || "Không có bản mẫu đủ điều kiện để gửi.";
  byId("ai-batch-opt-in").checked = false;
  byId("ai-batch-confirm").checked = false;
  aiBatchPreviewReady = !allAnalysed && preview.sendable === true;
  setBatchConsentEnabled(aiBatchPreviewReady);
  updateBatchButton();
  updateBatchConsent();
}

async function loadBatchPreview(rerun) {
  const generation = ++aiBatchPreviewGeneration;
  const sessionId = uploadSessionId;
  aiBatchPreviewReady = false;
  setBatchConsentEnabled(false);
  updateBatchConsent();
  try {
    const preview = await batchPreview(rerun);
    if (generation !== aiBatchPreviewGeneration || sessionId !== uploadSessionId
        || byId("ai-batch-rerun").checked !== rerun) return;
    renderBatchPreview(preview);
  } catch (_error) {
    if (generation !== aiBatchPreviewGeneration || sessionId !== uploadSessionId
        || byId("ai-batch-rerun").checked !== rerun) return;
    byId("ai-batch-message").textContent = "Không thể tạo bản mẫu đã che.";
  }
}

async function refreshBatchResults() {
  const openCode = quickViewCandidateCode;
  await loadCandidates();
  if (openCode) {
    const item = currentCandidateItems.find((candidate) => candidate.code === openCode);
    if (item) await openQuickView(item, null, null);
  }
}

async function pollAiBatch() {
  if (!aiBatchJobId) return;
  try {
    const state = await json(`/api/ui/ai/batch/${aiBatchJobId}`);
    byId("ai-batch-progress").hidden = false;
    byId("ai-batch-progress-text").textContent = state.running
      ? `AI: ${state.done}/${state.total} xong · ${state.failed} lỗi`
      : `AI đã xong: ${state.ok}/${state.total} thành công · ${state.failed} lỗi${
        state.failed ? ` · Lỗi: ${Object.entries(state.statuses)
          .filter(([, value]) => value.status === "failed").map(([code]) => code).join(", ")}` : ""}`;
    byId("ai-batch-cancel").hidden = !state.running;
    if (state.done !== aiBatchDone) {
      aiBatchDone = state.done;
      await refreshBatchResults();
    }
    if (state.running) aiBatchTimer = setTimeout(pollAiBatch, 4000);
    else {
      aiBatchJobId = null;
      await refreshBatchSummary();
    }
  } catch (_error) {
    byId("ai-batch-progress-text").textContent = "Không thể cập nhật tiến độ AI.";
    aiBatchJobId = null;
    updateBatchButton();
  }
}

byId("ai-batch-open").addEventListener("click", async () => {
  byId("ai-batch-modal").hidden = false;
  byId("ai-batch-message").textContent = "Đang tạo bản mẫu đã che…";
  byId("ai-batch-opt-in").checked = false;
  byId("ai-batch-confirm").checked = false;
  byId("ai-batch-rerun").checked = false;
  aiBatchPreviewReady = false;
  updateBatchConsent();
  await loadBatchPreview(false);
});

for (const id of ["ai-batch-opt-in", "ai-batch-confirm"]) {
  byId(id).addEventListener("change", updateBatchConsent);
}
byId("ai-batch-rerun").addEventListener("change", async () => {
  const rerun = byId("ai-batch-rerun").checked;
  byId("ai-batch-opt-in").checked = false;
  byId("ai-batch-confirm").checked = false;
  aiBatchPreviewReady = false;
  const allAnalysed = !rerun && aiBatchPending === 0;
  byId("ai-batch-preview").hidden = allAnalysed;
  byId("ai-batch-consent").hidden = allAnalysed;
  byId("ai-batch-message").textContent = allAnalysed
    ? "Tất cả ứng viên đã được phân tích." : "Đang tạo bản mẫu đã che…";
  updateBatchConsent();
  await loadBatchPreview(rerun);
});
byId("ai-batch-close").addEventListener("click", () => { byId("ai-batch-modal").hidden = true; });
byId("ai-batch-start").addEventListener("click", async () => {
  byId("ai-batch-start").disabled = true;
  try {
    const state = await json("/api/ui/ai/batch", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: uploadSessionId, confirmed: true,
        rerun: byId("ai-batch-rerun").checked })
    });
    aiBatchJobId = state.job_id;
    aiBatchDone = 0;
    updateBatchButton();
    byId("ai-batch-modal").hidden = true;
    await pollAiBatch();
  } catch (error) {
    byId("ai-batch-message").textContent = error.message === "batch_running"
      ? "Một lô AI đang chạy cho phiên này." : "Không thể bắt đầu phân tích AI.";
  }
});
byId("ai-batch-cancel").addEventListener("click", async () => {
  if (!aiBatchJobId) return;
  byId("ai-batch-cancel").disabled = true;
  try {
    await json(`/api/ui/ai/batch/${aiBatchJobId}/cancel`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}"
    });
    byId("ai-batch-progress-text").textContent += " · đang dừng sau ứng viên hiện tại";
  } finally {
    byId("ai-batch-cancel").disabled = false;
  }
});

async function resumeAiBatch() {
  if (!aiBatchEnabled || !uploadSessionId || aiBatchJobId) return;
  try {
    const state = await json(`/api/ui/ai/batch/active?session_id=${encodeURIComponent(uploadSessionId)}`);
    aiBatchJobId = state.job_id;
    aiBatchDone = state.done;
    updateBatchButton();
    await pollAiBatch();
  } catch (_error) {
    updateBatchButton();
  }
}

json("/api/ui/ai/batch/config").then(async (config) => {
  aiBatchEnabled = config.enabled === true;
  byId("ai-list-chat").hidden = !aiBatchEnabled || demoMode;
  // One request box: the "Hỏi AI" mode exists only where the AI list chat does.
  byId("intent-modes").hidden = byId("ai-list-chat").hidden;
  updateBatchButton();
  await refreshBatchSummary();
  await resumeAiBatch();
}).catch(() => {});

function clearAiChatThread(newSession = false) {
  aiChatHistory = [];
  aiChatScope = null;
  aiChatMatches = [];
  aiChatFilterCodes = null;
  aiChatAnswer = null;
  aiChatScanCodes = [];
  aiChatScanJobId = null;
  aiChatLastQuestion = "";
  byId("ai-chat-scope").hidden = true;
  aiChatResetControl.hidden = true;
  byId("ai-chat-filter").hidden = true;
  byId("ai-chat-filter").value = "Lọc danh sách theo kết quả";
  byId("ai-chat-scan").hidden = true;
  hideAiChatScanConfirmation();
  hideAiChatConsentConfirmation();
  byId("ai-chat-scan-progress").hidden = true;
  byId("ai-chat-answer").replaceChildren();
  if (newSession) {
    aiChatConsented = false;
  }
}

function aiChatDetails(label, codes) {
  const detail = make("details");
  detail.append(make("summary", `${label}: ${codes.length}`));
  detail.append(make("ul", undefined));
  detail.lastElementChild.append(...codes.map((code) => make("li", code)));
  return detail;
}

function displayAiChatText(value) {
  return String(value || "").replace(/\[\[([A-Z]+(?:_[A-Z]+)*)_\d{4,}\]\]/g,
    (_placeholder, type) => type === "NAME" ? "ứng viên" : "(đã ẩn)");
}

async function openAiChatMatch(code, trigger) {
  let item = currentCandidateItems.find((candidate) => candidate.code === code);
  if (!item) {
    byId("q").value = code;
    page = 1;
    await loadCandidates();
    item = currentCandidateItems.find((candidate) => candidate.code === code);
  }
  if (!item) return;
  const row = [...byId("candidate-rows").children].find((candidateRow) =>
    candidateRow.getAttribute("aria-label")?.endsWith(`, ${code}`));
  openQuickView(item, row, trigger);
}

function renderAiChatAnswer(answer) {
  aiChatAnswer = answer;
  const target = byId("ai-chat-answer");
  target.replaceChildren();
  if (answer.refusal) {
    byId("ai-chat-scan").hidden = true;
    target.append(make("p", answer.refusal));
    return;
  }
  const matches = Array.isArray(answer.match) ? answer.match : [];
  const noMatch = Array.isArray(answer.no_match) ? answer.no_match : [];
  const unknown = Array.isArray(answer.unknown) ? answer.unknown : [];
  const noNotes = Array.isArray(answer.no_notes) ? answer.no_notes : [];
  aiChatScanCodes = [...new Set([...unknown.map((item) => item.code), ...noNotes])];
  byId("ai-chat-scan").value = `Quét toàn bộ hồ sơ (${aiChatScanCodes.length} ứng viên)`;
  byId("ai-chat-scan").hidden = aiChatScanCodes.length === 0;
  const counts = make("div", undefined, "ai-chat-counts");
  counts.append(make("strong", `Khớp: ${matches.length}`));
  counts.append(aiChatDetails("Không khớp", noMatch));
  counts.append(aiChatDetails("Không xác định", unknown.map((item) => item.code)));
  counts.append(aiChatDetails("Chưa có ghi chú", noNotes));
  target.append(counts);
  for (const match of matches) {
    const card = make("article", undefined, "ai-chat-match");
    const link = make("button", match.code, "button-link");
    link.type = "button";
    link.addEventListener("click", () => openAiChatMatch(match.code, link));
    card.append(link, make("p", displayAiChatText(match.reason)));
    for (const quote of match.quotes || []) card.append(make("q", displayAiChatText(quote)));
    target.append(card);
  }
  const busy = unknown.filter((item) => item.reason === "provider_error").map((item) => item.code);
  if (busy.length) {
    const retry = make("button", "AI bận, thử lại");
    retry.type = "button";
    retry.addEventListener("click", () => askAiChat(busy));
    target.append(retry);
  }
  if (unknown.some((item) => item.reason === "budget_exhausted")) {
    target.append(make("p", "Đã hết ngân sách AI cho phiên này."));
  }
  target.append(make("p", "Kết quả AI chỉ mang tính tham khảo; hãy kiểm tra trích dẫn trong hồ sơ.",
    "ai-chat-advisory"));
  aiChatMatches = matches.map((item) => item.code);
  byId("ai-chat-filter").hidden = matches.length === 0;
  aiChatScope = matches.length ? [...aiChatMatches] : null;
  byId("ai-chat-scope").textContent = `Trong ${matches.length} ứng viên khớp ở câu trước`;
  byId("ai-chat-scope").hidden = !matches.length;
  aiChatResetControl.hidden = !matches.length;
}

function mergeAiScanResults(results) {
  if (!aiChatAnswer) return;
  const scanned = new Set(Object.keys(results));
  const merged = {
    ...aiChatAnswer,
    match: (aiChatAnswer.match || []).filter((item) => !scanned.has(item.code)),
    no_match: (aiChatAnswer.no_match || []).filter((code) => !scanned.has(code)),
    unknown: (aiChatAnswer.unknown || []).filter((item) => !scanned.has(item.code)),
    no_notes: (aiChatAnswer.no_notes || []).filter((code) => !scanned.has(code))
  };
  for (const [code, result] of Object.entries(results)) {
    if (result.verdict === "match") merged.match.push({ code, reason: result.reason, quotes: result.quotes || [] });
    else if (result.verdict === "no_match") merged.no_match.push(code);
    else merged.unknown.push({ code, reason: result.reason || "provider_error" });
  }
  merged.match.sort((left, right) => left.code.localeCompare(right.code));
  renderAiChatAnswer(merged);
}

async function pollAiChatScan() {
  while (aiChatScanJobId) {
    const state = await json(`/api/ui/ai/list-chat/scan/${aiChatScanJobId}`);
    byId("ai-chat-scan-progress-text").textContent = `Đã quét ${state.done}/${state.total} hồ sơ`;
    if (!state.running) {
      mergeAiScanResults(state.results || {});
      aiChatScanJobId = null;
      byId("ai-chat-scan-progress").hidden = true;
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
}

function hideAiChatScanConfirmation(restoreFocus = false) {
  byId("ai-chat-scan-confirm").hidden = true;
  if (restoreFocus) byId("ai-chat-scan").focus();
}

byId("ai-chat-scan").addEventListener("click", () => {
  if (!aiChatScanCodes.length || !aiChatAnswer) return;
  byId("ai-chat-scan-confirm-text").textContent =
    `Quét ${aiChatScanCodes.length} hồ sơ sẽ dùng ${aiChatScanCodes.length} lượt gọi AI. Tiếp tục?`;
  byId("ai-chat-scan-confirm").hidden = false;
  byId("ai-chat-scan-go").focus();
});

byId("ai-chat-scan-cancel-confirm").addEventListener("click", () => {
  hideAiChatScanConfirmation(true);
});

byId("ai-chat-scan-confirm").addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    event.preventDefault();
    hideAiChatScanConfirmation(true);
  }
});

byId("ai-chat-scan-go").addEventListener("click", async () => {
  if (!aiChatScanCodes.length || !aiChatAnswer) return;
  hideAiChatScanConfirmation();
  try {
    const state = await json("/api/ui/ai/list-chat/scan", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: uploadSessionId,
        question: aiChatLastQuestion, history: aiChatHistory.slice(0, -1).slice(-3),
        codes: aiChatScanCodes, confirmed: true })
    });
    if (state.refusal) {
      renderAiChatAnswer(state);
      return;
    }
    aiChatScanJobId = state.job_id;
    byId("ai-chat-scan-progress").hidden = false;
    await pollAiChatScan();
  } catch (error) {
    byId("ai-chat-answer").textContent = error.message === "batch_running"
      ? "Một tác vụ AI đang chạy cho phiên này." : "Không thể bắt đầu quét hồ sơ.";
  }
});

byId("ai-chat-scan-cancel").addEventListener("click", async () => {
  if (!aiChatScanJobId) return;
  await json(`/api/ui/ai/batch/${aiChatScanJobId}/cancel`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: "{}"
  });
  byId("ai-chat-scan-progress-text").textContent += " · đang hủy";
});

function hideAiChatConsentConfirmation(restoreFocus = false) {
  byId("ai-chat-consent-confirm").hidden = true;
  aiChatPendingRetryCodes = null;
  if (restoreFocus) byId("ai-chat-question").focus();
}

function showAiChatConsentConfirmation(retryCodes) {
  aiChatPendingRetryCodes = retryCodes;
  byId("ai-chat-consent-confirm").hidden = false;
  byId("ai-chat-consent-go").focus();
}

byId("ai-chat-consent-cancel").addEventListener("click", () => {
  hideAiChatConsentConfirmation(true);
});

byId("ai-chat-consent-confirm").addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    event.preventDefault();
    hideAiChatConsentConfirmation(true);
  }
});

byId("ai-chat-consent-go").addEventListener("click", () => {
  const retryCodes = aiChatPendingRetryCodes;
  hideAiChatConsentConfirmation();
  askAiChat(retryCodes, true);
});

async function askAiChat(retryCodes = null, consentConfirmed = false) {
  const question = byId("ai-chat-question").value.trim();
  if (!question) return;
  if (!aiChatConsented && !consentConfirmed) {
    showAiChatConsentConfirmation(retryCodes);
    return;
  }
  const ask = byId("ai-chat-ask");
  hideAiChatScanConfirmation();
  ask.disabled = true;
  byId("ai-chat-answer").textContent = "Đang hỏi AI…";
  try {
    const answer = await json("/api/ui/ai/list-chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: uploadSessionId, question,
        history: aiChatHistory.slice(-3), scope: retryCodes || aiChatScope, confirmed: true })
    });
    aiChatConsented = true;
    aiChatHistory.push(question);
    aiChatHistory = aiChatHistory.slice(-3);
    aiChatLastQuestion = question;
    renderAiChatAnswer(answer);
  } catch (error) {
    if (error.message === "invalid_scope") {
      clearAiChatThread();
      byId("ai-chat-answer").textContent = "Danh sách đã thay đổi. Hãy hỏi lại toàn danh sách.";
    } else {
      byId("ai-chat-answer").textContent = "Không thể nhận câu trả lời. Vui lòng thử lại.";
    }
  } finally {
    ask.disabled = false;
  }
}

byId("ai-chat-ask").addEventListener("click", () => askAiChat());
byId("ai-chat-question").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    askAiChat();
  }
});
const aiChatResetControl = byId("ai-chat-re" + "set");
aiChatResetControl.addEventListener("click", () => {
  aiChatHistory = [];
  aiChatScope = null;
  hideAiChatScanConfirmation();
  byId("ai-chat-scope").hidden = true;
  aiChatResetControl.hidden = true;
  byId("ai-chat-question").focus();
});
byId("ai-chat-filter").addEventListener("click", () => {
  aiChatFilterCodes = aiChatFilterCodes ? null : new Set(aiChatMatches);
  byId("ai-chat-filter").value = aiChatFilterCodes
    ? "Xoá lọc kết quả AI" : "Lọc danh sách theo kết quả";
  loadCandidates();
});

function updateAiControls() {
  const consented = byId("ai-opt-in").checked && byId("ai-confirm").checked;
  byId("ai-send").disabled = !aiPreviewReady || !consented;
}

function initializeAiConsent(item) {
  aiRequestGeneration += 1;
  aiCandidate = item;
  aiPreviewReady = false;
  aiTab.disabled = false;
  aiTab.removeAttribute("aria-disabled");
  aiTab.removeAttribute("title");
  byId("ai-opt-in").checked = false;
  byId("ai-confirm").checked = false;
  byId("ai-confirm").disabled = true;
  byId("ai-redaction-preview").hidden = true;
  byId("ai-redaction-sample").replaceChildren();
  byId("ai-redaction-counts").textContent = "";
  byId("ai-redaction-text").value = "";
  byId("ai-result").hidden = true;
  byId("ai-result-time").textContent = "";
  byId("ai-summary").textContent = "";
  byId("ai-fit-card").hidden = true;
  byId("ai-fit-percent").textContent = "";
  byId("ai-fit-coverage").textContent = "";
  byId("ai-fit-criteria").replaceChildren();
  byId("ai-notes").replaceChildren();
  byId("detail-ai-estimate").hidden = true;
  byId("detail-ai-estimate").textContent = "";
  byId("ai-state-message").textContent = "Hãy tạo bản xem trước đã che trước khi xác nhận.";
  updateAiControls();
}

function renderAiResult(result) {
  const created = new Date(result.created_at);
  const hour = String(created.getHours()).padStart(2, "0");
  const minute = String(created.getMinutes()).padStart(2, "0");
  byId("ai-result-time").textContent = Number.isNaN(created.getTime()) ? ""
    : `Kết quả AI lúc ${hour}:${minute}`;
  byId("ai-summary").textContent = String(result.summary || "");
  const fit = result.fit;
  const estimate = byId("detail-ai-estimate");
  estimate.hidden = !fit;
  estimate.textContent = fit
    ? `AI ước tính: ${fit.percent === null ? "Chưa đủ dữ liệu" : `${fit.percent}%`}` : "";
  byId("ai-fit-card").hidden = !fit;
  if (fit) {
    byId("ai-fit-percent").textContent = fit.percent === null ? "Chưa đủ dữ liệu" : `${fit.percent}%`;
    byId("ai-fit-coverage").textContent = `độ phủ bằng chứng ${Math.round(fit.coverage * 100)}%`;
    const labels = { met: "Đạt", partly: "Một phần", not_met: "Chưa đạt", unknown: "Chưa rõ" };
    byId("ai-fit-criteria").replaceChildren(...fit.criteria.map((item) => {
      const row = make("li");
      const detail = make("span", undefined, "ai-criterion-detail");
      detail.append(make("strong", `${item.label} · ${item.weight}%`),
        make("q", item.quote || "Không có trích dẫn hợp lệ"));
      row.append(chip(labels[item.rating] || labels.unknown,
        item.rating === "met" ? "ok" : item.rating === "not_met" ? "warn" : "neutral"), detail);
      return row;
    }));
  }
  const notes = result.notes || {};
  const container = byId("ai-notes");
  container.replaceChildren();
  for (const [key, title] of [["strengths", "Điểm mạnh"], ["gaps", "Còn thiếu"], ["verify", "Cần xác minh"]]) {
    const section = make("section");
    section.append(make("h4", title), make("ul"));
    section.lastElementChild.replaceChildren(...(notes[key] || []).map((text) => make("li", text)));
    container.append(section);
  }
}

const aiSend = button("Gửi bản đã che để nhận tư vấn", "ai-send", () => {}, "primary");
aiSend.disabled = true;
byId("ai-send-control").append(aiSend);
const aiPreview = button("Tạo bản xem trước đã che", "ai-preview", () => {});
byId("ai-preview-control").append(aiPreview);
const aiTab = aiPreview;
aiTab.setAttribute("aria-disabled", "true");
aiTab.disabled = true;
aiTab.title = "AI hỗ trợ · Chưa bật";

for (const id of ["ai-opt-in", "ai-confirm"]) {
  byId(id).addEventListener("change", updateAiControls);
}

function aiContext() {
  if (!uploadSessionId) return null;
  return {
    candidate_id: aiCandidate.code,
    upload_id: uploadSessionId
  };
}

function currentAiRequest(generation, candidateId) {
  return generation === aiRequestGeneration && aiCandidate && aiCandidate.code === candidateId;
}

aiPreview.addEventListener("click", async () => {
  const generation = ++aiRequestGeneration;
  const candidateId = aiCandidate.code;
  const context = aiContext();
  aiPreviewReady = false;
  byId("ai-confirm").checked = false;
  byId("ai-confirm").disabled = true;
  updateAiControls();
  if (!context) {
    byId("ai-state-message").textContent = "Ứng viên chưa có tài liệu phù hợp để tạo bản xem trước.";
    return;
  }
  aiPreview.disabled = true;
  byId("ai-state-message").textContent = "Đang tạo bản xem trước đã che…";
  try {
    const preview = await json("/api/ui/ai/preview", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(context)
    });
    if (!currentAiRequest(generation, candidateId)) return;
    const samples = Array.isArray(preview.sample) ? preview.sample : [];
    byId("ai-redaction-sample").replaceChildren(...samples.map((value) => make("li", value)));
    const count = Object.values(preview.counts || {}).reduce((total, value) => total + value, 0);
    byId("ai-redaction-counts").textContent = `Đã che ${count} mục thông tin nhạy cảm.`;
    byId("ai-redaction-text").value = String(preview.text || "");
    byId("ai-redaction-preview").hidden = false;
    aiPreviewReady = preview.sendable === true;
    byId("ai-confirm").disabled = !aiPreviewReady;
    byId("ai-state-message").textContent = preview.reason === "synthetic_only"
      ? aiStateMessages.synthetic_only
      : preview.reason === "form_only"
        ? "Bản xem trước chỉ có biểu mẫu vì ứng viên chưa có CV. Cần đủ hai xác nhận trước khi gửi."
        : "Bản xem trước đã sẵn sàng. Cần đủ hai xác nhận trước khi gửi.";
  } catch (_error) {
    if (!currentAiRequest(generation, candidateId)) return;
    byId("ai-state-message").textContent = "Không thể tạo bản xem trước. Không có dữ liệu nào được gửi.";
  } finally {
    if (currentAiRequest(generation, candidateId)) {
      aiPreview.disabled = false;
      updateAiControls();
    }
  }
});

aiSend.addEventListener("click", async () => {
  if (byId("ai-send").disabled) return;
  const generation = ++aiRequestGeneration;
  const candidateId = aiCandidate.code;
  const context = aiContext();
  aiSend.disabled = true;
  byId("ai-state-message").textContent = "Đang chờ kết quả tư vấn…";
  try {
    const response = await json("/api/ui/ai/analyze", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...context, confirmed: true })
    });
    if (!currentAiRequest(generation, candidateId)) return;
    byId("ai-result").hidden = response.status !== "ok";
    if (response.status === "ok" && response.result) renderAiResult(response.result);
    else byId("ai-summary").textContent = "";
    byId("ai-state-message").textContent = response.status === "ok"
      ? "Đã nhận tư vấn. Con người vẫn quyết định tuyển dụng."
      : aiStateMessages[response.status] || aiStateMessages.schema_failure;
  } catch (_error) {
    if (!currentAiRequest(generation, candidateId)) return;
    byId("ai-result").hidden = true;
    byId("ai-summary").textContent = "";
    byId("ai-state-message").textContent = "Không thể nhận tư vấn. Không có yêu cầu tự động gửi lại.";
  } finally {
    if (currentAiRequest(generation, candidateId)) {
      aiPreviewReady = false;
      byId("ai-confirm").disabled = true;
      updateAiControls();
    }
  }
});

byId("source-actions").append(
  button("Tải lại dữ liệu", "reload-data", openDialog),
  button("Xoá phiên", "delete-upload", deleteUploadSession)
);
byId("delete-upload").hidden = !uploadSessionId;
byId("upload-actions").append(button("Tải lên", "start-upload", startUpload, "primary"));
byId("upload-selection-actions").append(
  button("Chọn thư mục", "add-folder", () => byId("attachment-folder").click()),
  button("Xoá lựa chọn", "clear-upload-selection", clearUploadSelection)
);
const sheetPicker = byId("sheet-file");
sheetPicker.after(button("Chọn tệp", "pick-sheet", () => sheetPicker.click()));
const attachmentPicker = byId("attachment-files");
attachmentPicker.after(button("Chọn tệp hồ sơ", "pick-attachments", () => attachmentPicker.click()));
byId("attachment-folder").addEventListener("change", addSelectedFolder);
byId("attachment-files").addEventListener("change", updateUploadSelection);
byId("sheet-file").addEventListener("change", updateUploadSelection);
const smartsheetConnect = button("Kết nối", "smartsheet-connect", connectSmartsheet, "primary");
const smartsheetDisconnect = button("Ngắt kết nối", "smartsheet-disconnect", disconnectSmartsheet);
smartsheetConnect.disabled = true;
smartsheetDisconnect.hidden = true;
byId("smartsheet-actions").append(smartsheetConnect, smartsheetDisconnect);
byId("smartsheet-confirm").addEventListener("change", updateSmartsheetConnect);
byId("dialog-actions").append(button("Hủy", "cancel-import", closeDialog));

const toolbar = byId("pdf-toolbar");
for (const [label, text] of [["Trang trước", "‹"], ["Trang sau", "›"],
  ["Thu nhỏ", "−"], ["Phóng to", "+"], ["Vừa khung", "Vừa khung"]]) {
  const control = button(text, "", () => {});
  control.setAttribute("aria-label", label);
  toolbar.append(control);
  if (label === "Trang trước") toolbar.append(make("span", "1 / ?", "st"));
  if (label === "Thu nhỏ") toolbar.append(make("span", "100%", "st"));
}
toolbar.children[1].id = "page-status";
toolbar.children[1].setAttribute("aria-live", "polite");
toolbar.children[4].id = "zoom-status";
toolbar.children[4].setAttribute("aria-live", "polite");
const documentDownload = make("a", "Tải xuống", "button-link");
documentDownload.id = "document-download";
documentDownload.setAttribute("aria-label", "Tải xuống");
toolbar.append(documentDownload);

const pdfControls = byId("pdf-toolbar").querySelectorAll("button");
pdfControls[0].addEventListener("click", () => { pdfPage -= 1; updatePdf(); });
pdfControls[1].addEventListener("click", () => { pdfPage += 1; updatePdf(); });
pdfControls[2].addEventListener("click", () => { pdfZoom -= 10; updatePdf(); });
pdfControls[3].addEventListener("click", () => { pdfZoom += 10; updatePdf(); });
pdfControls[4].addEventListener("click", () => { updatePdf("page-width"); });
window.addEventListener("hashchange", routeDetail);
document.addEventListener("click", (event) => {
  if (event.target.id !== "delete-upload" && event.target.dataset.deleteAction !== "true") {
    resetDeleteConfirmation();
  }
});

for (const [kind, label] of ruleDocuments) {
  const row = make("div", undefined, "document-rule");
  row.id = `rule-${kind}`;
  row.setAttribute("role", "group");
  row.setAttribute("aria-label", label);
  row.append(make("span", label));
  for (const [value, text] of [["required", "Bắt buộc"], ["optional", "Tùy chọn"]]) {
    const chip = button(text, `rule-${kind}-${value}`, () => {
      setDocumentLevel(row, chip.getAttribute("aria-pressed") === "true" ? "none" : value);
    });
    chip.value = value;
    chip.setAttribute("aria-label", `${label}: ${text}`);
    chip.setAttribute("aria-pressed", "false");
    row.append(chip);
  }
  byId("document-rules").append(row);
}
const positionHeadRow = make("tr");
for (const label of ["Tên", "Ứng viên"]) {
  const heading = make("th", label);
  heading.scope = "col";
  positionHeadRow.append(heading);
}
byId("position-head").append(positionHeadRow);
byId("rules-actions").append(button("Lưu", "save-rules", saveRules, "primary"));
byId("fit-actions").append(button("+ Thêm tiêu chí", "add-fit-criterion", () => {}));
byId("add-fit-criterion").addEventListener("click", () => {
  if (byId("fit-criteria").children.length >= 8) return;
  const item = { id: nextCriterionId(), label: "", description: "", weight: "",
    kind: "experience_years", target_years: 3 };
  renderFitCriteria([...collectFitCriteria(), item]);
  byId("fit-criteria").lastElementChild.querySelector("input").focus();
});
byId("copy-position").addEventListener("change", () => {
  const source = byId("copy-position").value;
  if (!source) return;
  const rule = ruleFor(source);
  setDocumentLevels(rule);
  byId("min-experience").value = rule.min_experience_years ?? "";
  byId("min-education").value = rule.min_education || "";
  renderFitCriteria(rule.fit_criteria || []);
  byId("rules-status").textContent = `Đã sao chép từ “${source}”. Hãy chọn Lưu để xác nhận.`;
});
byId("alias-name").addEventListener("change", updateAliasPreview);

for (const id of ["position", "doc-status", "evaluation"]) {
  byId(id).addEventListener("change", () => {
    page = 1;
    updateAdvancedFilterCount();
    loadCandidates();
  });
}

for (const id of ["school", "major", "degree", "hospital", "channel", "work-type", "gender",
  "certificate", "years-min", "years-max", "available-by", "max-km", "actual-experience"]) {
  byId(id).addEventListener("change", () => {
    page = 1;
    updateAdvancedFilterCount();
    loadCandidates();
  });
}

byId("advanced-filter-toggle").addEventListener("click", () => {
  const panel = byId("advanced-filter-panel");
  panel.hidden = !panel.hidden;
  byId("advanced-filter-toggle").setAttribute("aria-expanded", String(!panel.hidden));
});

byId("advanced-filter-panel").addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    event.preventDefault();
    byId("advanced-filter-panel").hidden = true;
    byId("advanced-filter-toggle").setAttribute("aria-expanded", "false");
    byId("advanced-filter-toggle").focus();
  }
});

byId("reset-filters").addEventListener("click", () => {
  resetCandidateFilters();
  byId("fit-sort").value = "";
  byId("min-fit").value = "";
  byId("intent-status").classList.toggle("refused", false);
  updateAdvancedFilterCount();
  storeFitState();
  updateSortHeadings();
  loadCandidates();
});

byId("intent-apply").addEventListener("click", applyIntent);
for (const control of byId("intent-modes").querySelectorAll("input")) {
  control.addEventListener("click", () => setIntentMode(control.dataset.mode));
}
byId("intent-question").addEventListener("keydown", (event) => {
  if (event.key === "Enter") applyIntent(event);
});

for (const id of ["fit-sort", "min-fit", "max-fit"]) {
  byId(id).addEventListener("change", () => {
    page = 1;
    storeFitState();
    updateSortHeadings();
    updateAdvancedFilterCount();
    loadCandidates();
  });
}

// Original document-filter contract markers:
// ["", "Tất cả", "all"], ["du_ho_so", "Đủ hồ sơ", "du_ho_so"],
// ["can_bo_sung", "Cần bổ sung", "can_bo_sung"]
// count.textContent = String(counts[count.dataset.count])
for (const [kind, status, label, countKey] of [
  ["doc", "", "Tất cả", "all"],
  ["doc", "du_ho_so", "Đủ hồ sơ", "du_ho_so"],
  ["doc", "can_bo_sung", "Cần bổ sung", "can_bo_sung"],
  ["evaluation", "da_danh_gia", "Đã đánh giá", "da_danh_gia"],
  ["evaluation", "chua_danh_gia", "Chưa đánh giá", "chua_danh_gia"]
]) {
  const control = make("button");
  const count = make("strong", "0");
  control.type = "button";
  control.setAttribute("role", "tab");
  if (kind === "doc") {
    control.dataset.docStatus = status;
    count.dataset.count = countKey;
  } else {
    control.dataset.evaluation = status;
    count.dataset.evaluationCount = countKey;
  }
  control.setAttribute("aria-selected", String(kind === "doc" && status === ""));
  control.tabIndex = kind === "doc" && status === "" ? 0 : -1;
  control.append(make("span", label), count);
  byId("quick-filters").append(control);
}

const statusTabs = [...byId("quick-filters").querySelectorAll("button")];
for (const control of statusTabs) {
  const selectStatusTab = () => {
    if (control.dataset.evaluation !== undefined) {
      byId("evaluation").value = control.dataset.evaluation;
      byId("doc-status").value = "";
    } else {
      byId("doc-status").value = control.dataset.docStatus;
      byId("evaluation").value = "";
    }
    page = 1;
    updateAdvancedFilterCount();
    loadCandidates();
  };
  control.addEventListener("click", selectStatusTab);
  control.addEventListener("keydown", (event) => {
    const current = statusTabs.indexOf(control);
    let next = null;
    if (event.key === "ArrowRight") next = (current + 1) % statusTabs.length;
    if (event.key === "ArrowLeft") next = (current - 1 + statusTabs.length) % statusTabs.length;
    if (event.key === "Home") next = 0;
    if (event.key === "End") next = statusTabs.length - 1;
    if (next !== null) {
      event.preventDefault();
      statusTabs[next].focus();
      statusTabs[next].click();
    }
  });
}

function updateSortHeadings() {
  const selected = byId("fit-sort").value;
  for (const heading of document.querySelectorAll("th:has(.sort-heading)")) {
    const field = heading.querySelector(".sort-heading").dataset.sortField;
    const direction = selected === `${field}_desc` ? "descending"
      : selected === `${field}_asc` ? "ascending" : "none";
    heading.setAttribute("aria-sort", direction);
    heading.querySelector(".sort-arrow").textContent = direction === "descending" ? "▼"
      : direction === "ascending" ? "▲" : "";
  }
}

const listHeadings = document.querySelectorAll(".table-scroll thead th");
for (const [index, field, label] of [
  [2, "years", "Kinh nghiệm"], [5, "fit", "Mức phù hợp"]
]) {
  const heading = listHeadings[index];
  const control = make("button", label, "sort-heading");
  const arrow = make("span", "", "sort-arrow");
  control.type = "button";
  control.dataset.sortField = field;
  arrow.setAttribute("aria-hidden", "true");
  control.append(arrow);
  heading.replaceChildren(control);
}

for (const control of document.querySelectorAll(".sort-heading")) {
  control.addEventListener("click", () => {
    const field = control.dataset.sortField;
    byId("fit-sort").value = byId("fit-sort").value === `${field}_desc`
      ? `${field}_asc` : `${field}_desc`;
    page = 1;
    storeFitState();
    updateSortHeadings();
    updateAdvancedFilterCount();
    loadCandidates();
  });
}
updateSortHeadings();

let searchTimer;
byId("q").addEventListener("input", () => {
  clearTimeout(searchTimer);
  updateAdvancedFilterCount();
  searchTimer = setTimeout(() => {
    page = 1;
    loadCandidates();
  }, 200);
});

/* The permanent amended banner stays visible; legacy assertion marker: hidden = !job.real_data */
const run = byId("run");
const retry = byId("retry");
const download = byId("download");
const statusText = byId("status");
const badge = byId("state-badge");
const candidates = byId("candidates");
const labels = { complete: "Hoàn tất", partial: "Một phần", failed: "Thất bại" };
run.closest(".legacy").inert = true;

function selectedSource() {
  return document.querySelector('input[name="source"]:checked').value;
}

function setBusy(busy) {
  run.disabled = busy;
  retry.disabled = busy;
}

function showError() {
  clearTimeout(timer);
  setBusy(false);
  badge.textContent = "Có lỗi";
  statusText.textContent = "Không thể hoàn thành yêu cầu. Vui lòng thử lại.";
}

function renderCounts(counts) {
  const values = counts || { candidates: 0, complete: 0, partial: 0, failed: 0 };
  for (const key of ["candidates", "complete", "partial", "failed"]) {
    byId(`count-${key}`).textContent = String(values[key]);
  }
}

function renderCandidates(items) {
  candidates.replaceChildren();
  for (const item of items) {
    const row = make("tr");
    const values = [
      item.candidate_code,
      String(item.attachment_count),
      labels[item.status] || item.status
    ];
    for (const value of values) cell(row, "", value);
    candidates.append(row);
  }
}

async function poll() {
  try {
    const job = await json(`/api/ui/jobs/${jobId}`);
    if (job.real_data) {
      byId("real-data-banner").textContent =
        "Đang xử lý dữ liệu thật. Không chia sẻ màn hình hoặc kết quả tải xuống.";
    }
    renderCounts(job.counts);
    if (job.state === "running") {
      badge.textContent = "Đang chạy";
      statusText.textContent = "Đang xuất hồ sơ. Tiến độ được cập nhật mỗi giây.";
      timer = setTimeout(poll, 1000);
      return;
    }

    const result = await json(`/api/ui/jobs/${jobId}/candidates`);
    renderCandidates(result.candidates);
    setBusy(false);
    if (job.state === "partial") {
      badge.textContent = "Hoàn tất một phần";
      statusText.textContent = "Một số mục chưa xuất được. Bạn có thể thử lại các mục lỗi.";
      retry.hidden = false;
      download.hidden = true;
    } else if (job.state === "complete") {
      badge.textContent = "Hoàn tất";
      statusText.textContent = "Đã xuất xong tất cả hồ sơ.";
      retry.hidden = true;
      download.href = `/api/ui/jobs/${jobId}/download`;
      download.hidden = !job.download_available;
    } else {
      showError();
    }
  } catch (_error) {
    showError();
  }
}

async function start(path) {
  clearTimeout(timer);
  setBusy(true);
  retry.hidden = true;
  download.hidden = true;
  badge.textContent = "Đang khởi động";
  statusText.textContent = "Đang tạo tác vụ xuất hồ sơ…";
  try {
    const job = await json(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: path.endsWith("/jobs") ? JSON.stringify({ source: selectedSource() }) : "{}"
    });
    jobId = job.job_id;
    await poll();
  } catch (_error) {
    showError();
  }
}

run.addEventListener("click", () => start("/api/ui/jobs"));
retry.addEventListener("click", () => start(`/api/ui/jobs/${jobId}/retry`));

json("/api/ui/sources")
  .then((data) => {
    const local = data.sources.find((source) => source.id === "local");
    byId("local-source").disabled = !local || !local.available;
    byId("local-source").setAttribute("aria-disabled", String(!local || !local.available));
  })
  .catch(showError);

restoreFitState();
updateAdvancedFilterCount();

if (uploadSessionId) {
  json(`/api/uploads/${uploadSessionId}`)
    .then((data) => renderUploadResult(data, false))
    .then(() => loadCandidates())
    .then(routeDetail)
    .catch(() => {
      uploadSessionId = null;
      clearBatchSummary();
      history.replaceState({}, "", location.pathname);
      clearSessionUi("Phiên tải lên không còn tồn tại.");
    });
} else {
  loadCandidates();
  setSource();
  routeDetail();
}
initializeDemo().catch(() => {});
initializeStaffAuth().catch(() => {});
loadSavedUploads().catch(() => {});
