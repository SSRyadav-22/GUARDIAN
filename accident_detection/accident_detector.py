import cv2

class AccidentDetector:
    def __init__(self, overlap_threshold=0.35):
        self.overlap_threshold = overlap_threshold

    def detect(self, frame, detections):
        """
        Checks for accidents using overlap logic.
        detections format: [{'box': [x1, y1, x2, y2], 'cls_id': int, 'track_id': int}]
        """
        accident_detected = False
        crashed_ids = set()
        
        for i in range(len(detections)):
            for j in range(i + 1, len(detections)):
                d1 = detections[i]
                d2 = detections[j]

                # 1. IGNORE Person-Person overlaps (Crowds)
                if (d1['cls_id'] == 0) and (d2['cls_id'] == 0):
                    continue

                # 2. GET COORDINATES
                box1 = d1['box']
                box2 = d2['box']

                xA = max(box1[0], box2[0])
                yA = max(box1[1], box2[1])
                xB = min(box1[2], box2[2])
                yB = min(box1[3], box2[3])

                interWidth = max(0, xB - xA)
                interHeight = max(0, yB - yA)
                interArea = interWidth * interHeight
                
                if interArea == 0: continue

                box1_area = (box1[2] - box1[0]) * (box1[3] - box1[1])
                box2_area = (box2[2] - box2[0]) * (box2[3] - box2[1])
                
                if box1_area > 0 and box2_area > 0:
                    overlap_ratio = interArea / min(box1_area, box2_area)
                    
                    # 3. FILTER: Rider on Bike (Person overlapping with Motorcycle)
                    classes = sorted([d1['cls_id'], d2['cls_id']])
                    if classes == [0, 3] and overlap_ratio > 0.3:
                         continue
                    
                    # 4. FILTER: Nested Boxes (e.g., Car detected inside a Truck)
                    if d1['cls_id'] == d2['cls_id'] and overlap_ratio > 0.8:
                         continue

                    # 5. DETECT ACCIDENT
                    if overlap_ratio > self.overlap_threshold: 
                        accident_detected = True
                        
                        # Mark IDs as crashed
                        crashed_ids.add(d1['track_id'])
                        crashed_ids.add(d2['track_id'])
                        
                        # Draw visual crash indicator
                        cx = int((xA + xB) // 2)
                        cy = int((yA + yB) // 2)
                        cv2.circle(frame, (cx, cy), 20, (0, 0, 255), -1) 
                        cv2.circle(frame, (cx, cy), 25, (255, 255, 255), 2) 
                        cv2.putText(frame, "CRASH!", (cx, cy - 30), 
                                   cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 3)

        return frame, accident_detected, crashed_ids