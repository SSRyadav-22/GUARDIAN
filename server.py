from flask import Flask, render_template, request, jsonify, send_file, Response
from flask_cors import CORS
from flask_socketio import SocketIO
from werkzeug.security import check_password_hash
from core_engine import DualEngine
from twilio.rest import Client
import os, cv2, sqlite3, base64, numpy as np, time
from datetime import datetime

app      = Flask(__name__)
CORS(app)
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='threading')
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

BUS_IDS = ["bus_1", "bus_2", "bus_3", "bus_4"]

# Last known frame per bus (base64 string) — only kept for display push
bus_last_frame = {bid: None for bid in BUS_IDS}

# Shared engine for recorded video uploads
engine = DualEngine()
os.makedirs("input_video", exist_ok=True)
os.makedirs(os.path.join(BASE_DIR, "output", "frames"), exist_ok=True)

# ─────────────────────────────────────────────────────────────────────────────
# PIPELINE 1: VIDEO RELAY — dumb pipe, zero AI
# Phone sends raw JPEG → server immediately forwards to dashboard
# No decode, no YOLO, no numpy. Just relay.
# ─────────────────────────────────────────────────────────────────────────────
@socketio.on('video_frame')
def handle_video_frame(data):
    """Phone sends { bus_id, image }. We relay straight to dashboard."""
    bid = data.get('bus_id', 'bus_1')
    if bid not in BUS_IDS:
        return
    bus_last_frame[bid] = data['image']
    # Relay immediately — no processing
    socketio.emit('bus_frame', {'bus_id': bid, 'image': data['image']})


# ─────────────────────────────────────────────────────────────────────────────
# PIPELINE 2: CRASH ALERT — edge AI detected crash on phone
# Phone sends { bus_id, image_b64, lat, lon, time, text, maps_link }
# Server saves screenshot, emits to dashboard
# ─────────────────────────────────────────────────────────────────────────────
@socketio.on('crash_alert')
def handle_crash_alert(data):
    """Phone detected crash via edge AI. Save screenshot, forward to dashboard."""
    bid = data.get('bus_id', 'bus_1')
    print(f"\n🚨 CRASH ALERT from [{bid}]")

    # Save screenshot from base64
    image_url = None
    img_b64 = data.get('image_b64', '')
    if img_b64 and ',' in img_b64:
        try:
            raw     = base64.b64decode(img_b64.split(',')[1])
            np_arr  = np.frombuffer(raw, np.uint8)
            frame   = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
            if frame is not None:
                ts       = int(time.time())
                img_name = f"crash_{bid}_{ts}.jpg"
                save_path = os.path.join(BASE_DIR, "output", "frames", img_name)
                cv2.imwrite(save_path, frame)
                image_url = f"http://127.0.0.1:5000/frames/{img_name}"
                print(f"   Screenshot saved: {img_name}")
        except Exception as e:
            print(f"   ⚠️ Screenshot save failed: {e}")

    # Build alert packet for dashboard
    alert = {
        "bus_id":    bid,
        "time":      data.get('time', datetime.now().strftime('%H:%M:%S')),
        "type":      "crash",
        "text":      data.get('text', f'[{bid.upper()}] Crash Detected'),
        "maps_link": data.get('maps_link', 'Location unavailable'),
        "image":     image_url or '',
        "lat":       data.get('lat'),
        "lon":       data.get('lon'),
    }
    socketio.emit('live_crash_alert', alert)
    print(f"   Forwarded to dashboard ✅")


# ─────────────────────────────────────────────────────────────────────────────
# GPS UPDATE
# ─────────────────────────────────────────────────────────────────────────────
@socketio.on('gps_update')
def handle_gps(data):
    pass  # GPS is included in crash alerts — nothing to store here


# ─────────────────────────────────────────────────────────────────────────────
# AUTH
# ─────────────────────────────────────────────────────────────────────────────
def get_db():
    conn = sqlite3.connect('guardian.db')
    conn.row_factory = sqlite3.Row
    return conn

@app.route('/login', methods=['POST'])
def login():
    data = request.get_json()
    try:
        conn = get_db()
        user = conn.execute('SELECT * FROM users WHERE username=?',
                             (data.get('username'),)).fetchone()
        conn.close()
        if user and check_password_hash(user['password'], data.get('password','')):
            return jsonify({"message": "Login successful", "role": user['role']}), 200
        return jsonify({"error": "Invalid credentials"}), 401
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ─────────────────────────────────────────────────────────────────────────────
# RECORDED VIDEO UPLOAD (helmet / behavior / driver modes)
# ─────────────────────────────────────────────────────────────────────────────
@app.route('/upload_video', methods=['POST'])
def upload_video():
    if 'video' not in request.files:
        return jsonify({"error": "No video"}), 400
    file        = request.files['video']
    camera_type = request.form.get('camera_type', 'exterior_recorded')
    save_path   = os.path.join("input_video", "temp_upload.mp4")
    file.save(save_path)
    try:
        out_path, logs, stats = engine.process_video(save_path, camera_type)
        return jsonify({
            "message":   "Success",
            "video_url": "http://127.0.0.1:5000/get_video" if out_path else None,
            "logs":      logs,
            "stats":     stats
        }), 200
    except Exception as e:
        print(f"❌ AI Error: {e}")
        import traceback; traceback.print_exc()
        return jsonify({"error": str(e)}), 500


# ─────────────────────────────────────────────────────────────────────────────
# LIVE BUS PAGE
# ─────────────────────────────────────────────────────────────────────────────
@app.route('/live_bus')
def live_bus():
    return render_template('mobile_stream.html')


# ─────────────────────────────────────────────────────────────────────────────
# VIDEO STREAMING (processed recorded video)
# ─────────────────────────────────────────────────────────────────────────────
@app.route('/get_video')
def get_video():
    for name in ["processed_video_final.mp4", "processed_video.mp4"]:
        p = os.path.join(BASE_DIR, "output", name)
        if os.path.exists(p):
            video_path = p
            break
    else:
        return "Video not found", 404

    size  = os.path.getsize(video_path)
    rng   = request.headers.get('Range')
    start, end = 0, size - 1
    if rng:
        parts = rng.replace('bytes=', '').split('-')
        if parts[0]: start = int(parts[0])
        if parts[1]: end   = int(parts[1])
    length = end - start + 1
    with open(video_path, 'rb') as f:
        f.seek(start); chunk = f.read(length)
    resp = Response(chunk, 206, mimetype='video/mp4', direct_passthrough=True)
    resp.headers.add('Content-Range',  f'bytes {start}-{end}/{size}')
    resp.headers.add('Accept-Ranges',  'bytes')
    resp.headers.add('Content-Length', str(length))
    return resp


# ─────────────────────────────────────────────────────────────────────────────
# FILE SERVING
# ─────────────────────────────────────────────────────────────────────────────
@app.route('/frames/<filename>')
def get_frame(filename):
    p = os.path.join(BASE_DIR, "output", "frames", filename)
    return send_file(p, mimetype='image/jpeg') if os.path.exists(p) else ("Not found", 404)

@app.route('/behavior/<filename>')
def get_behavior(filename):
    p = os.path.join(BASE_DIR, "output", "behavior", filename)
    return send_file(p, mimetype='image/jpeg') if os.path.exists(p) else ("Not found", 404)

@app.route('/screenshots/<path:filename>')
def get_screenshot(filename):
    p = os.path.join(BASE_DIR, "output", "screenshots", filename)
    return send_file(p, mimetype='image/jpeg') if os.path.exists(p) else ("Not found", 404)

# Serve mobile_stream.css and mobile_stream.js from templates folder
@app.route('/mobile_stream.css')
def mobile_css():
    return send_file(os.path.join(BASE_DIR, "templates", "mobile_stream.css"),
                     mimetype='text/css')

@app.route('/mobile_stream.js')
def mobile_js():
    return send_file(os.path.join(BASE_DIR, "templates", "mobile_stream.js"),
                     mimetype='application/javascript')


# ─────────────────────────────────────────────────────────────────────────────
# WHATSAPP SOS
# ─────────────────────────────────────────────────────────────────────────────
@app.route('/send_whatsapp', methods=['POST'])
def send_whatsapp():
    import requests as req_lib, re
    data      = request.get_json()
    time_str  = data.get('time', '')
    text_desc = data.get('text', '')
    image_url = data.get('image_url', '')
    lat       = data.get('lat')
    lon       = data.get('lon')

    now         = datetime.now()
    readable_ts = now.strftime("%d/%m/%Y %H:%M:%S")
    ref_id      = now.strftime("%d%m%Y %H%M %S")

    if lat and lon:
        try:
            maps_link    = f"https://www.google.com/maps?q={float(lat):.6f},{float(lon):.6f}"
            location_str = f"📍 *Location:* {float(lat):.6f}, {float(lon):.6f}\n🗺 {maps_link}"
        except Exception:
            location_str = "📍 *Location:* Not available"
    else:
        m = re.search(r'([-\d.]+),\s*([-\d.]+)', text_desc)
        location_str = (f"📍 *Location:* {m.group(1)}, {m.group(2)}\n"
                        f"🗺 https://www.google.com/maps?q={m.group(1)},{m.group(2)}") \
                       if m else "📍 *Location:* Not available"

    public_image_url = None
    if image_url:
        filename   = image_url.split('/')[-1]
        local_path = os.path.join(BASE_DIR, "output", "frames", filename)
        try:
            with open(local_path, 'rb') as f:
                res = req_lib.post("https://catbox.moe/user/api.php",
                                   data={"reqtype": "fileupload"},
                                   files={"fileToUpload": f}, timeout=15)
            if res.status_code == 200 and res.text.strip().startswith("http"):
                public_image_url = res.text.strip()
        except Exception as e:
            print(f"⚠️ Upload failed: {e}")

    msg = (f"🚨 *GUARDIAN ALERT — CRASH VERIFIED* 🚨\n"
           f"{'━'*30}\n"
           f"🕐 *Timestamp:* {readable_ts}\n"
           f"🔢 *Ref ID:* {ref_id}\n"
           f"{'━'*30}\n"
           f"📋 *Details:* {text_desc}\n"
           f"🎬 *Video Time:* {time_str}\n"
           f"{'━'*30}\n"
           f"{location_str}\n"
           f"{'━'*30}\n"
           f"⚠️ _Verified by dispatch. Please respond immediately._")

    try:
        client = Client('ACb67473fa4f001432081e4d08be26b28c',
                        'aa6e79a0f0f1b8498bd3610d12d68609')
        kw = dict(body=msg, from_='whatsapp:+14155238886', to='whatsapp:+916381792448')
        if public_image_url:
            kw['media_url'] = [public_image_url]
        msg_obj = client.messages.create(**kw)
        return jsonify({"message": "Sent!", "sid": msg_obj.sid}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == '__main__':
    os.makedirs(app.config.get('UPLOAD_FOLDER', 'uploads'), exist_ok=True)
    print("🚀 GUARDIAN Server starting (Edge AI mode)...")
    print("   Video relay: dumb pipe — zero YOLO on server")
    print("   Crash detection: runs on each phone independently")
    socketio.run(app, debug=True, host='0.0.0.0', port=5000)