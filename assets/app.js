function getCsrfToken() {
  const meta = document.querySelector('meta[name="csrf-token"]');
  return meta ? meta.getAttribute("content") : "";
}

function showToast(message, type = "success", duration = 4000) {
  let container = document.getElementById("toast-container");
  if (!container) {
    container = document.createElement("div");
    container.id = "toast-container";
    container.style.cssText = "position:fixed;bottom:24px;right:24px;z-index:9999;display:flex;flex-direction:column;gap:10px;max-width:360px;";
    document.body.appendChild(container);
  }
  const colors = {
    success: ["#15803D", "#DCFCE7", "#BBF7D0"],
    error: ["#B91C1C", "#FEE2E2", "#FECACA"],
    warning: ["#92400E", "#FEF3C7", "#FDE68A"],
    info: ["#1D4ED8", "#DBEAFE", "#BFDBFE"],
  };
  const icons = { success: "fa-circle-check", error: "fa-circle-xmark", warning: "fa-triangle-exclamation", info: "fa-circle-info" };
  const [fg, bg, border] = colors[type] || colors.info;
  const toast = document.createElement("div");
  toast.style.cssText = `background:${bg};color:${fg};border:1px solid ${border};border-radius:14px;padding:14px 16px;font-family:'Prompt','Noto Sans Thai',sans-serif;font-size:14px;font-weight:600;display:flex;align-items:center;gap:10px;box-shadow:0 14px 34px rgba(15,23,42,.16);`;
  toast.innerHTML = `<i class="fa-solid ${icons[type] || icons.info}"></i><span></span>`;
  toast.querySelector("span").textContent = message;
  container.appendChild(toast);
  setTimeout(() => toast.remove(), duration);
}

function confirmDialog(message, onConfirm) {
  const overlay = document.createElement("div");
  overlay.className = "confirm-overlay";
  overlay.style.cssText = "position:fixed;inset:0;background:rgba(15,23,42,.62);z-index:10000;display:flex;align-items:center;justify-content:center;padding:20px;backdrop-filter:blur(6px);";
  overlay.innerHTML = `
    <div style="background:#fff;border-radius:18px;padding:28px;max-width:420px;width:100%;text-align:center;box-shadow:0 24px 70px rgba(15,23,42,.28);font-family:'Prompt','Noto Sans Thai',sans-serif;">
      <div style="width:54px;height:54px;border-radius:18px;background:#FEF3C7;color:#92400E;display:grid;place-items:center;margin:0 auto 16px;font-size:24px;"><i class="fa-solid fa-triangle-exclamation"></i></div>
      <p style="font-size:16px;color:#0F172A;margin-bottom:24px;line-height:1.65;">${message}</p>
      <div style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap;">
        <button id="confirm-no" class="btn btn-secondary" type="button">ยกเลิก</button>
        <button id="confirm-yes" class="btn btn-danger" type="button">ยืนยัน</button>
      </div>
    </div>`;
  document.body.appendChild(overlay);
  document.getElementById("confirm-yes").onclick = () => { overlay.remove(); onConfirm(); };
  document.getElementById("confirm-no").onclick = () => overlay.remove();
}

function cancelBooking(bookingId) {
  confirmDialog("ต้องการยกเลิกการจองนี้ใช่หรือไม่?", () => {
    fetch("/api/cancel_booking", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": getCsrfToken() },
      body: JSON.stringify({ id: bookingId }),
    })
      .then((r) => r.json())
      .then((data) => {
        if (data.success) {
          showToast("ยกเลิกการจองเรียบร้อยแล้ว", "success");
          setTimeout(() => location.reload(), 900);
        } else {
          showToast(data.error || "เกิดข้อผิดพลาด", "error");
        }
      })
      .catch(() => showToast("เกิดข้อผิดพลาดในการเชื่อมต่อ", "error"));
  });
}

function formatThai(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("th-TH", { dateStyle: "medium", timeStyle: "short" });
}

function selectedVehicle() {
  return document.querySelector("input[name='vehicle_id']:checked");
}

function padFrame(value) {
  return String(value).padStart(2, "0");
}

function viewerState() {
  const shell = document.querySelector(".vehicle-360");
  if (!shell) return null;
  return {
    shell,
    image: document.getElementById("vehicle-360-image"),
    slider: document.getElementById("viewer-slider"),
    name: document.getElementById("viewer-name"),
    sub: document.getElementById("viewer-sub"),
    count: Number(shell.dataset.frameCount || 16),
  };
}

function updateVehicleViewer(frame) {
  const vehicle = selectedVehicle();
  const viewer = viewerState();
  if (!vehicle || !viewer || !viewer.image) return;

  const nextFrame = Math.max(1, Math.min(viewer.count, Number(frame || viewer.slider?.value || 1)));
  const frameBase = vehicle.dataset.frameBase;
  viewer.image.src = `${frameBase}${padFrame(nextFrame)}.png`;
  viewer.image.alt = `${vehicle.dataset.name} 360 model`;
  if (viewer.slider) viewer.slider.value = String(nextFrame);
  if (viewer.name) viewer.name.textContent = vehicle.dataset.name || "";
  if (viewer.sub) {
    viewer.sub.textContent = `${vehicle.dataset.plate || "-"} · ${vehicle.dataset.seats || "-"} ที่นั่ง · ${vehicle.dataset.fuel || "-"}`;
  }
}

function updateBookingSummary() {
  const vehicle = selectedVehicle();
  const start = document.getElementById("start_time");
  const end = document.getElementById("end_time");
  const destination = document.getElementById("destination");
  const passengers = document.getElementById("passengers");
  const sumVehicle = document.getElementById("sum-vehicle");
  if (!sumVehicle) return;

  sumVehicle.textContent = vehicle ? `${vehicle.dataset.name} (${vehicle.dataset.plate})` : "ยังไม่ได้เลือกรถ";
  document.getElementById("sum-time").textContent =
    start.value && end.value ? `${formatThai(start.value)} ถึง ${formatThai(end.value)}` : "ยังไม่ได้เลือกเวลา";
  document.getElementById("sum-destination").textContent = destination.value || "ยังไม่ได้กรอก";
  document.getElementById("sum-passengers").textContent = `${passengers.value || 1} คน`;
  updateVehicleViewer();
}

let conflictTimer;
function checkConflict() {
  const vehicle = selectedVehicle();
  const start = document.getElementById("start_time");
  const end = document.getElementById("end_time");
  const target = document.getElementById("conflict-result");
  if (!vehicle || !start.value || !end.value || !target || !window.CARBOOKING_CONFLICT_URL) return;

  const params = new URLSearchParams({
    vehicle_id: vehicle.value,
    start: start.value,
    end: end.value,
    exclude: window.CARBOOKING_EDIT_ID || "0",
  });
  fetch(`${window.CARBOOKING_CONFLICT_URL}?${params.toString()}`)
    .then((response) => response.json())
    .then((data) => {
      if (!data.checked) {
        target.innerHTML = "";
      } else if (data.conflict) {
        target.innerHTML = '<div class="alert alert-error">รถคันนี้มีการจองทับซ้อนในช่วงเวลาดังกล่าว</div>';
      } else {
        target.innerHTML = '<div class="alert alert-success">ช่วงเวลานี้ยังว่าง สามารถจองได้</div>';
      }
    })
    .catch(() => {
      target.innerHTML = "";
    });
}

function bindBookingForm() {
  if (!document.querySelector(".booking-layout")) return;
  document.querySelectorAll("input, textarea").forEach((element) => {
    element.addEventListener("input", updateBookingSummary);
    element.addEventListener("change", () => {
      updateBookingSummary();
      if (["vehicle_id", "start_time", "end_time"].includes(element.name || element.id)) {
        clearTimeout(conflictTimer);
        conflictTimer = setTimeout(checkConflict, 350);
      }
    });
  });

  const start = document.getElementById("start_time");
  const end = document.getElementById("end_time");
  start.addEventListener("change", () => {
    if (!end.value || new Date(end.value) <= new Date(start.value)) {
      const next = new Date(new Date(start.value).getTime() + 60 * 60 * 1000);
      end.value = next.toISOString().slice(0, 16);
    }
  });
  updateBookingSummary();
  checkConflict();
}

function bindVehicle360() {
  const viewer = viewerState();
  if (!viewer || !viewer.slider) return;

  let playTimer = null;
  let dragStartX = 0;
  let dragStartFrame = 1;

  function rotate(delta) {
    const current = Number(viewer.slider.value || 1);
    const next = ((current - 1 + delta + viewer.count) % viewer.count) + 1;
    updateVehicleViewer(next);
  }

  document.getElementById("viewer-prev")?.addEventListener("click", () => rotate(-1));
  document.getElementById("viewer-next")?.addEventListener("click", () => rotate(1));
  viewer.slider.addEventListener("input", () => updateVehicleViewer(viewer.slider.value));

  document.getElementById("viewer-play")?.addEventListener("click", (event) => {
    const icon = event.currentTarget.querySelector("i");
    if (playTimer) {
      clearInterval(playTimer);
      playTimer = null;
      icon?.classList.remove("fa-pause");
      icon?.classList.add("fa-play");
      return;
    }
    icon?.classList.remove("fa-play");
    icon?.classList.add("fa-pause");
    playTimer = setInterval(() => rotate(1), 180);
  });

  const stage = document.getElementById("vehicle-360-stage");
  if (!stage) return;
  stage.addEventListener("pointerdown", (event) => {
    dragStartX = event.clientX;
    dragStartFrame = Number(viewer.slider.value || 1);
    stage.setPointerCapture(event.pointerId);
  });
  stage.addEventListener("pointermove", (event) => {
    if (!stage.hasPointerCapture(event.pointerId)) return;
    const deltaFrames = Math.round((event.clientX - dragStartX) / 22);
    const next = ((dragStartFrame - 1 + deltaFrames + viewer.count * 4) % viewer.count) + 1;
    updateVehicleViewer(next);
  });
  stage.addEventListener("pointerup", (event) => {
    if (stage.hasPointerCapture(event.pointerId)) stage.releasePointerCapture(event.pointerId);
  });
  stage.addEventListener("pointercancel", (event) => {
    if (stage.hasPointerCapture(event.pointerId)) stage.releasePointerCapture(event.pointerId);
  });

  updateVehicleViewer(1);
}

document.addEventListener("DOMContentLoaded", () => {
  bindBookingForm();
  bindVehicle360();
});

function initRealtimeRefresh() {
  const body = document.body;
  const url = body.dataset.realtimeUrl;
  if (!url) return;

  let version = body.dataset.realtimeVersion || "";
  let pollTimer = null;
  let failures = 0;
  const basePollMs = Math.max(5000, Number(body.dataset.realtimePollMs || 15000));

  function schedulePoll(delayMs) {
    clearTimeout(pollTimer);
    pollTimer = setTimeout(pollRealtime, Math.max(5000, delayMs));
  }

  async function pollRealtime() {
    if (document.hidden) {
      schedulePoll(basePollMs);
      return;
    }
    try {
      const response = await fetch(url, { headers: { Accept: "application/json" }, cache: "no-store" });
      if (!response.ok) throw new Error("realtime request failed");
      const data = await response.json();
      if (!version) {
        version = data.version || "";
      } else if (data.version && data.version !== version) {
        window.location.reload();
        return;
      }
      failures = 0;
      schedulePoll(Number(data.poll_ms || basePollMs) + Math.floor(Math.random() * 2000));
    } catch (_err) {
      failures = Math.min(failures + 1, 5);
      schedulePoll(basePollMs * Math.pow(2, failures));
    }
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) pollRealtime();
  });
  pollRealtime();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initRealtimeRefresh);
} else {
  initRealtimeRefresh();
}
