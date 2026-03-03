import cv2
import os
import csv
from ultralytics import YOLO

class DriverMonitor:
    def __init__(self):
        self.output_dir = "output/screenshots" 
        self.csv_file = os.path.join("output", "driver_violation_log.csv")
        os.makedirs(self.output_dir, exist_ok=True)

        csv_exists = os.path.isfile(self.csv_file)
        with open(self.csv_file, mode='a', newline='') as f:
            writer = csv.writer(f)
            if not csv_exists:
                writer.writerow(["timestamp", "violation_type", "screenshot_id"])

        # THE DUAL-MODEL ENSEMBLE!
        print("📱 Loading Base YOLO model (for precise phone detection)...")
        self.base_model = YOLO("models/yolov8n.pt") 
        
        print("🧠 Loading Custom Driver Posture model (for steering/hands tracking)...")
        self.custom_model = YOLO("models/driver_monitor_model.pt")

        self.cooldown_seconds = 10.0
        self.last_detection_time = -self.cooldown_seconds - 1.0
        
        self.target_classes = ["cell phone"] 

    def detect(self, frame, frame_count, fps):
        if not fps or fps <= 0:
            fps = 30.0 
            
        current_video_time = frame_count / fps

        # ========================================================
        # 1. RUN CUSTOM MODEL: Track posture for the demo
        # ========================================================
        custom_results = self.custom_model(frame, verbose=False, conf=0.30)
        for r in custom_results:
            for box in r.boxes:
                cls_id = int(box.cls[0])
                cls_name = self.custom_model.names[cls_id].lower()
                
                # If your custom model sees hands, face, or steering wheel, draw a green box
                if cls_name in ["hands", "steering wheel", "face"]: 
                    x1, y1, x2, y2 = map(int, box.xyxy[0])
                    cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 1)
                    cv2.putText(frame, cls_name, (x1, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)

        # 2. Lock Window Check (Don't trigger new violations if locked)
        if (current_video_time - self.last_detection_time) < self.cooldown_seconds:
            return frame, False, None, None, None

        # ========================================================
        # 3. RUN BASE MODEL: Catch the phone violation
        # ========================================================
        base_results = self.base_model(frame, verbose=False, conf=0.15)
        
        violation_detected = False
        target_box = None
        detected_class_name = ""
        
        for r in base_results:
            for box in r.boxes:
                cls_id = int(box.cls[0])
                cls_name = self.base_model.names[cls_id].lower()
                
                if cls_name in self.target_classes:
                    violation_detected = True
                    target_box = box
                    detected_class_name = cls_name
                    break 
            if violation_detected:
                break

        # 4. Trigger Violation Alert
        if violation_detected:
            hours = int(current_video_time // 3600)
            minutes = int((current_video_time % 3600) // 60)
            seconds = int(current_video_time % 60)
            
            timestamp_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
            filename_str = f"driver_{hours:02d}{minutes:02d}{seconds:02d}.jpg"
            
            x1, y1, x2, y2 = map(int, target_box.xyxy[0])
            cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 2)
            cv2.putText(frame, f"Distraction: {detected_class_name.upper()}", (x1, max(20, y1 - 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)

            save_path = os.path.join(self.output_dir, filename_str)
            cv2.imwrite(save_path, frame)
            
            with open(self.csv_file, mode='a', newline='') as f:
                writer = csv.writer(f)
                writer.writerow([timestamp_str, detected_class_name, filename_str])
            
            print(f"🚨 [{timestamp_str}] Driver Distraction! Saved: {filename_str}")
            
            self.last_detection_time = current_video_time
            return frame, True, timestamp_str, filename_str, detected_class_name

        return frame, False, None, None, None