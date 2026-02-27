from flask import Flask, request, Response, jsonify, send_file
from flask_cors import CORS
import os
from core_engine import DualEngine

app = Flask(__name__)
CORS(app) 

engine = DualEngine()
os.makedirs("input_video", exist_ok=True)

@app.route('/upload_video', methods=['POST'])
def upload_video():
    print("\n" + "="*50)
    print("📥 [1] SERVER HIT: Received a request from the dashboard!")
    
    if 'video' not in request.files:
        print("❌ [ERROR] The browser didn't send a file named 'video'!")
        return jsonify({"error": "No video file provided"}), 400
        
    file = request.files['video']
    print(f"📎 [2] FILE RECEIVED: Name: {file.filename}")
    
    save_path = os.path.join("input_video", "temp_upload.mp4")
    
    try:
        file.save(save_path)
        print(f"💾 [3] FILE SAVED: Successfully saved to {save_path}")
    except Exception as e:
        print(f"❌ [ERROR] Could not save the file to disk: {e}")
        return jsonify({"error": "Failed to save file"}), 500
    
    print("🚀 [4] HANDING OFF TO AI ENGINE...")
    try:
        # UPDATED: Process the entire video and get BOTH the video path and the violation logs
        output_file_path, logs = engine.process_video(save_path)
        print(f"🎉 [5] AI FINISHED! Output at: {output_file_path} | Generated {len(logs)} logs.")
        
        # UPDATED: Send the logs back to the frontend dashboard
        return jsonify({
            "message": "Success", 
            "video_url": "http://127.0.0.1:5000/get_video",
            "logs": logs
        }), 200
        
    except Exception as e:
        print(f"❌ [FATAL AI ERROR] The engine crashed: {e}")
        return jsonify({"error": "AI Processing failed"}), 500

@app.route('/get_video')
def get_video():
    # Send the finished MP4 video to the browser
    return send_file("output/processed_video.mp4", mimetype='video/mp4')

# NEW ROUTE: Serve the evidence screenshots to the frontend
@app.route('/frames/<filename>')
def get_frame(filename):
    return send_file(os.path.join("output", "frames", filename), mimetype='image/jpeg')

if __name__ == '__main__':
    print("🚀 Server Running on http://127.0.0.1:5000")
    app.run(debug=True, port=5000)