from flask import Flask, request, jsonify, send_file, send_from_directory
from flask_cors import CORS
import os
import sqlite3
from werkzeug.security import check_password_hash
from core_engine import DualEngine
from twilio.rest import Client

app = Flask(__name__)
# Enable CORS so the frontend can talk to the backend without security blocks
CORS(app) 

engine = DualEngine()
os.makedirs("input_video", exist_ok=True)

# ==========================================
# 1. DATABASE & LOGIN API
# ==========================================
def get_db_connection():
    conn = sqlite3.connect('guardian.db')
    conn.row_factory = sqlite3.Row # Lets us access columns by name
    return conn

@app.route('/login', methods=['POST'])
def login():
    data = request.get_json()
    username = data.get('username')
    password = data.get('password')

    try:
        conn = get_db_connection()
        user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        conn.close()

        # Verify user exists and password matches the hash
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
    print("📥 [1] SERVER HIT: Received a request from the dashboard!")
    
    if 'video' not in request.files:
        return jsonify({"error": "No video file provided"}), 400
        
    file = request.files['video']
    # --- NEW: Catch the camera type from the frontend ---
    camera_type = request.form.get('camera_type', 'exterior') 
    
    save_path = os.path.join("input_video", "temp_upload.mp4")
    
    try:
        file.save(save_path)
        print(f"💾 [2] FILE SAVED: Successfully saved to {save_path}")
    except Exception as e:
        print(f"❌ [ERROR] Could not save the file: {e}")
        return jsonify({"error": "Failed to save file"}), 500
    
    print(f"🚀 [3] HANDING OFF TO AI ENGINE (Mode: {camera_type.upper()})...")
    try:
        output_file_path, logs, stats = engine.process_video(save_path, camera_type)
        print(f"🎉 [4] AI FINISHED! Generated {len(logs)} logs.")
        
        # --- NEW: Only send a video URL if a video was actually saved ---
        final_video_url = "http://127.0.0.1:5000/get_video" if output_file_path else None
        
        return jsonify({
            "message": "Success", 
            "video_url": final_video_url, # Pass the dynamic URL
            "logs": logs,
            "stats": stats 
        }), 200
    
    except Exception as e:
        print(f"❌ [FATAL AI ERROR] The engine crashed: {e}")
        return jsonify({"error": "AI Processing failed"}), 500

# ==========================================
# 3. FILE SERVING APIS
# ==========================================
@app.route('/get_video')
def get_video():
    # We must explicitly tell it to look for the .webm file and send the correct mimetype!
    video_path = os.path.join("output", "processed_video.webm")
    
    if os.path.exists(video_path):
        return send_file(video_path, mimetype='video/webm')
    else:
        return "Video processing failed or not found", 404

@app.route('/frames/<filename>')
def get_frame(filename):
    return send_file(os.path.join("output", "frames", filename), mimetype='image/jpeg')

@app.route('/behavior/<filename>')
def get_behavior_frame(filename):
    return send_file(os.path.join("output", "behavior", filename), mimetype='image/jpeg')

@app.route('/screenshots/<path:filename>')
def serve_screenshots(filename):
    # This tells Flask exactly where to find the driver violation images!
    return send_file(os.path.join("output", "screenshots", filename), mimetype='image/jpeg')

# ==========================================
# 4. WHATSAPP SOS API (TWILIO & CLOUD UPLOAD)
# ==========================================
from twilio.rest import Client
import requests
import os

@app.route('/send_whatsapp', methods=['POST'])
def send_whatsapp():
    data = request.get_json()
    time_str = data.get('time')
    text_desc = data.get('text')
    image_url = data.get('image_url')

    # 1. Figure out where the image is saved locally on your laptop
    filename = image_url.split('/')[-1]
    if "frames" in image_url:
        local_path = os.path.join("output", "frames", filename)
    else:
        local_path = os.path.join("output", "behavior", filename)

    # 2. Upload to a free public cloud so Twilio and WhatsApp can see it
    public_image_url = image_url 
    try:
        print(f"☁️ Uploading {filename} to cloud for WhatsApp...")
        with open(local_path, 'rb') as f:
            # Catbox.moe is a free, anonymous file host perfect for quick API uploads
            res = requests.post("https://catbox.moe/user/api.php", 
                                data={"reqtype": "fileupload"}, 
                                files={"fileToUpload": f})
        if res.status_code == 200:
            public_image_url = res.text.strip()
            print(f"✅ Cloud Upload Success: {public_image_url}")
    except Exception as e:
        print(f"⚠️ Cloud upload failed: {e}")

    # --- YOUR TWILIO CREDENTIALS GO HERE ---
    TWILIO_SID = 'ACb67473fa4f001432081e4d08be26b28c' # <-- Put your REAL SID here
    TWILIO_AUTH_TOKEN = 'aa6e79a0f0f1b8498bd3610d12d68609'   # <-- Put your REAL Token here
    FROM_NUMBER = 'whatsapp:+14155238886'   # Keep Twilio Sandbox Number
    TO_NUMBER = 'whatsapp:+916381792448'    # <-- Put your REAL Phone Number here

    try:
        client = Client(TWILIO_SID, TWILIO_AUTH_TOKEN)
        
        # Format the SOS Message
        msg_body = f"🚨 *URGENT: CRASH VERIFIED BY DISPATCH* 🚨\n\n*Time:* {time_str}\n*Details:* {text_desc}\n\n_Please dispatch immediately._"
        
        # 3. Send message WITH the image directly inside the chat!
        message = client.messages.create(
            body=msg_body,
            media_url=[public_image_url], # <--- THIS IS THE MAGIC LINE! It attaches the photo.
            from_=FROM_NUMBER,
            to=TO_NUMBER
        )
        print(f"📲 WhatsApp SOS Sent! SID: {message.sid}")
        return jsonify({"message": "WhatsApp sent successfully!"}), 200
        
    except Exception as e:
        print(f"❌ Twilio Error: {e}")
        return jsonify({"error": str(e)}), 500
    
if __name__ == '__main__':
    print("🚀 Server Running on http://127.0.0.1:5000")
    app.run(debug=True, port=5000)