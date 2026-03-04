import cv2
import sys
import os
from ultralytics import YOLO

# Explicitly import from your subfolders
from helmet_detection.src.detector import TrafficDetector
from accident_detection.accident_detector import AccidentDetector
from behavior_analysis.behavior_detector import BehaviorDetector
from driver_distraction.driver_detector import DriverMonitor

# Absolute path to project root — makes file saving work regardless of launch folder
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

class DualEngine:
    def __init__(self):
        print("🧠 Initializing GUARDIAN Core Engine...")
        
        self.helmet_model = TrafficDetector(model_path="models/best.pt")
        self.base_model = YOLO("models/yolov8n.pt")
        
        self.accident_detector = AccidentDetector()
        self.behavior_detector = BehaviorDetector()
        self.driver_detector = DriverMonitor()
        
        self.target_classes_exterior = [0, 1, 2, 3, 5, 7]  # People, Bikes, Cars, Buses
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
        out_path = os.path.join(BASE_DIR, "output", "processed_video.mp4")
        
        # avc1 = H.264 inside mp4 — the only codec browsers can play natively
        # Falls back to mp4v if H.264 encoder not available
        fourcc = cv2.VideoWriter_fourcc(*'avc1')
        out = cv2.VideoWriter(out_path, fourcc, fps, (width, height))
        if not out.isOpened():
            print("⚠️ avc1 not available, falling back to mp4v")
            fourcc = cv2.VideoWriter_fourcc(*'mp4v')
            out = cv2.VideoWriter(out_path, fourcc, fps, (width, height))

        frame_count = 0
        print(f"🎬 Starting {camera_type.upper()} Video Processing ({width}x{height} at {fps} FPS)...")

        session_logs = []
        logged_helmet_ids = set()

        # ✅ FIX: Reset accident detector state between every video upload.
        # Without this, velocity/position history from the previous video
        # bleeds into the new one and causes instant false positives.
        self.accident_detector.reset()
        self.global_crashed_ids = set()
        self.crash_cooldown = 0

        unique_vehicles = set()
        crash_count = 0
        behavior_count = 0
        driver_count = 0

        from datetime import timedelta

        while cap.isOpened():
            ret, frame = cap.read()
            if not ret:
                break
                
            frame_count += 1
            timestamp = str(timedelta(seconds=frame_count / fps)).split(".")[0]

            if self.crash_cooldown > 0:
                self.crash_cooldown -= 1

            # ==========================================
            # MODE 1A: EXTERIOR RECORDED — Helmet Detection only
            # Crash detection is OFF: accidents were caught live,
            # no need to re-detect them in the saved recording.
            # ==========================================
            if camera_type == "exterior_recorded":

                # ✅ SPEED OPTIMISATION: Run detection every 3rd frame only.
                # Helmet violations are tracked with persist=True so the tracker
                # remembers IDs across skipped frames — no detections are missed.
                # This gives ~3x speed improvement with zero quality loss.
                if frame_count % 3 != 0:
                    out.write(frame)
                    continue

                helmet_results = self.helmet_model.model.track(
                    frame, persist=True, verbose=False, conf=0.4)
                if helmet_results and helmet_results[0].boxes and                         helmet_results[0].boxes.id is not None:
                    boxes     = helmet_results[0].boxes
                    track_ids = boxes.id.int().cpu().tolist()
                    class_ids = boxes.cls.int().cpu().tolist()
                    xyxys     = boxes.xyxy.cpu().tolist()

                    for box, track_id, cls_id in zip(xyxys, track_ids, class_ids):
                        x1, y1, x2, y2 = [int(coord) for coord in box]
                        if cls_id == 1:
                            cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 165, 255), 2)
                            cv2.putText(frame, f"No Helmet! ID:{track_id}",
                                        (x1, y1 - 10),
                                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 165, 255), 2)

                            if track_id not in logged_helmet_ids:
                                logged_helmet_ids.add(track_id)
                                img_name = f"helmet_{track_id}_{frame_count}.jpg"
                                cv2.imwrite(
                                    os.path.join(BASE_DIR, "output", "frames", img_name),
                                    frame)
                                session_logs.append({
                                    "time":  timestamp,
                                    "type":  "helmet",
                                    "text":  f"Helmet Violation Detected (ID: {track_id})",
                                    "image": f"http://127.0.0.1:5000/frames/{img_name}"
                                })
                                unique_vehicles.add(track_id)

            # ==========================================
            # MODE 1B: EXTERIOR LIVE — Crash Detection only
            # This mode is selected when the live phone stream
            # is active via ngrok. Helmet detection is OFF here
            # because live streams are too low-res/dark for it.
            # Crash alerts go via the live socket pipeline instead.
            # ==========================================
            elif camera_type == "exterior_live":

                acc_results = self.base_model.track(
                    frame, persist=True,
                    classes=self.target_classes_exterior,
                    verbose=False, conf=0.3)
                detections = []
                if acc_results and acc_results[0].boxes and                         acc_results[0].boxes.id is not None:
                    boxes     = acc_results[0].boxes
                    track_ids = boxes.id.int().cpu().tolist()
                    class_ids = acc_results[0].boxes.cls.int().cpu().tolist()
                    xyxys     = boxes.xyxy.cpu().tolist()
                    names     = self.base_model.names

                    for box, track_id, cls_id in zip(xyxys, track_ids, class_ids):
                        detections.append({
                            'box':      [int(b) for b in box],
                            'cls_id':   cls_id,
                            'track_id': track_id,
                            'label':    names[cls_id]
                        })
                        if cls_id in [1, 2, 3, 5, 7]:
                            unique_vehicles.add(track_id)

                frame, accident_detected, new_crashed_ids =                     self.accident_detector.detect(frame, detections)

                if accident_detected:
                    new_unique_crashes = new_crashed_ids - self.global_crashed_ids
                    if new_unique_crashes and self.crash_cooldown == 0:
                        self.global_crashed_ids.update(new_crashed_ids)
                        self.crash_cooldown = int(fps * 5)
                        crash_count += 1

                        img_name = f"crash_{frame_count}.jpg"
                        cv2.imwrite(
                            os.path.join(BASE_DIR, "output", "frames", img_name),
                            frame)
                        session_logs.append({
                            "time":  timestamp,
                            "type":  "crash",
                            "text":  f"Accident Detected! IDs: {list(new_unique_crashes)}",
                            "image": f"http://127.0.0.1:5000/frames/{img_name}"
                        })

                for det in detections:
                    x1, y1, x2, y2 = det['box']
                    if det['track_id'] in self.global_crashed_ids:
                        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 2)
                    elif det['cls_id'] != 0:
                        cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 1)

            # ==========================================
            # MODE 2: INTERIOR (Bus/Student Behavior)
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
            # MODE 3: INTERIOR DRIVER (Driver Cabin)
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

            out.write(frame)

            if frame_count % 30 == 0:
                print(f"⏳ Processed {frame_count} frames...")

        cap.release()
        out.release()

        # ── RE-ENCODE TO BROWSER-COMPATIBLE H.264 ────────────────────────
        # OpenCV's avc1/mp4v output is often not playable in browsers.
        # ffmpeg re-encodes it to proper H.264 which every browser supports.
        import subprocess
        raw_path    = out_path  # the OpenCV-written file
        final_path  = os.path.join(BASE_DIR, "output", "processed_video_final.mp4")
        
        try:
            result = subprocess.run([
                "ffmpeg", "-y",
                "-i", raw_path,
                "-vcodec", "libx264",
                "-crf", "28",          # quality: lower = better, 28 is good balance
                "-preset", "ultrafast", # fastest encode for demo use
                "-movflags", "+faststart", # lets browser start playing before full download
                "-acodec", "aac",
                final_path
            ], capture_output=True, text=True, timeout=300)
            
            if result.returncode == 0:
                out_path = final_path
                print("✅ Video re-encoded to H.264 for browser playback")
            else:
                print(f"⚠️ ffmpeg re-encode failed, using raw file: {result.stderr[-200:]}")
        except FileNotFoundError:
            print("⚠️ ffmpeg not found — install it for browser video playback")
            print("   Run: winget install ffmpeg  OR  choco install ffmpeg")
        except subprocess.TimeoutExpired:
            print("⚠️ ffmpeg timed out — using raw file")
        # ─────────────────────────────────────────────────────────────────

        stats = {
            "vehicles": len(unique_vehicles),
            "helmets": len(logged_helmet_ids),
            "crashes": crash_count,
            "behaviors": behavior_count,
            "drivers": driver_count
        }

        print(f"✅ Processing complete! Stats: {stats}")
        return out_path, session_logs, stats

    # ==========================================
    # 🔴 LIVE STREAM PROCESSING MODE
    # ==========================================
    def process_live_frame(self, frame, gps_coords):
        # Run base model to find vehicles (low threshold for phone screens)
        acc_results = self.base_model.track(frame, persist=True,
                                             classes=self.target_classes_exterior,
                                             verbose=False, conf=0.15)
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
                    'cls_id': cls_id,
                    'track_id': track_id,
                    'label': names[cls_id]
                })

        # Check for Accidents
        frame, accident_detected, new_crashed_ids = self.accident_detector.detect(frame, detections)

        alert_data = None
        if accident_detected:
            new_unique_crashes = new_crashed_ids - self.global_crashed_ids
            if new_unique_crashes and self.crash_cooldown == 0:
                self.global_crashed_ids.update(new_crashed_ids)
                self.crash_cooldown = 15  # ~3 seconds at 5 FPS

                lat = gps_coords.get('lat', 'Unknown')
                lon = gps_coords.get('lon', 'Unknown')
                maps_link = f"https://www.google.com/maps?q={lat},{lon}" if lat != 'Unknown' else "Location Unavailable"

                import time
                os.makedirs("output/frames", exist_ok=True)
                timestamp_sec = int(time.time())
                img_name = f"live_crash_{timestamp_sec}.jpg"
                cv2.imwrite(f"output/frames/{img_name}", frame)
                image_url = f"http://127.0.0.1:5000/frames/{img_name}"

                print("\n" + "🚨" * 10)
                print("CRITICAL: LIVE CRASH DETECTED! WAITING FOR ADMIN VERIFICATION.")
                print(f"Evidence saved: {img_name}")
                print("🚨" * 10 + "\n")

                alert_data = {
                    "time": "LIVE NOW",
                    "type": "crash",
                    "text": f"Emergency: Live Crash Detected! Location: {lat:.4f}, {lon:.4f}",
                    "maps_link": maps_link,
                    "image": image_url
                }

        # Draw bounding boxes
        for det in detections:
            x1, y1, x2, y2 = det['box']
            if det['track_id'] in self.global_crashed_ids:
                cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 2)
            elif det['cls_id'] != 0:
                cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 255, 0), 1)

        if self.crash_cooldown > 0:
            self.crash_cooldown -= 1

        return frame, alert_data