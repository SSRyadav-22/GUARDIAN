import cv2
import sys
import os
from ultralytics import YOLO

# Explicitly import from your subfolders
from helmet_detection.src.detector import TrafficDetector
from accident_detection.accident_detector import AccidentDetector
from behavior_analysis.behavior_detector import BehaviorDetector
from driver_distraction.driver_detector import DriverMonitor

class DualEngine:
    def __init__(self):
        print("🧠 Initializing GUARDIAN Core Engine...")
        
        self.helmet_model = TrafficDetector(model_path="models/best.pt")
        self.base_model = YOLO("models/yolov8n.pt")
        
        self.accident_detector = AccidentDetector()
        self.behavior_detector = BehaviorDetector()
        self.driver_detector = DriverMonitor()
        
        self.target_classes_exterior = [0, 1, 2, 3, 5, 7] # People, Bikes, Cars, Buses
        self.global_crashed_ids = set()
        self.crash_cooldown = 0 

    def process_video(self, video_path, camera_type="exterior"):
        cap = cv2.VideoCapture(video_path)
        
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = int(cap.get(cv2.CAP_PROP_FPS))
        if fps == 0: fps = 30
        
        os.makedirs("output/frames", exist_ok=True)
        os.makedirs("output/behavior", exist_ok=True)
        os.makedirs("output/screenshots", exist_ok=True) 
        out_path = "output/processed_video.webm"
        
        # --- RESTORED: Always create the VideoWriter ---
        fourcc = cv2.VideoWriter_fourcc(*'vp80')
        out = cv2.VideoWriter(out_path, fourcc, fps, (width, height))

        frame_count = 0
        print(f"🎬 Starting {camera_type.upper()} Video Processing ({width}x{height} at {fps} FPS)...")

        session_logs = []
        logged_helmet_ids = set() 
        self.global_crashed_ids = set()
        
        unique_vehicles = set()
        crash_count = 0
        behavior_count = 0
        driver_count = 0 

        self.crash_cooldown = 0 
        from datetime import timedelta

        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break
                
            frame_count += 1
            timestamp = str(timedelta(seconds=frame_count/fps)).split(".")[0]

            if self.crash_cooldown > 0:
                self.crash_cooldown -= 1

            # ==========================================
            # MODE 1: EXTERIOR 
            # ==========================================
            if camera_type == "exterior":
                helmet_results = self.helmet_model.model.track(frame, persist=True, verbose=False, conf=0.4)
                if helmet_results and helmet_results[0].boxes and helmet_results[0].boxes.id is not None:
                    boxes = helmet_results[0].boxes
                    track_ids = boxes.id.int().cpu().tolist()
                    class_ids = boxes.cls.int().cpu().tolist()
                    xyxys = boxes.xyxy.cpu().tolist()

                    for box, track_id, cls_id in zip(xyxys, track_ids, class_ids):
                        x1, y1, x2, y2 = [int(coord) for coord in box]
                        if cls_id == 1: 
                            cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 165, 255), 2)
                            cv2.putText(frame, f"No Helmet! ID:{track_id}", (x1, y1-10), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 165, 255), 2)
                            
                            if track_id not in logged_helmet_ids:
                                logged_helmet_ids.add(track_id)
                                img_name = f"helmet_{track_id}_{frame_count}.jpg"
                                cv2.imwrite(f"output/frames/{img_name}", frame)
                                session_logs.append({
                                    "time": timestamp, "type": "helmet",
                                    "text": f"Helmet Violation Detected (ID: {track_id})",
                                    "image": f"http://127.0.0.1:5000/frames/{img_name}"
                                })

                acc_results = self.base_model.track(frame, persist=True, classes=self.target_classes_exterior, verbose=False, conf=0.3)
                detections = []
                if acc_results and acc_results[0].boxes and acc_results[0].boxes.id is not None:
                    boxes = acc_results[0].boxes
                    track_ids = boxes.id.int().cpu().tolist()
                    class_ids = boxes.cls.int().cpu().tolist()
                    xyxys = boxes.xyxy.cpu().tolist()
                    names = self.base_model.names

                    for box, track_id, cls_id in zip(xyxys, track_ids, class_ids):
                        detections.append({
                            'box': [int(b) for b in box],
                            'cls_id': cls_id, 'track_id': track_id, 'label': names[cls_id]
                        })
                        
                        if cls_id in [1, 2, 3, 5, 7]:
                            unique_vehicles.add(track_id)

                frame, accident_detected, new_crashed_ids = self.accident_detector.detect(frame, detections)
                
                if accident_detected:
                    new_unique_crashes = new_crashed_ids - self.global_crashed_ids
                    if new_unique_crashes and self.crash_cooldown == 0:
                        self.global_crashed_ids.update(new_crashed_ids)
                        self.crash_cooldown = int(fps * 4)
                        crash_count += 1 
                        
                        img_name = f"crash_{frame_count}.jpg"
                        cv2.imwrite(f"output/frames/{img_name}", frame)
                        session_logs.append({
                            "time": timestamp, "type": "crash",
                            "text": f"Accident Detected! IDs: {list(new_unique_crashes)}",
                            "image": f"http://127.0.0.1:5000/frames/{img_name}"
                        })
                    
                for det in detections:
                    x1, y1, x2, y2 = det['box']
                    if det['track_id'] in self.global_crashed_ids:
                        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 2) 
                    elif det['cls_id'] != 0: 
                        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 1)

            # ==========================================
            # MODE 2: INTERIOR (Bus/Student Behavior Cameras)
            # ==========================================
            elif camera_type == "interior":
                frame, is_aggression, time_str, filename = self.behavior_detector.detect(frame, frame_count, fps)
                
                if is_aggression:
                    behavior_count += 1 
                    session_logs.append({
                        "time": time_str, 
                        "type": "behavior",
                        "text": "Student Behavior (Aggression) Detected!",
                        "image": f"http://127.0.0.1:5000/behavior/{filename}"
                    })

            # ==========================================
            # MODE 3: INTERIOR DRIVER (Driver Cabin Cameras)
            # ==========================================
            elif camera_type == "interior_driver":
                frame, is_violation, time_str, filename, class_name = self.driver_detector.detect(frame, frame_count, fps)
                
                if is_violation:
                    driver_count += 1 
                    session_logs.append({
                        "time": time_str, 
                        "type": "driver", 
                        "text": f"Driver Distraction: {class_name.upper()}",
                        "image": f"http://127.0.0.1:5000/screenshots/{filename}"
                    })

            # --- RESTORED: Always write the frame to the output video ---
            out.write(frame)

            if frame_count % 30 == 0:
                print(f"⏳ Processed {frame_count} frames...")

        cap.release()
        out.release() # --- RESTORED ---
        
        stats = {
            "vehicles": len(unique_vehicles),
            "helmets": len(logged_helmet_ids),
            "crashes": crash_count,
            "behaviors": behavior_count,
            "drivers": driver_count 
        }
        
        print(f"✅ Processing complete! Stats: {stats}")
        
        # --- RESTORED: Always return the video path ---
        return out_path, session_logs, stats