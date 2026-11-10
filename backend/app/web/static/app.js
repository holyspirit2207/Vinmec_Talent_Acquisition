"use strict";

const byId = (id) => document.getElementById(id);
const run = byId("run");
const retry = byId("retry");
const download = byId("download");
const statusText = byId("status");
const badge = byId("state-badge");
const candidates = byId("candidates");
let jobId = null;
let timer = null;
let uploadSessionId = null;

const labels = { complete: "Hoàn tất", partial: "Một phần", failed: "Thất bại" };
const uploadMessages = {
  real_data_disabled: "Tính năng tải dữ liệu thật chưa được bật.",
  unsupported_file_type: "Chỉ chấp nhận bảng tính XLSX và hồ sơ PDF hoặc DOCX.",
  invalid_file_content: "Nội dung tệp không đúng với loại tệp đã chọn.",
  unsafe_archive: "Tệp nén vượt giới hạn an toàn.",
  upload_too_large: "Tệp tải lên vượt giới hạn cho phép.",
  sheet_exists: "Phiên này đã có bảng tính.",
  attachment_limit: "Phiên đã đạt giới hạn tệp đính kèm.",
  too_many_sessions: "Đã đạt giới hạn phiên tải lên. Hãy xoá một phiên cũ.",
  invalid_uploaded_xlsx: "Bảng tính tải lên không hợp lệ.",
  upload_not_found: "Phiên tải lên không còn tồn tại."
};

function makeButton(text, id, handler, secondary = false) {
  const button = document.createElement("button");
  button.type = "button";
  button.id = id;
  button.textContent = text;
  if (secondary) button.className = "secondary";
  button.addEventListener("click", handler);
  return button;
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

async function uploadRequest(path, options) {
  const response = await fetch(path, options);
  if (response.ok) return response.status === 204 ? {} : response.json();
  let code = "request_failed";
  try {
    const body = await response.json();
    if (body.error && typeof body.error.code === "string") code = body.error.code;
  } catch (_error) {
    code = "request_failed";
  }
  throw new Error(code);
}

function filePath(file) {
  return file.webkitRelativePath || file.name;
}

function fileLink(sessionId, file, mode, text) {
  const link = document.createElement("a");
  link.className = "file-action";
  link.textContent = text;
  link.href = `/api/uploads/${sessionId}/files/${file.file_id}?mode=${mode}`;
  if (mode === "preview") {
    link.target = "_blank";
    link.rel = "noopener";
  } else {
    link.download = file.display_name;
  }
  return link;
}

function renderAttachment(list, file) {
  const item = document.createElement("li");
  const name = document.createElement("span");
  name.className = "file-name";
  name.textContent = file.display_name;
  const actions = document.createElement("span");
  actions.className = "file-actions";
  actions.append(fileLink(uploadSessionId, file, "download", "Tải xuống"));
  if (file.extension === ".pdf") {
    actions.append(fileLink(uploadSessionId, file, "preview", "Xem PDF"));
  }
  item.append(name, actions);
  list.append(item);
}

function renderUploadResult(data) {
  const container = byId("candidate-attachments");
  const unmatched = byId("unmatched-attachments");
  container.replaceChildren();
  unmatched.replaceChildren();
  let total = data.unmatched_attachments.length;
  for (const candidate of data.candidates) {
    total += candidate.attachments.length;
    const section = document.createElement("section");
    section.className = "candidate-item";
    const heading = document.createElement("h3");
    heading.textContent = candidate.candidate_code;
    const list = document.createElement("ul");
    list.className = "attachment-list";
    if (!candidate.attachments.length) {
      const empty = document.createElement("li");
      empty.textContent = "Chưa có hồ sơ đính kèm.";
      list.append(empty);
    } else {
      for (const file of candidate.attachments) renderAttachment(list, file);
    }
    section.append(heading, list);
    container.append(section);
  }
  for (const file of data.unmatched_attachments) renderAttachment(unmatched, file);
  byId("attachment-empty").hidden = Boolean(data.candidates.length || data.unmatched_attachments.length);
  byId("unmatched-section").hidden = !data.unmatched_attachments.length;
  byId("attachment-count").textContent = `${total} tệp`;
  byId("attachment-view").hidden = false;
}

async function deleteUploadSession() {
  if (!uploadSessionId) return;
  const sessionId = uploadSessionId;
  try {
    await uploadRequest(`/api/uploads/${sessionId}`, { method: "DELETE" });
    uploadSessionId = null;
    byId("attachment-view").hidden = true;
    byId("candidate-attachments").replaceChildren();
    byId("unmatched-attachments").replaceChildren();
    byId("sheet-file").value = "";
    byId("attachment-files").value = "";
    byId("upload-badge").textContent = "Chưa có phiên";
    byId("upload-status").textContent = "Đã xoá phiên và toàn bộ tệp đã tải lên.";
    clearUploadError();
    byId("delete-upload").hidden = true;
  } catch (error) {
    uploadError(uploadMessages[error.message] || "Không thể xoá phiên. Vui lòng thử lại.");
  }
}

async function startUpload() {
  const sheet = byId("sheet-file").files[0];
  const attachments = Array.from(byId("attachment-files").files);
  clearUploadError();
  if (!sheet || !attachments.length) {
    uploadError("Hãy chọn một bảng tính XLSX và ít nhất một hồ sơ PDF hoặc DOCX.");
    return;
  }
  if (!sheet.name.toLowerCase().endsWith(".xlsx") || attachments.some((file) =>
      !file.name.toLowerCase().endsWith(".pdf") && !file.name.toLowerCase().endsWith(".docx"))) {
    uploadError("Chỉ chấp nhận bảng tính XLSX và hồ sơ PDF hoặc DOCX.");
    return;
  }
  const startButton = byId("start-upload");
  startButton.disabled = true;
  byId("upload-badge").textContent = "Đang tải lên";
  byId("upload-status").textContent = "Đang tạo phiên tải lên…";
  try {
    const session = await uploadRequest("/api/uploads", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: "{}" });
    uploadSessionId = session.session_id;
    byId("delete-upload").hidden = false;
    const files = [{ file: sheet, route: "sheet" },
      ...attachments.map((file) => ({ file, route: "attachments" }))];
    for (let index = 0; index < files.length; index += 1) {
      const item = files[index];
      byId("upload-status").textContent = `Đang tải tệp ${index + 1}/${files.length}: ${item.file.name}`;
      await uploadRequest(`/api/uploads/${uploadSessionId}/${item.route}?name=${encodeURIComponent(filePath(item.file))}`,
        { method: "PUT", headers: { "Content-Type": "application/octet-stream" }, body: item.file });
    }
    const result = await uploadRequest(`/api/uploads/${uploadSessionId}`);
    renderUploadResult(result);
    byId("upload-badge").textContent = "Hoàn tất";
    byId("upload-status").textContent = `Đã tải lên ${files.length} tệp và hoàn tất ghép hồ sơ.`;
  } catch (error) {
    uploadError(uploadMessages[error.message] || "Không thể hoàn thành tải lên. Vui lòng thử lại.");
  } finally {
    startButton.disabled = false;
  }
}

const uploadActions = byId("upload-actions");
uploadActions.append(makeButton("Tải lên", "start-upload", startUpload));
const deleteUpload = makeButton("Xoá phiên", "delete-upload", deleteUploadSession, true);
deleteUpload.hidden = true;
uploadActions.append(deleteUpload);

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

async function request(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error("request_failed");
  return response.json();
}

function renderCounts(counts) {
  const values = counts || { candidates: 0, complete: 0, partial: 0, failed: 0 };
  for (const key of ["candidates", "complete", "partial", "failed"]) {
    byId(`count-${key}`).textContent = String(values[key]);
  }
}

function renderCandidates(items) {
  candidates.replaceChildren();
  if (!items.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 3;
    cell.textContent = "Chưa có kết quả.";
    row.append(cell);
    candidates.append(row);
    return;
  }
  for (const item of items) {
    const row = document.createElement("tr");
    for (const value of [item.candidate_code, String(item.attachment_count), labels[item.status] || item.status]) {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.append(cell);
    }
    candidates.append(row);
  }
}

async function poll() {
  try {
    const job = await request(`/api/ui/jobs/${jobId}`);
    byId("real-data-banner").hidden = !job.real_data;
    renderCounts(job.counts);
    if (job.state === "running") {
      badge.textContent = "Đang chạy";
      statusText.textContent = "Đang xuất hồ sơ. Tiến độ được cập nhật mỗi giây.";
      timer = setTimeout(poll, 1000);
      return;
    }
    const result = await request(`/api/ui/jobs/${jobId}/candidates`);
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
    const job = await request(path, { method: "POST", headers: { "Content-Type": "application/json" },
      body: path.endsWith("/jobs") ? JSON.stringify({ source: selectedSource() }) : "{}" });
    jobId = job.job_id;
    await poll();
  } catch (_error) {
    showError();
  }
}

run.addEventListener("click", () => start("/api/ui/jobs"));
retry.addEventListener("click", () => start(`/api/ui/jobs/${jobId}/retry`));

request("/api/ui/sources").then((data) => {
  const local = data.sources.find((source) => source.id === "local");
  byId("local-source").disabled = !local || !local.available;
}).catch(showError);
