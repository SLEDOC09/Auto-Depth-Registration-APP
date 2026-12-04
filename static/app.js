const jobs = [];
let active = 0;
let pending = null;

const drop = document.querySelector("#drop");
const viewer = document.querySelector("#viewer");
const fileInput = document.querySelector("#file");
const fileSelect = document.querySelector("#file-select");
const pageSelect = document.querySelector("#page-select");
const rotation = document.querySelector("#rotation");
const progress = document.querySelector("#progress");
const logImage = document.querySelector("#log");
const overlay = document.querySelector("#overlay");
const sheet = document.querySelector("#sheet");
const status = document.querySelector("#status");
const warnings = document.querySelector("#warnings");
const pointsBody = document.querySelector("#points");
const download = document.querySelector("#download");
const downloadAll = document.querySelector("#download-all");

function current() {
  return jobs[active] || null;
}

function pageOf(job) {
  if (!job) return null;
  return job.pages[job.page] || null;
}

function setBusy(text) {
  progress.textContent = text || "";
}

async function postJson(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "The request failed.");
  return data;
}

async function registerFile(file) {
  const form = new FormData();
  form.append("image", file);
  const response = await fetch("/api/register", { method: "POST", body: form });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "The TIFF could not be read.");
  return data;
}

function remember(data) {
  jobs.push({
    sessionId: data.session_id,
    filename: data.filename,
    sample: Boolean(data.sample),
    page: 0,
    pages: data.pages,
  });
  active = jobs.length - 1;
  showActive();
}

function showActive() {
  const job = current();
  drop.classList.toggle("hidden", Boolean(job));
  viewer.classList.toggle("hidden", !job);
  fileSelect.replaceChildren();
  jobs.forEach((item, index) => {
    const option = document.createElement("option");
    option.value = String(index);
    option.textContent = item.sample ? `${item.filename} (sample)` : item.filename;
    if (index === active) option.selected = true;
    fileSelect.appendChild(option);
  });
  pageSelect.replaceChildren();
  if (!job) {
    renderPage(null);
    return;
  }
  job.pages.forEach((_page, index) => {
    const option = document.createElement("option");
    option.value = String(index);
    option.textContent = String(index + 1);
    if (index === job.page) option.selected = true;
    pageSelect.appendChild(option);
  });
  renderPage(pageOf(job));
}

function syncForm(page) {
  if (!page) return;
  page.uwi = document.querySelector("#uwi").value;
  page.well_name = document.querySelector("#well").value;
  page.log_type = document.querySelector("#log-type").value;
  page.inches_per_100ft = Number(document.querySelector("#scale").value) || page.inches_per_100ft;
  page.units = document.querySelector("#units").value;
}

function renderPage(page) {
  warnings.replaceChildren();
  pointsBody.replaceChildren();
  pending = null;
  document.querySelector("#add").classList.add("hidden");
  if (!page) {
    status.textContent = "No log loaded.";
    download.disabled = true;
    downloadAll.disabled = jobs.length === 0;
    clearOverlay();
    return;
  }
  document.querySelector("#uwi").value = page.uwi || "";
  document.querySelector("#well").value = page.well_name || "";
  document.querySelector("#log-type").value = page.log_type || "";
  document.querySelector("#scale").value = page.inches_per_100ft || 2;
  document.querySelector("#units").value = page.units || "F";
  const unit = page.units === "M" ? "m" : "ft";
  if (page.points.length) {
    const first = page.points[0].depth;
    const last = page.points[page.points.length - 1].depth;
    const spacing = page.pixels_per_foot ? `${page.pixels_per_foot.toFixed(2)} px/${unit}` : "spacing not measured";
    status.textContent = `${page.points.length} depths, ${first}–${last} ${unit}. ${spacing}.`;
  } else {
    status.textContent = "No depth numbers were read. Click the log to add the top and base.";
  }
  page.warnings.forEach((warning) => {
    const item = document.createElement("p");
    item.textContent = warning;
    warnings.appendChild(item);
  });
  page.points.forEach((point, index) => addRow(page, index));
  download.disabled = page.points.length < 2;
  downloadAll.disabled = !jobs.some((job) => job.pages.some((item) => item.points.length >= 2));
  if (logImage.getAttribute("src") !== page.preview_url) {
    logImage.onload = () => draw();
    logImage.src = page.preview_url;
  } else {
    draw();
  }
}

function addRow(page, index) {
  const point = page.points[index];
  const row = document.createElement("tr");
  const depthCell = document.createElement("td");
  const input = document.createElement("input");
  input.type = "number";
  input.step = "0.01";
  input.value = String(point.depth);
  input.addEventListener("change", () => {
    syncForm(page);
    point.depth = Number(input.value);
    point.corrected = false;
    renderPage(page);
  });
  depthCell.appendChild(input);
  const yCell = document.createElement("td");
  yCell.textContent = String(point.y);
  const flag = document.createElement("td");
  if (point.corrected) {
    const mark = document.createElement("span");
    mark.className = "check";
    mark.textContent = "check";
    flag.appendChild(mark);
  }
  const removeCell = document.createElement("td");
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "icon-button";
  remove.textContent = "Remove";
  remove.addEventListener("click", () => {
    syncForm(page);
    page.points.splice(index, 1);
    renderPage(page);
  });
  removeCell.appendChild(remove);
  row.append(depthCell, yCell, flag, removeCell);
  pointsBody.appendChild(row);
}

function clearOverlay() {
  const ctx = overlay.getContext("2d");
  ctx.clearRect(0, 0, overlay.width, overlay.height);
}

function draw() {
  const page = pageOf(current());
  if (!page || !logImage.naturalWidth) return;
  overlay.width = logImage.clientWidth;
  overlay.height = logImage.clientHeight;
  const ctx = overlay.getContext("2d");
  ctx.clearRect(0, 0, overlay.width, overlay.height);
  const scaleY = overlay.height / page.height;
  const scaleX = overlay.width / page.width;
  ctx.lineWidth = 1;
  page.points.forEach((point) => {
    const y = point.y * scaleY;
    const clear = ((page.dpi || 200) * 0.55) * scaleX;
    const start = Math.min(overlay.width - 56, point.x * scaleX + clear);
    ctx.strokeStyle = point.corrected ? "#9a3412" : "#b42318";
    ctx.beginPath();
    ctx.moveTo(start, y);
    ctx.lineTo(overlay.width, y);
    ctx.stroke();
    ctx.fillStyle = "#1c1915";
    ctx.font = "12px Liberation Sans, sans-serif";
    ctx.fillText(String(point.depth), start + 4, Math.max(12, y - 4));
    ctx.fillStyle = "#b42318";
    ctx.beginPath();
    ctx.arc(start, y, 3, 0, Math.PI * 2);
    ctx.fill();
  });
  if (pending) {
    const y = pending.y * scaleY;
    ctx.setLineDash([4, 3]);
    ctx.strokeStyle = "#9a3412";
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(overlay.width, y);
    ctx.stroke();
    ctx.setLineDash([]);
  }
}

function snapY(page, y) {
  let best = y;
  let bestDistance = 12 * (page.height / (logImage.clientHeight || page.height));
  (page.grid_ys || []).forEach((grid) => {
    const distance = Math.abs(grid - y);
    if (distance < bestDistance) {
      best = grid;
      bestDistance = distance;
    }
  });
  return Math.round(best);
}

overlay.addEventListener("click", (event) => {
  const page = pageOf(current());
  if (!page) return;
  const rect = overlay.getBoundingClientRect();
  const yFull = ((event.clientY - rect.top) / rect.height) * page.height;
  const xFull = ((event.clientX - rect.left) / rect.width) * page.width;
  pending = { x: Math.round(xFull), y: snapY(page, yFull) };
  const add = document.querySelector("#add");
  add.classList.remove("hidden");
  document.querySelector("#add-label").textContent = `Depth at y ${pending.y}`;
  const input = document.querySelector("#add-depth");
  input.value = "";
  input.focus();
  draw();
});

document.querySelector("#add-cancel").addEventListener("click", () => {
  pending = null;
  document.querySelector("#add").classList.add("hidden");
  draw();
});

function commitPending() {
  const page = pageOf(current());
  if (!page || !pending) return;
  const depth = Number(document.querySelector("#add-depth").value);
  if (!Number.isFinite(depth)) return;
  page.points.push({ depth, x: pending.x, y: pending.y, confidence: 1, corrected: false });
  page.points.sort((a, b) => a.y - b.y);
  pending = null;
  renderPage(page);
}

document.querySelector("#add-commit").addEventListener("click", commitPending);
document.querySelector("#add-depth").addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    commitPending();
  }
});

function bodyFor(job, page, useForm) {
  const stem = job.filename.replace(/\.[^.]+$/, "");
  const suffix = job.pages.length > 1 ? `_p${page.page + 1}` : "";
  const form = useForm
    ? {
        uwi: document.querySelector("#uwi").value,
        well_name: document.querySelector("#well").value,
        log_type: document.querySelector("#log-type").value,
        inches_per_100ft: Number(document.querySelector("#scale").value) || page.inches_per_100ft || 2,
        units: document.querySelector("#units").value,
      }
    : {
        uwi: page.uwi || "",
        well_name: page.well_name || "",
        log_type: page.log_type || "",
        inches_per_100ft: page.inches_per_100ft || 2,
        units: page.units || "F",
      };
  return {
    image_name: job.filename,
    download_name: `${stem}${suffix}.dra`,
    ...form,
    width: page.width,
    scale_rect: page.scale_rect,
    points: page.points,
  };
}

function saveBlob(blob, name) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  URL.revokeObjectURL(link.href);
}

download.addEventListener("click", async () => {
  const job = current();
  const page = pageOf(job);
  if (!job || !page) return;
  const response = await fetch("/api/dra", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(bodyFor(job, page, true)),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    status.textContent = data.error || "The DRA file was not written.";
    return;
  }
  saveBlob(await response.blob(), bodyFor(job, page, true).download_name);
});

downloadAll.addEventListener("click", async () => {
  const files = [];
  jobs.forEach((job) => {
    job.pages.forEach((page) => {
      if (page.points.length >= 2) {
        const visible = job === current() && page === pageOf(job);
        files.push(bodyFor(job, page, visible));
      }
    });
  });
  const response = await fetch("/api/zip", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ files }),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    status.textContent = data.error || "The zip file was not written.";
    return;
  }
  saveBlob(await response.blob(), "depth-registration.zip");
});

fileSelect.addEventListener("change", () => {
  active = Number(fileSelect.value);
  const job = current();
  if (job) job.page = 0;
  rotation.value = "0";
  showActive();
});

pageSelect.addEventListener("change", () => {
  const job = current();
  if (!job) return;
  job.page = Number(pageSelect.value);
  renderPage(pageOf(job));
});

rotation.addEventListener("change", async () => {
  const job = current();
  const page = pageOf(job);
  if (!job || !page) return;
  setBusy("Reading the rotated page…");
  try {
    const data = await postJson("/api/reread", {
      session_id: job.sessionId,
      page: page.page,
      rotation: Number(rotation.value),
    });
    job.pages[page.page] = data.page;
    renderPage(data.page);
  } catch (error) {
    status.textContent = error.message;
  } finally {
    setBusy("");
  }
});

async function ingest(fileList) {
  const files = [...fileList];
  if (!files.length) return;
  for (let index = 0; index < files.length; index += 1) {
    setBusy(`Reading ${index + 1} of ${files.length}: ${files[index].name}`);
    try {
      remember(await registerFile(files[index]));
    } catch (error) {
      status.textContent = `${files[index].name}: ${error.message}`;
    }
  }
  setBusy("");
}

fileInput.addEventListener("change", () => {
  ingest(fileInput.files);
  fileInput.value = "";
});

["dragenter", "dragover"].forEach((name) => {
  drop.addEventListener(name, (event) => {
    event.preventDefault();
    drop.classList.add("hot");
  });
});
drop.addEventListener("dragleave", () => drop.classList.remove("hot"));
drop.addEventListener("drop", (event) => {
  event.preventDefault();
  drop.classList.remove("hot");
  ingest(event.dataTransfer.files);
});

document.querySelector("#sample").addEventListener("click", async () => {
  setBusy("Reading the sample laterolog…");
  try {
    remember(await postJson("/api/sample", {}));
  } catch (error) {
    status.textContent = error.message;
  } finally {
    setBusy("");
  }
});

window.addEventListener("resize", draw);
