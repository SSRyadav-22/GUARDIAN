document.addEventListener("DOMContentLoaded", () => {

    let globalSessionLogs = [];

    // ── LOGIN ─────────────────────────────────────────────────────────────────
    const loginForm = document.getElementById("loginForm");
    if (loginForm) {
        loginForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            const username = document.getElementById("username").value;
            const password = document.getElementById("password").value;
            const errorMsg = document.getElementById("errorMessage");
            try {
                const res  = await fetch("http://127.0.0.1:5000/login", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ username, password })
                });
                const data = await res.json();
                if (res.ok) {
                    localStorage.setItem("userRole", data.role);
                    window.location.href = "dashboard.html";
                } else {
                    errorMsg.textContent = data.error || "Invalid credentials.";
                }
            } catch { errorMsg.textContent = "Cannot connect to server."; }
        });
    }

    // ── ROLE GUARD ────────────────────────────────────────────────────────────
    const isDashboard = document.querySelector(".dashboard-body");
    if (isDashboard) {
        if (!localStorage.getItem("userRole")) {
            window.location.href = "index.html";
            return;
        }
    }

    // ── LOGOUT ────────────────────────────────────────────────────────────────
    const logoutBtn = document.getElementById("logoutBtn");
    if (logoutBtn) {
        logoutBtn.addEventListener("click", () => {
            localStorage.removeItem("userRole");
            window.location.href = "index.html";
        });
    }

    // ── MODE SWITCHER ─────────────────────────────────────────────────────────
    const cameraTypeEl   = document.getElementById("cameraType");
    const liveCamSection = document.getElementById("liveCamSection");
    const uploadSection  = document.getElementById("uploadSection");

    function applyMode(mode) {
        if (mode === "exterior_live") {
            if (liveCamSection) liveCamSection.style.display = "grid";
            if (uploadSection)  uploadSection.style.display  = "none";
        } else {
            if (liveCamSection) liveCamSection.style.display = "none";
            if (uploadSection)  uploadSection.style.display  = "grid";
        }
    }

    if (cameraTypeEl) {
        cameraTypeEl.addEventListener("change", () => applyMode(cameraTypeEl.value));
        applyMode(cameraTypeEl.value);
    }

    // ── SOCKET CONNECTION ─────────────────────────────────────────────────────
    const socket = io("http://127.0.0.1:5000");

    // Track which bus cells are live
    const busLive = { bus_1: false, bus_2: false, bus_3: false, bus_4: false };

    // ── MULTICAM FRAME RECEIVER ───────────────────────────────────────────────
    socket.on('bus_frame', (data) => {
        const { bus_id, image } = data;
        const cell = document.getElementById(`cell_${bus_id}`);
        if (!cell) return;

        // First frame from this bus — swap placeholder for <img>
        if (!busLive[bus_id]) {
            busLive[bus_id] = true;
            cell.innerHTML = `
                <div class="cam-label">${bus_id.replace('_',' ').toUpperCase()}</div>
                <img id="img_${bus_id}" src="" alt="${bus_id}">
                <div class="cam-status">
                    <span class="dot-live"></span>LIVE
                </div>`;
        }

        const img = document.getElementById(`img_${bus_id}`);
        if (img) img.src = image;
    });

    // ── LIVE CRASH ALERT ─────────────────────────────────────────────────────
    socket.on('live_crash_alert', (data) => {
        console.log("🚨 CRASH:", data);

        const bus_id = data.bus_id || 'bus_1';

        // Flash the camera cell red
        const cell = document.getElementById(`cell_${bus_id}`);
        if (cell) {
            cell.classList.add('crash-flash');
            // Add a CRASH badge
            const existing = cell.querySelector('.crash-badge');
            if (!existing) {
                const badge = document.createElement('div');
                badge.className = 'crash-badge';
                badge.textContent = '💥 CRASH';
                cell.appendChild(badge);
            }
            setTimeout(() => cell.classList.remove('crash-flash'), 1500);
        }

        // Flash page background
        document.body.style.transition = "background-color 0.2s";
        document.body.style.backgroundColor = "#7f1d1d";
        setTimeout(() => document.body.style.backgroundColor = "", 600);

        // Update crash counter
        const crashEl = document.getElementById("statCrashes");
        if (crashEl) crashEl.textContent = parseInt(crashEl.textContent || 0) + 1;

        // Add to alert list
        const alertList = document.getElementById("alertList");
        if (alertList) {
            const li = document.createElement("li");
            li.style.cssText = "background:rgba(239,68,68,0.15);border-left:4px solid #ef4444;padding:10px;margin-bottom:8px;border-radius:4px;";
            li.innerHTML = `
                <span class="alert-time" style="color:#ef4444;font-weight:bold;">LIVE — ${bus_id.replace('_',' ').toUpperCase()}</span>
                <span class="tag-crash">[CRASH]</span>
                <strong style="color:#fca5a5;">${data.text}</strong><br>
                <a href="${data.maps_link}" target="_blank"
                   style="display:inline-block;margin-top:6px;background:#2563eb;color:white;
                          padding:3px 8px;border-radius:4px;text-decoration:none;font-size:0.8rem;font-weight:bold;">
                   📍 GPS Map
                </a>
                <button onclick="sendWhatsAppSOS('${data.time}','${data.text}','${data.image}','${data.lat}','${data.lon}')"
                    style="background:#25D366;color:white;border:none;padding:4px 10px;border-radius:4px;
                           cursor:pointer;margin-left:6px;font-size:0.8rem;font-weight:bold;">
                    💬 Dispatch
                </button>`;
            alertList.prepend(li);
        }

        // Add to logs table
        globalSessionLogs.unshift(data);
        const tbody = document.getElementById("logsTableBody");
        if (tbody) {
            const tr = document.createElement("tr");
            tr.innerHTML = `
                <td style="color:#ef4444;font-weight:600;">LIVE</td>
                <td><span class="tag-crash">[CRASH]</span></td>
                <td>${data.text}
                    <br><a href="${data.maps_link}" target="_blank" style="font-size:0.8rem;color:#3b82f6;">📍 Map</a>
                    <br><button onclick="sendWhatsAppSOS('${data.time}','${data.text}','${data.image}','${data.lat}','${data.lon}')"
                        style="background:#25D366;color:white;border:none;padding:5px 10px;border-radius:4px;
                               cursor:pointer;margin-top:6px;font-weight:bold;">
                        💬 Verify & Dispatch Ambulance
                    </button>
                </td>
                <td><a href="${data.image}" target="_blank">
                    <img src="${data.image}" class="evidence-thumb" style="border:2px solid #ef4444;">
                </a></td>`;
            tbody.prepend(tr);
        }
    });

    // ── VIDEO UPLOAD (recorded modes) ─────────────────────────────────────────
    const uploadBtn   = document.getElementById("uploadBtn");
    const videoUpload = document.getElementById("videoUpload");
    const videoStatus = document.getElementById("videoStatus");
    const aiVideo     = document.getElementById("aiVideo");

    if (uploadBtn && videoUpload) {
        uploadBtn.addEventListener("click", () => videoUpload.click());

        videoUpload.addEventListener("change", async (e) => {
            const file = e.target.files[0];
            if (!file) return;

            videoStatus.textContent = "⏳ Processing video — check Python terminal...";
            videoStatus.style.display = "block";
            if (aiVideo) aiVideo.style.display = "none";

            const formData = new FormData();
            formData.append("video", file);
            formData.append("camera_type", cameraTypeEl ? cameraTypeEl.value : "exterior_recorded");

            try {
                const res  = await fetch("http://127.0.0.1:5000/upload_video", {
                    method: "POST", body: formData
                });
                const data = await res.json();

                if (res.ok) {
                    // Merge upload logs with existing live crash logs
                    // (don't wipe live alerts when uploading a recorded video)
                    const uploadLogs = data.logs || [];
                    globalSessionLogs = [...uploadLogs, ...globalSessionLogs];

                    // Update stats
                    if (data.stats) {
                        const s = data.stats;
                        ["Vehicles","Crashes","Helmets","Behavior"].forEach((k,i) => {
                            const el = document.getElementById("stat"+k);
                            if (el) el.textContent = Object.values(s)[i] || 0;
                        });
                    }

                    // Show video
                    if (data.video_url && aiVideo) {
                        videoStatus.style.display = "none";
                        aiVideo.style.display   = "block";
                        aiVideo.preload         = "auto";
                        aiVideo.src = data.video_url + "?t=" + Date.now();
                        aiVideo.load();
                        aiVideo.play().catch(() => {});
                    } else {
                        videoStatus.textContent = "✅ Done. No video preview available.";
                        videoStatus.style.color = "#10b981";
                    }

                    // Populate upload alert list
                    const ul = document.getElementById("alertListUpload");
                    if (ul && data.logs) {
                        ul.innerHTML = data.logs.length === 0
                            ? "<li style='padding:1rem;'>No violations detected.</li>"
                            : "";
                        data.logs.forEach(log => {
                            const li = document.createElement("li");
                            li.style.cursor = "pointer";
                            li.onclick = () => window.open(log.image, '_blank');
                            const cls = log.type === "crash" ? "tag-crash"
                                      : log.type === "behavior" ? "tag-behavior"
                                      : "tag-helmet";
                            let btn = log.type === "crash"
                                ? `<br><button onclick="event.stopPropagation();sendWhatsAppSOS('${log.time}','${log.text}','${log.image}',null,null)"
                                      style="background:#25D366;color:white;border:none;padding:5px 10px;border-radius:4px;cursor:pointer;margin-top:6px;font-weight:bold;">
                                      💬 Alert Ambulance</button>` : "";
                            li.innerHTML = `
                                <span class="alert-time">${log.time}</span>
                                <span class="${cls}">[${log.type.toUpperCase()}]</span>
                                ${log.text}
                                <br><small style="color:#3b82f6;font-weight:600;">📸 Click to view</small>${btn}`;
                            ul.appendChild(li);
                        });
                    }
                }
            } catch (err) {
                videoStatus.textContent = "❌ Server not running.";
            }
        });
    }

    // ── LOGS MODAL ────────────────────────────────────────────────────────────
    const viewLogsBtn  = document.getElementById("viewLogsBtn");
    const logsModal    = document.getElementById("logsModal");
    const closeLogsBtn = document.getElementById("closeLogsBtn");
    const logsTableBody= document.getElementById("logsTableBody");

    // Rebuild the full logs table from globalSessionLogs every time modal opens
    // This ensures helmet/behavior/driver violations from uploads AND
    // live crash alerts all appear together in one unified table
    function rebuildLogsTable() {
        if (!logsTableBody) return;
        logsTableBody.innerHTML = "";

        if (globalSessionLogs.length === 0) {
            logsTableBody.innerHTML =
                "<tr><td colspan='4' style='text-align:center;color:#64748b;padding:2rem;'>No violations recorded this session.</td></tr>";
            return;
        }

        globalSessionLogs.forEach(log => {
            const tr  = document.createElement("tr");
            const cls = log.type === "crash"    ? "tag-crash"
                      : log.type === "behavior" ? "tag-behavior"
                      : log.type === "driver"   ? "tag-behavior"
                      : "tag-helmet";

            const typeLabel = (log.type || "unknown").toUpperCase();

            // WhatsApp dispatch button only for crashes
            const actionHtml = log.type === "crash" ? `
                <br>
                <button onclick="sendWhatsAppSOS('${log.time}','${(log.text||'').replace(/'/g,"\'")}','${log.image||''}','${log.lat||''}','${log.lon||''}')"
                    style="background:#25D366;color:white;border:none;padding:5px 12px;
                           border-radius:4px;cursor:pointer;margin-top:6px;font-weight:bold;font-size:0.82rem;">
                    💬 Verify & Dispatch Ambulance
                </button>` : "";

            // Maps link for crashes with GPS
            const mapsHtml = log.maps_link && log.maps_link !== "Location unavailable" ? `
                <br><a href="${log.maps_link}" target="_blank"
                    style="font-size:0.8rem;color:#3b82f6;text-decoration:none;">
                    📍 View on Map
                </a>` : "";

            // Evidence image
            const imgHtml = log.image ? `
                <a href="${log.image}" target="_blank">
                    <img src="${log.image}"
                         style="width:90px;border-radius:4px;border:1px solid #334155;
                                cursor:pointer;display:block;"
                         title="Click to view full evidence">
                </a>` : `<span style="color:#475569;font-size:0.8rem;">No image</span>`;

            tr.innerHTML = `
                <td style="font-weight:600;white-space:nowrap;">${log.time || '—'}</td>
                <td><span class="${cls}">[${typeLabel}]</span></td>
                <td>${log.text || '—'}${mapsHtml}${actionHtml}</td>
                <td>${imgHtml}</td>`;

            logsTableBody.appendChild(tr);
        });
    }

    if (viewLogsBtn && logsModal) {
        viewLogsBtn.addEventListener("click", (e) => {
            e.preventDefault();
            rebuildLogsTable();   // always rebuild fresh from globalSessionLogs
            logsModal.style.display = "block";
        });
        closeLogsBtn.addEventListener("click", () => logsModal.style.display = "none");
        window.addEventListener("click", (e) => {
            if (e.target === logsModal) logsModal.style.display = "none";
        });
    }

}); // end DOMContentLoaded


// ── WHATSAPP SOS (global) ─────────────────────────────────────────────────────
async function sendWhatsAppSOS(time, text, image_url, lat, lon) {
    const confirmed = confirm(
        "⚠️ CONFIRM DISPATCH\n\nYou are about to send an emergency WhatsApp alert.\n\n" +
        "Incident: " + text + "\n\nAre you sure this is a real accident?"
    );
    if (!confirmed) return;

    const btn = event.target;
    const orig = btn.innerHTML;
    btn.innerHTML = "⏳ Sending...";
    btn.disabled  = true;

    // Extract coords from text if not passed directly
    let finalLat = lat || null, finalLon = lon || null;
    if (!finalLat) {
        const m = text.match(/([-\d.]+),\s*([-\d.]+)/);
        if (m) { finalLat = m[1]; finalLon = m[2]; }
    }

    try {
        const res  = await fetch("http://127.0.0.1:5000/send_whatsapp", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ time, text, image_url, lat: finalLat, lon: finalLon })
        });
        const data = await res.json();
        if (res.ok) {
            btn.innerHTML         = "✅ Sent!";
            btn.style.background  = "#16a34a";
            setTimeout(() => { btn.innerHTML = orig; btn.style.background = "#25D366"; btn.disabled = false; }, 4000);
        } else {
            btn.innerHTML = "❌ Failed";
            btn.style.background = "#dc2626";
            btn.disabled = false;
            alert("WhatsApp Error: " + (data.error || "Unknown"));
        }
    } catch {
        btn.innerHTML = orig;
        btn.disabled  = false;
        alert("❌ Cannot connect to server.");
    }
}