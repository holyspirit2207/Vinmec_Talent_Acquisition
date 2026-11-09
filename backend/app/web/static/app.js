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

const labels = { complete: "Hoàn tất", partial: "Một phần", failed: "Thất bại" };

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
