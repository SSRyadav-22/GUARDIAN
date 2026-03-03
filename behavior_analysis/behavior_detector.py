import cv2
import os
import csv
from ultralytics import YOLO

class BehaviorDetector:
    def __init__(self):
        # Paths exactly as you requested
        self.output_dir = "output/behavior"
        self.screenshots_dir = self.output_dir # Unique SS stored directly in behavior folder
        self.csv_file = os.path.join(self.output_dir, "violation_log.csv")

        # 1. Ensure output directories exist
        os.makedirs(self.screenshots_dir, exist_ok=True)

        # 2. Initialize CSV if it doesn't exist
        csv_exists = os.path.isfile(self.csv_file)
        with open(self.csv_file, mode='a', newline='') as f:
            writer = csv.writer(f)
            if not csv_exists:
                writer.writerow(["timestamp", "screenshot_id"])

        # 3. Load Model
        print("Loading custom behavior model...")
        self.model = YOLO("models/behavior_model.pt")
        
        # Variables directly from your script
        self.cooldown_seconds = 10.0
        self.last_detection_time = -self.cooldown_seconds - 1.0
        self.target_class_lower = "person"

    def detect(self, frame, frame_count, fps):
        # Fallback if fps cannot be read
        if not fps or fps <= 0:
            fps = 30.0 
            
        current_video_time = frame_count / fps

        # 5. Lock Window Logic (Exactly your code)
        if (current_video_time - self.last_detection_time) < self.cooldown_seconds:
            return frame, False, None, None

        # 6. Run Inference (Your exact conf=0.6)
        results = self.model(frame, verbose=False, conf=0.6)
        
        aggression_detected = False
        target_box = None
        
        # 7. Check for target class
        for r in results:
            boxes = r.boxes
            for box in boxes:
                cls_id = int(box.cls[0])
                cls_name = self.model.names[cls_id].lower()
                
                if cls_name == self.target_class_lower:
                    aggression_detected = True
                    target_box = box
                    break # Priority to the first one found
            
            if aggression_detected:
                break

        # 8. Trigger Event
        if aggression_detected:
            # Video timestamp generation format HH:MM:SS
            hours = int(current_video_time // 3600)
            minutes = int((current_video_time % 3600) // 60)
            seconds = int(current_video_time % 60)
            
            timestamp_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
            filename_str = f"violation_{hours:02d}{minutes:02d}{seconds:02d}.jpg"
            
            # Draw bounding box and label
            x1, y1, x2, y2 = map(int, target_box.xyxy[0])
            cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 2)
            cv2.putText(frame, "Aggression", (x1, max(20, y1 - 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2)

            # Save Screenshot
            save_path = os.path.join(self.screenshots_dir, filename_str)
            cv2.imwrite(save_path, frame)
            
            # Append to CSV
            with open(self.csv_file, mode='a', newline='') as f:
                writer = csv.writer(f)
                writer.writerow([timestamp_str, filename_str])
            
            print(f"[{timestamp_str}] Aggression detected! Saved: {filename_str}")
            
            # Reset Lock Window
            self.last_detection_time = current_video_time
            
            return frame, True, timestamp_str, filename_str

        return frame, False, None, None