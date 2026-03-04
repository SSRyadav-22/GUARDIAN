import cv2
import os
import csv
from ultralytics import YOLO

# ✅ FIX: Use absolute path anchored to this file's location
# This ensures paths work regardless of where Flask is launched from
# Go up two levels: behavior_analysis/ → Traffic_Violation_System/
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

class BehaviorDetector:
    def __init__(self):
        self.output_dir      = os.path.join(BASE_DIR, "output", "behavior")
        self.csv_file        = os.path.join(self.output_dir, "violation_log.csv")

        os.makedirs(self.output_dir, exist_ok=True)

        csv_exists = os.path.isfile(self.csv_file)
        with open(self.csv_file, mode='a', newline='') as f:
            writer = csv.writer(f)
            if not csv_exists:
                writer.writerow(["timestamp", "screenshot_id"])

        print("Loading custom behavior model...")
        self.model = YOLO(os.path.join(BASE_DIR, "models", "behavior_model.pt"))

        self.cooldown_seconds      = 10.0
        self.last_detection_time   = -self.cooldown_seconds - 1.0
        self.target_class_lower    = "person"

    def detect(self, frame, frame_count, fps):
        if not fps or fps <= 0:
            fps = 30.0

        current_video_time = frame_count / fps

        if (current_video_time - self.last_detection_time) < self.cooldown_seconds:
            return frame, False, None, None

        results = self.model(frame, verbose=False, conf=0.6)

        aggression_detected = False
        target_box          = None

        for r in results:
            for box in r.boxes:
                cls_id   = int(box.cls[0])
                cls_name = self.model.names[cls_id].lower()
                if cls_name == self.target_class_lower:
                    aggression_detected = True
                    target_box          = box
                    break
            if aggression_detected:
                break

        if aggression_detected:
            hours    = int(current_video_time // 3600)
            minutes  = int((current_video_time % 3600) // 60)
            seconds  = int(current_video_time % 60)

            timestamp_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
            filename_str  = f"violation_{hours:02d}{minutes:02d}{seconds:02d}.jpg"

            x1, y1, x2, y2 = map(int, target_box.xyxy[0])
            cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 2)
            cv2.putText(frame, "Aggression",
                        (x1, max(20, y1 - 10)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 2)

            # ✅ Save using absolute path
            save_path = os.path.join(self.output_dir, filename_str)
            cv2.imwrite(save_path, frame)

            with open(self.csv_file, mode='a', newline='') as f:
                writer = csv.writer(f)
                writer.writerow([timestamp_str, filename_str])

            print(f"[{timestamp_str}] Aggression detected! Saved: {save_path}")

            self.last_detection_time = current_video_time
            return frame, True, timestamp_str, filename_str

        return frame, False, None, None