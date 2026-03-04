// ============================================================
// GUARDIAN — Edge AI Bus Client
// Two independent pipelines:
//   1. VIDEO STREAM  → raw JPEG to server every 100ms (smooth display)
//   2. CRASH DETECT  → TF.js COCO-SSD + physics detector on-device
//                      sends ONE alert packet to server on crash
// ============================================================

// ── CONFIG ──────────────────────────────────────────────────
const SERVER_URL    = window.location.origin;
const STREAM_FPS    = 10;           // raw video stream to dashboard
const AI_FPS        = 5;            // COCO-SSD detection rate
const STREAM_WIDTH  = 480;          // stream resolution (width)
const AI_WIDTH      = 320;          // AI inference resolution (smaller = faster)

// ── PHYSICS DETECTOR THRESHOLDS ─────────────────────────────
const MIN_PEAK_SPEED     = 4.0;     // px/frame — must have been moving
const STOP_RATIO         = 0.30;    // current speed < 30% of peak = stopped
const MIN_APPROACH_SPEED = 3.0;
const CONVERGENCE_DOT    = 30;
const STILL_SPEED        = 2.5;     // px/frame — counts as stationary
const STILL_FRAMES_NEED  = 6;       // consecutive still frames needed
const SMOOTH_WINDOW      = 6;       // frames to average speed over
const MIN_HISTORY        = 4;
const MAX_PAIR_DIST      = 400;     // px — max distance to evaluate pair
const CRASH_COOLDOWN_MS  = 8000;    // don't re-alert within 8s

// ── READ BUS ID FROM URL ─────────────────────────────────────
const params = new URLSearchParams(window.location.search);
const BUS_ID = params.get('id') || 'bus_1';
document.getElementById('busBadge').textContent =
    BUS_ID.replace('_', ' ').toUpperCase();

// ── DOM ──────────────────────────────────────────────────────
const video        = document.getElementById('video');
const overlay      = document.getElementById('overlay');
const ctx          = overlay.getContext('2d');
const connLabel    = document.getElementById('connLabel');
const connPill     = document.getElementById('connPill');
const gpsLabel     = document.getElementById('gpsLabel');
const aiLabel      = document.getElementById('aiLabel');
const crashOverlay = document.getElementById('crashOverlay');
const crashSub     = document.getElementById('crashSub');

// ── CANVASES ─────────────────────────────────────────────────
const streamCanvas  = document.createElement('canvas');
const streamCtx     = streamCanvas.getContext('2d');
const aiCanvas      = document.createElement('canvas');
const aiCtx         = aiCanvas.getContext('2d');

// ── STATE ────────────────────────────────────────────────────
let gpsLat = null, gpsLon = null;
let lastCrashTime = 0;
let confirmedCrashes = new Set();  // confirmed pair keys

// Per-track physics history
const posHistory   = {};   // track_id → [{x,y}, ...]
const spdHistory   = {};   // track_id → [speed, ...]
const stillCounter = {};   // track_id → int
const peakSpeed    = {};   // track_id → float

// ── SOCKET ───────────────────────────────────────────────────
const socket = io(SERVER_URL);

socket.on('connect', () => {
    connLabel.textContent = 'Connected';
    connPill.querySelector('.dot').classList.add('live');
});
socket.on('disconnect', () => {
    connLabel.textContent = 'Reconnecting...';
    connPill.querySelector('.dot').classList.remove('live');
});

// ── GPS ──────────────────────────────────────────────────────
if (navigator.geolocation) {
    navigator.geolocation.watchPosition(pos => {
        gpsLat = pos.coords.latitude;
        gpsLon = pos.coords.longitude;
        gpsLabel.textContent = `${gpsLat.toFixed(4)}, ${gpsLon.toFixed(4)}`;
        socket.emit('gps_update', { bus_id: BUS_ID, lat: gpsLat, lon: gpsLon });
    }, err => {
        gpsLabel.textContent = 'GPS unavailable';
    }, { enableHighAccuracy: true, maximumAge: 2000 });
}

// ── CAMERA ───────────────────────────────────────────────────
navigator.mediaDevices.getUserMedia({
    video: { facingMode: 'environment', width: { ideal: 1280 }, height: { ideal: 720 } },
    audio: false
}).then(stream => {
    video.srcObject = stream;
    video.onloadedmetadata = () => {
        // Set canvas sizes
        const aspect = video.videoHeight / video.videoWidth;
        streamCanvas.width  = STREAM_WIDTH;
        streamCanvas.height = Math.round(STREAM_WIDTH * aspect);
        aiCanvas.width      = AI_WIDTH;
        aiCanvas.height     = Math.round(AI_WIDTH * aspect);
        overlay.width       = video.videoWidth;
        overlay.height      = video.videoHeight;

        startStreaming();
        loadAI();
    };
}).catch(err => {
    connLabel.textContent = 'Camera error: ' + err.message;
});

// ── PIPELINE 1: VIDEO STREAM ─────────────────────────────────
// Just compress and send. No AI. This is what the dashboard displays.
function startStreaming() {
    setInterval(() => {
        streamCtx.drawImage(video, 0, 0, streamCanvas.width, streamCanvas.height);
        const jpg = streamCanvas.toDataURL('image/jpeg', 0.45);
        socket.emit('video_frame', { bus_id: BUS_ID, image: jpg });
    }, 1000 / STREAM_FPS);
}

// ── PIPELINE 2: CRASH DETECTION (EDGE AI) ────────────────────
let cocoModel = null;

async function loadAI() {
    aiLabel.textContent = 'Loading AI...';
    try {
        cocoModel = await cocoSsd.load({ base: 'lite_mobilenet_v2' });
        aiLabel.textContent = 'AI Active';
        runDetectionLoop();
    } catch (e) {
        aiLabel.textContent = 'AI failed';
        console.error('COCO-SSD load error:', e);
    }
}

function runDetectionLoop() {
    let lastAiTime = 0;
    const interval = 1000 / AI_FPS;

    async function detect() {
        const now = Date.now();
        if (now - lastAiTime >= interval) {
            lastAiTime = now;

            // Draw video into small AI canvas
            aiCtx.drawImage(video, 0, 0, aiCanvas.width, aiCanvas.height);

            try {
                const predictions = await cocoModel.detect(aiCanvas);
                const scaleX = video.videoWidth  / aiCanvas.width;
                const scaleY = video.videoHeight / aiCanvas.height;

                // Filter to vehicles only (car, bus, truck, motorcycle)
                const vehicles = predictions
                    .filter(p => ['car','bus','truck','motorcycle'].includes(p.class)
                              && p.score > 0.35)
                    .map((p, i) => ({
                        track_id: assignTrackId(p, i),
                        cls:      p.class,
                        box: [
                            p.bbox[0] * scaleX,
                            p.bbox[1] * scaleY,
                            (p.bbox[0] + p.bbox[2]) * scaleX,
                            (p.bbox[1] + p.bbox[3]) * scaleY
                        ]
                    }));

                // Update physics and draw overlay
                drawDetections(vehicles);
                const crashResult = physicsDetect(vehicles);

                if (crashResult) {
                    triggerCrashAlert(crashResult, vehicles);
                }
            } catch(e) {
                // silent — detection errors shouldn't crash the stream
            }
        }
        requestAnimationFrame(detect);
    }
    requestAnimationFrame(detect);
}

// ── SIMPLE TRACKER ───────────────────────────────────────────
// COCO-SSD doesn't track IDs. We assign IDs by matching nearest box centroid.
const trackedBoxes = {};   // id → {cx, cy}
let nextId = 1;
const MATCH_DIST = 80;     // px — max distance to match same object

function assignTrackId(pred, fallbackIdx) {
    const cx = pred.bbox[0] + pred.bbox[2] / 2;
    const cy = pred.bbox[1] + pred.bbox[3] / 2;
    let bestId = null, bestDist = MATCH_DIST;

    for (const [id, pos] of Object.entries(trackedBoxes)) {
        const d = Math.hypot(cx - pos.cx, cy - pos.cy);
        if (d < bestDist) { bestDist = d; bestId = parseInt(id); }
    }

    if (bestId !== null) {
        trackedBoxes[bestId] = { cx, cy };
        return bestId;
    }
    const newId = nextId++;
    trackedBoxes[newId] = { cx, cy };
    return newId;
}

// ── PHYSICS DETECTOR ─────────────────────────────────────────
function center(box) {
    return [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2];
}
function dist(a, b) {
    return Math.hypot(a[0] - b[0], a[1] - b[1]);
}
function smoothSpeed(tid) {
    const h = (spdHistory[tid] || []).slice(-SMOOTH_WINDOW);
    return h.length ? h.reduce((a,b) => a+b, 0) / h.length : 0;
}
function velocityVec(tid) {
    const pos = posHistory[tid] || [];
    if (pos.length < 3) return [0, 0];
    const n = Math.min(4, pos.length - 1);
    let vx = 0, vy = 0;
    for (let i = pos.length - n; i < pos.length; i++) {
        vx += pos[i][0] - pos[i-1][0];
        vy += pos[i][1] - pos[i-1][1];
    }
    return [vx / n, vy / n];
}

function updateKinematics(tid, box) {
    const [cx, cy] = center(box);
    if (!posHistory[tid]) { posHistory[tid] = []; spdHistory[tid] = []; stillCounter[tid] = 0; peakSpeed[tid] = 0; }

    const pos = posHistory[tid];
    if (pos.length > 0) {
        const spd = dist([cx, cy], pos[pos.length - 1]);
        spdHistory[tid].push(spd);
        if (spdHistory[tid].length > 30) spdHistory[tid].shift();
        peakSpeed[tid] = Math.max(peakSpeed[tid], spd);
        if (spd < STILL_SPEED) stillCounter[tid]++;
        else stillCounter[tid] = Math.max(0, stillCounter[tid] - 1);
    }
    pos.push([cx, cy]);
    if (pos.length > 30) pos.shift();
}

function sigConverge(id1, box1, id2, box2) {
    if ((posHistory[id1]||[]).length < MIN_HISTORY) return false;
    if ((posHistory[id2]||[]).length < MIN_HISTORY) return false;
    if (Math.max(smoothSpeed(id1), smoothSpeed(id2)) < MIN_APPROACH_SPEED) return false;
    const c1 = center(box1), c2 = center(box2);
    const v1 = velocityVec(id1), v2 = velocityVec(id2);
    const d12 = [c2[0]-c1[0], c2[1]-c1[1]];
    const d21 = [c1[0]-c2[0], c1[1]-c2[1]];
    const dot1 = v1[0]*d12[0] + v1[1]*d12[1];
    const dot2 = v2[0]*d21[0] + v2[1]*d21[1];
    return dot1 > CONVERGENCE_DOT || dot2 > CONVERGENCE_DOT;
}
function sigStop(tid) {
    if ((spdHistory[tid]||[]).length < MIN_HISTORY) return false;
    if (peakSpeed[tid] < MIN_PEAK_SPEED) return false;
    return smoothSpeed(tid) < peakSpeed[tid] * STOP_RATIO;
}
function sigStill(tid) {
    return (stillCounter[tid]||0) >= STILL_FRAMES_NEED && peakSpeed[tid] >= MIN_PEAK_SPEED;
}

function physicsDetect(vehicles) {
    // Update kinematics for all detections
    vehicles.forEach(v => updateKinematics(v.track_id, v.box));

    for (let i = 0; i < vehicles.length; i++) {
        for (let j = i + 1; j < vehicles.length; j++) {
            const v1 = vehicles[i], v2 = vehicles[j];
            const id1 = v1.track_id, id2 = v2.track_id;
            const key = [id1, id2].sort().join('-');
            if (confirmedCrashes.has(key)) continue;

            const c1 = center(v1.box), c2 = center(v2.box);
            if (dist(c1, c2) > MAX_PAIR_DIST) continue;

            const conv  = sigConverge(id1, v1.box, id2, v2.box);
            const stop  = sigStop(id1) || sigStop(id2);
            const still = sigStill(id1) || sigStill(id2);
            const total = [conv, stop, still].filter(Boolean).length;

            if (total >= 2) {
                confirmedCrashes.add(key);
                return { id1, id2, signals: { conv, stop, still } };
            }
        }
    }
    return null;
}

// ── DRAW DETECTIONS ON OVERLAY ────────────────────────────────
function drawDetections(vehicles) {
    ctx.clearRect(0, 0, overlay.width, overlay.height);
    vehicles.forEach(v => {
        const [x1, y1, x2, y2] = v.box;
        const crashed = [...confirmedCrashes].some(k => k.includes(String(v.track_id)));
        ctx.strokeStyle = crashed ? '#ef4444' : '#00ff88';
        ctx.lineWidth   = crashed ? 2.5 : 1.5;
        ctx.strokeRect(x1, y1, x2-x1, y2-y1);
        ctx.fillStyle = crashed ? '#ef4444' : '#00ff88';
        ctx.font = '11px monospace';
        ctx.fillText(`${v.cls} #${v.track_id}`, x1 + 3, y1 - 4);
    });
}

// ── CRASH ALERT ───────────────────────────────────────────────
function triggerCrashAlert(result, vehicles) {
    const now = Date.now();
    if (now - lastCrashTime < CRASH_COOLDOWN_MS) return;
    lastCrashTime = now;

    // Capture screenshot of current frame
    streamCtx.drawImage(video, 0, 0, streamCanvas.width, streamCanvas.height);
    const screenshot = streamCanvas.toDataURL('image/jpeg', 0.8);

    // Build alert packet
    const alert = {
        bus_id:    BUS_ID,
        type:      'crash',
        time:      new Date().toLocaleTimeString(),
        text:      `[${BUS_ID.toUpperCase()}] Crash Detected — IDs: ${result.id1}, ${result.id2}`,
        image_b64: screenshot,
        lat:       gpsLat,
        lon:       gpsLon,
        maps_link: gpsLat
            ? `https://www.google.com/maps?q=${gpsLat.toFixed(5)},${gpsLon.toFixed(5)}`
            : 'Location unavailable',
        signals:   result.signals
    };

    // Send to server
    socket.emit('crash_alert', alert);
    console.log('🚨 Crash alert sent:', alert);

    // Show crash overlay on phone screen
    crashSub.textContent = `IDs ${result.id1} & ${result.id2} — Alerting dispatch...`;
    crashOverlay.classList.add('visible');
    setTimeout(() => crashOverlay.classList.remove('visible'), 4000);
}