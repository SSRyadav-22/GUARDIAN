import cv2
import os
import pandas as pd
from datetime import timedelta
from ultralytics import YOLO
from accident_detector import AccidentDetector

# CONFIGURATION
VIDEO_PATH = "../input_video/dashcam_footage_2.mp4" 
MODEL_PATH = "../models/yolov8n.pt" 
OUTPUT_CSV = "../output/violation_log.csv"
OUTPUT_FRAMES = "../output/accident/"

# Ensure output directories exist
os.makedirs(OUTPUT_FRAMES, exist_ok=True)
# Ensure the output directory itself exists if the frames folder is nested
os.makedirs("../output", exist_ok=True) 

def main():
    print("🚀 Starting Smart Accident Logging Backend...")

    # Load Model
    model = YOLO(MODEL_PATH)
    detector = AccidentDetector(overlap_threshold=0.35)
    target_classes = [0, 1, 2, 3, 5, 7] 

    cap = cv2.VideoCapture(VIDEO_PATH)
    if not cap.isOpened():
        print(f"❌ ERROR: Could not open video at {VIDEO_PATH}")
        return

    fps = int(cap.get(cv2.CAP_PROP_FPS))
    if fps == 0: fps = 30 # Fallback

    frame_count = 0
    global_crashed_ids = set()
    log_data = []

    while cap.isOpened():
        ret, frame = cap.read()
        if not ret:
            break
            
        frame_count += 1

        # 1. RUN TRACKING
        results = model.track(frame, persist=True, classes=target_classes, verbose=False, conf=0.3)
        
        detections = []
        if results and results[0].boxes and results[0].boxes.id is not None:
            boxes = results[0].boxes
            track_ids = boxes.id.int().cpu().tolist()
            class_ids = boxes.cls.int().cpu().tolist()
            xyxys = boxes.xyxy.cpu().tolist()
            names = model.names

            for box, track_id, cls_id in zip(xyxys, track_ids, class_ids):
                detections.append({
                    'box': [int(b) for b in box],
                    'cls_id': cls_id,
                    'track_id': track_id,
                    'label': names[cls_id]
                })

        # 2. RUN ACCIDENT LOGIC
        # We pass a COPY of the frame so the detector can draw boxes on it for the screenshot
        display_frame = frame.copy()
        display_frame, accident_detected, new_crashed_ids = detector.detect(display_frame, detections)
        
        # 3. SMART SCREENSHOT & LOGGING LOGIC
        if accident_detected:
            # Check if this is a NEW crash (are there any IDs we haven't logged yet?)
            new_unique_crashes = new_crashed_ids - global_crashed_ids
            
            if new_unique_crashes:
                # 1. Get exact timestamp
                seconds = frame_count / fps
                timestamp = str(timedelta(seconds=seconds)).split(".")[0]
                
                # 2. Save the Screenshot
                crash_id_str = "_".join(map(str, new_unique_crashes))
                img_name = f"crash_{crash_id_str}_{frame_count}.jpg"
                img_path = os.path.join(OUTPUT_FRAMES, img_name)
                
                cv2.imwrite(img_path, display_frame)
                
                # 3. Add to CSV Log
                print(f"💥 [NEW CRASH] IDs: {new_unique_crashes} | Time: {timestamp} | Evidence: {img_name}")
                log_data.append({
                    "Track ID": f"Crash IDs: {crash_id_str}",
                    "Timestamp": timestamp,
                    "Violation": "Accident 💥",
                    "Vehicle Number (Detected)": "N/A", # OCR is for helmets, not accidents right now
                    "Evidence": img_path
                })
                
                # 4. Remember these IDs so we don't screenshot them again
                global_crashed_ids.update(new_crashed_ids)

        # Optional: Print progress so you know it's working silently
        if frame_count % 60 == 0:
            print(f"Processed {frame_count} frames...")

    cap.release()
    
    # Save Final Report (Append to existing CSV if it exists, otherwise create new)
    if log_data:
        df_new = pd.DataFrame(log_data)
        if os.path.exists(OUTPUT_CSV):
            df_existing = pd.read_csv(OUTPUT_CSV)
            df_combined = pd.concat([df_existing, df_new], ignore_index=True)
            df_combined.to_csv(OUTPUT_CSV, index=False)
        else:
            df_new.to_csv(OUTPUT_CSV, index=False)
            
        print(f"✅ Processing Complete. {len(log_data)} accidents logged.")
        print(f"📄 Report saved to {OUTPUT_CSV}")
    else:
        print("✅ Processing Complete. No accidents detected.")

if __name__ == "__main__":
    main()