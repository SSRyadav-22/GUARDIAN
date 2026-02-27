import cv2

class AccidentDetector:
    def __init__(self):
        pass

    def detect(self, frame, detections):
        accident_detected = False
        crashed_ids = set()
        
        for i in range(len(detections)):
            for j in range(i + 1, len(detections)):
                d1 = detections[i]
                d2 = detections[j]

                # 1. Ignore people riding bikes
                if d1['cls_id'] == 0 or d2['cls_id'] == 0:
                    continue

                box1 = d1['box']
                box2 = d2['box']

                # 2. THE TIRE-TO-ROAD DEPTH CHECK
                # If their Y-bottom coordinates are far apart, one is behind the other.
                h1 = box1[3] - box1[1]
                h2 = box2[3] - box2[1]
                y_diff = abs(box1[3] - box2[3])
                
                # If the distance between their tires is more than 30% of the vehicle's height, ignore it.
                if y_diff > min(h1, h2) * 0.3:
                    continue

                # 3. OVERLAP CALCULATION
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
                
                iou = interArea / float(box1_area + box2_area - interArea)
                iom = interArea / min(box1_area, box2_area)
                
                # 4. STRICT FILTER FOR DENSE TRAFFIC
                if iom > 0.5 and iou > 0.2: 
                    accident_detected = True
                    crashed_ids.add(d1['track_id'])
                    crashed_ids.add(d2['track_id'])
                    
                    cx = int((xA + xB) // 2)
                    cy = int((yA + yB) // 2)
                    cv2.circle(frame, (cx, cy), 20, (0, 0, 255), -1) 
                    cv2.circle(frame, (cx, cy), 25, (255, 255, 255), 2) 
                    cv2.putText(frame, "CRASH!", (cx, cy - 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 3)

        return frame, accident_detected, crashed_ids