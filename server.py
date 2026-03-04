from flask import Flask, render_template, request, jsonify, send_file, send_from_directory, Response
from werkzeug.utils import secure_filename
from flask_cors import CORS
import os
import cv2
import sqlite3
import base64
import numpy as np
import threading
import time
from werkzeug.security import check_password_hash
from core_engine import DualEngine
from twilio.rest import Client
from flask_socketio import SocketIO, emit

# ✅ FIX: Absolute base directory so file serving works regardless of launch folder
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
CORS(app)
socketio = SocketIO(app, cors_allowed_origins="*")
app.config['UPLOAD_FOLDER'] = 'uploads'
engine = DualEngine()
os.makedirs("input_video", exist_ok=True)

# ==========================================
# LIVE STREAM GLOBALS
# ==========================================
latest_frame_data = None
latest_bus_gps    = {"lat": None, "lon": None}
last_processed_image = None
last_alert_data      = None

# ==========================================
# THREAD 1: AI WORKER
# ==========================================
def background_ai_loop():
    global latest_frame_data, latest_bus_gps
    global last_processed_image, last_alert_data

    print("🤖 Background AI Thread Started!")
    AI_EVERY_N_FRAMES = 3
    frame_counter = 0

    while True:
        if latest_frame_data is not None:
            try:
                frame_b64         = latest_frame_data
                latest_frame_data = None

                # ✅ FIX 1: Validate base64 string before decoding
                # ngrok sometimes sends partial frames over slow connections
                if ',' not in frame_b64:
                    socketio.sleep(0.05)
                    continue

                image_data = frame_b64.split(",")[1]

                # Pad base64 if needed (incomplete packet fix)
                missing_padding = len(image_data) % 4
                if missing_padding:
                    image_data += '=' * (4 - missing_padding)

                decoded_data = base64.b64decode(image_data)

                # ✅ FIX 2: Check decoded bytes are non-empty before imdecode
                if len(decoded_data) < 100:
                    socketio.sleep(0.05)
                    continue

                np_data = np.frombuffer(decoded_data, np.uint8)
                frame   = cv2.imdecode(np_data, cv2.IMREAD_COLOR)

                # ✅ FIX 3: Check frame decoded successfully
                if frame is None or frame.size == 0:
                    socketio.sleep(0.05)
                    continue

                frame_counter += 1

                if frame_counter % AI_EVERY_N_FRAMES == 0:
                    processed_frame, alert_data = engine.process_live_frame(
                        frame, latest_bus_gps
                    )
                    _, buffer = cv2.imencode(
                        '.jpg', processed_frame,
                        [cv2.IMWRITE_JPEG_QUALITY, 60]
                    )
                    last_processed_image = (
                        "data:image/jpeg;base64,"
                        + base64.b64encode(buffer).decode('utf-8')
                    )
                    last_alert_data = alert_data
                else:
                    _, buffer = cv2.imencode(
                        '.jpg', frame,
                        [cv2.IMWRITE_JPEG_QUALITY, 50]
                    )
                    last_processed_image = (
                        "data:image/jpeg;base64,"
                        + base64.b64encode(buffer).decode('utf-8')
                    )
                    last_alert_data = None

                if last_processed_image:
                    socketio.emit('admin_live_feed', {'image': last_processed_image})

                if last_alert_data:
                    socketio.emit('live_crash_alert', last_alert_data)

            except Exception as e:
                print(f"⚠️ AI Loop Error: {e}")

        socketio.sleep(0.05)

# ==========================================
# THREAD 2: DISPLAY PUSHER (smooth 10 FPS)
# ==========================================
def display_push_loop():
    global last_processed_image
    print("📺 Display Push Thread Started!")
    while True:
        if last_processed_image is not None:
            try:
                socketio.emit('admin_live_feed', {'image': last_processed_image})
            except Exception as e:
                print(f"⚠️ Display Push Error: {e}")
        socketio.sleep(0.1)

socketio.start_background_task(background_ai_loop)
socketio.start_background_task(display_push_loop)

# ==========================================
# 1. DATABASE & LOGIN API
# ==========================================
def get_db_connection():
    conn = sqlite3.connect('guardian.db')
    conn.row_factory = sqlite3.Row
    return conn

@app.route('/login', methods=['POST'])
def login():
    data     = request.get_json()
    username = data.get('username')
    password = data.get('password')
    try:
        conn = get_db_connection()
        user = conn.execute(
            'SELECT * FROM users WHERE username = ?', (username,)
        ).fetchone()
        conn.close()
        if user and check_password_hash(user['password'], password):
            print(f"🔐 Login Success: {username} (Role: {user['role']})")
            return jsonify({"message": "Login successful", "role": user['role']}), 200
        else:
            print(f"⚠️ Failed Login Attempt for: {username}")
            return jsonify({"error": "Invalid credentials"}), 401
    except Exception as e:
        print(f"❌ Database Error: {e}")
        return jsonify({"error": "Database error"}), 500

# ==========================================
# 2. VIDEO PROCESSING API
# ==========================================
@app.route('/upload_video', methods=['POST'])
def upload_video():
    print("\n" + "="*50)
    print("📥 [1] SERVER HIT: Received upload request!")

    if 'video' not in request.files:
        return jsonify({"error": "No video file provided"}), 400

    file        = request.files['video']
    camera_type = request.form.get('camera_type', 'exterior')
    save_path   = os.path.join("input_video", "temp_upload.mp4")

    try:
        file.save(save_path)
        print(f"💾 [2] FILE SAVED: {save_path}")
    except Exception as e:
        print(f"❌ Could not save file: {e}")
        return jsonify({"error": "Failed to save file"}), 500

    print(f"🚀 [3] Handing off to AI Engine (Mode: {camera_type.upper()})...")
    try:
        output_file_path, logs, stats = engine.process_video(save_path, camera_type)
        print(f"🎉 [4] AI FINISHED! {len(logs)} logs generated.")
        final_video_url = "http://127.0.0.1:5000/get_video" if output_file_path else None
        return jsonify({
            "message":   "Success",
            "video_url": final_video_url,
            "logs":      logs,
            "stats":     stats
        }), 200
    except Exception as e:
        print(f"❌ [FATAL AI ERROR]: {e}")
        return jsonify({"error": "AI Processing failed"}), 500

# ==========================================
# 3. VIDEO STREAMING WITH RANGE SUPPORT
# ✅ FIX: Proper HTTP range requests so browser
#    can start playing before full download
# ==========================================
@app.route('/get_video')
def get_video():
    # Prefer the ffmpeg re-encoded version (browser compatible H.264)
    # Fall back to raw OpenCV output if ffmpeg wasn't available
    video_path = os.path.join(BASE_DIR, "output", "processed_video_final.mp4")
    if not os.path.exists(video_path):
        video_path = os.path.join(BASE_DIR, "output", "processed_video.mp4")
    if not os.path.exists(video_path):
        return "Video not found — processing may have failed", 404

    file_size = os.path.getsize(video_path)
    range_header = request.headers.get('Range', None)

    if not range_header:
        # No range request — send whole file
        return send_file(video_path, mimetype='video/mp4')

    # Parse Range header e.g. "bytes=0-1023"
    byte_start = 0
    byte_end   = file_size - 1

    range_match = range_header.replace('bytes=', '').split('-')
    if range_match[0]:
        byte_start = int(range_match[0])
    if range_match[1]:
        byte_end = int(range_match[1])

    length = byte_end - byte_start + 1

    with open(video_path, 'rb') as f:
        f.seek(byte_start)
        data = f.read(length)

    response = Response(
        data,
        206,  # Partial Content
        mimetype='video/mp4',
        direct_passthrough=True
    )
    response.headers.add('Content-Range',
                          f'bytes {byte_start}-{byte_end}/{file_size}')
    response.headers.add('Accept-Ranges', 'bytes')
    response.headers.add('Content-Length', str(length))
    return response

# ==========================================
# 4. LIVE STREAM ROUTES
# ==========================================
@app.route('/live_bus')
def live_bus():
    return render_template('mobile_stream.html')

@socketio.on('gps_update')
def handle_gps(data):
    global latest_bus_gps
    latest_bus_gps['lat'] = data['lat']
    latest_bus_gps['lon'] = data['lon']

@socketio.on('video_frame')
def handle_video_frame(data):
    global latest_frame_data
    latest_frame_data = data['image']

# ==========================================
# 5. FILE SERVING APIs
# ==========================================
@app.route('/frames/<filename>')
def get_frame(filename):
    path = os.path.join(BASE_DIR, "output", "frames", filename)
    if not os.path.exists(path):
        return f"Image not found: {filename}", 404
    return send_file(path, mimetype='image/jpeg')

@app.route('/behavior/<filename>')
def get_behavior_frame(filename):
    path = os.path.join(BASE_DIR, "output", "behavior", filename)
    if not os.path.exists(path):
        return f"Image not found: {filename}", 404
    return send_file(path, mimetype='image/jpeg')

@app.route('/screenshots/<path:filename>')
def serve_screenshots(filename):
    path = os.path.join(BASE_DIR, "output", "screenshots", filename)
    if not os.path.exists(path):
        return f"Image not found: {filename}", 404
    return send_file(path, mimetype='image/jpeg')

# ==========================================
# 6. WHATSAPP SOS API
# ==========================================
@app.route('/send_whatsapp', methods=['POST'])
def send_whatsapp():
    import requests as req_lib
    from datetime import datetime

    data      = request.get_json()
    time_str  = data.get('time', '')       # video timestamp e.g. "0:01:39"
    text_desc = data.get('text', '')
    image_url = data.get('image_url', '')
    lat       = data.get('lat', None)
    lon       = data.get('lon', None)

    # ── BUILD FORMATTED TIMESTAMP ─────────────────────────────────────────
    # Combine real wall-clock date with the video timestamp for full context
    now         = datetime.now()
    date_str    = now.strftime("%d%m%Y")   # DDMMYYYY
    time_hhmm   = now.strftime("%H%M")     # HHMM
    time_ss     = now.strftime("%S")       # SS
    full_ts     = f"{date_str} {time_hhmm} {time_ss}"   # e.g. 04032026 1623 47
    # Also keep a readable version for the message body
    readable_ts = now.strftime("%d/%m/%Y %H:%M:%S")

    # ── BUILD LOCATION STRING ─────────────────────────────────────────────
    if lat and lon:
        try:
            maps_link    = f"https://www.google.com/maps?q={float(lat):.6f},{float(lon):.6f}"
            location_str = f"📍 *Location:* {float(lat):.6f}, {float(lon):.6f}\n🗺 {maps_link}"
        except Exception:
            maps_link    = "Location unavailable"
            location_str = f"📍 *Location:* {maps_link}"
    else:
        # Try to extract from text_desc if it contains coords (live crash)
        import re
        coord_match = re.search(r'([-\d.]+),\s*([-\d.]+)', text_desc)
        if coord_match:
            lat_v = coord_match.group(1)
            lon_v = coord_match.group(2)
            maps_link    = f"https://www.google.com/maps?q={lat_v},{lon_v}"
            location_str = f"📍 *Location:* {lat_v}, {lon_v}\n🗺 {maps_link}"
        else:
            location_str = "📍 *Location:* Not available"

    # ── UPLOAD IMAGE TO PUBLIC CDN ────────────────────────────────────────
    public_image_url = None
    if image_url:
        filename   = image_url.split('/')[-1]
        local_path = (
            os.path.join("output", "frames", filename)
            if "frames" in image_url
            else os.path.join("output", "behavior", filename)
        )
        try:
            print(f"☁️ Uploading {filename} to cloud...")
            with open(local_path, 'rb') as f:
                res = req_lib.post(
                    "https://catbox.moe/user/api.php",
                    data={"reqtype": "fileupload"},
                    files={"fileToUpload": f},
                    timeout=15
                )
            if res.status_code == 200 and res.text.strip().startswith("http"):
                public_image_url = res.text.strip()
                print(f"✅ Cloud Upload: {public_image_url}")
            else:
                print(f"⚠️ Cloud upload returned unexpected response: {res.text}")
        except Exception as e:
            print(f"⚠️ Cloud upload failed: {e}")

    # ── BUILD WHATSAPP MESSAGE ────────────────────────────────────────────
    msg_body = (
        f"🚨 *GUARDIAN ALERT — CRASH VERIFIED* 🚨\n"
        f"{'━' * 30}\n"
        f"🕐 *Timestamp:* {readable_ts}\n"
        f"🔢 *Ref ID:* {full_ts}\n"
        f"{'━' * 30}\n"
        f"📋 *Details:* {text_desc}\n"
        f"🎬 *Video Time:* {time_str}\n"
        f"{'━' * 30}\n"
        f"{location_str}\n"
        f"{'━' * 30}\n"
        f"⚠️ _Verified by dispatch. Please respond immediately._"
    )

    TWILIO_SID        = 'ACb67473fa4f001432081e4d08be26b28c'
    TWILIO_AUTH_TOKEN = 'aa6e79a0f0f1b8498bd3610d12d68609'
    FROM_NUMBER       = 'whatsapp:+14155238886'
    TO_NUMBER         = 'whatsapp:+916381792448'

    try:
        client = Client(TWILIO_SID, TWILIO_AUTH_TOKEN)

        # Send with image if upload succeeded, otherwise text only
        create_kwargs = dict(
            body  = msg_body,
            from_ = FROM_NUMBER,
            to    = TO_NUMBER
        )
        if public_image_url:
            create_kwargs['media_url'] = [public_image_url]

        message = client.messages.create(**create_kwargs)
        print(f"📲 WhatsApp SOS Sent! SID: {message.sid}")
        return jsonify({"message": "WhatsApp sent successfully!", "sid": message.sid}), 200

    except Exception as e:
        print(f"❌ Twilio Error: {e}")
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    print("🚀 GUARDIAN Server starting...")
    socketio.run(app, debug=True, host='0.0.0.0', port=5000)