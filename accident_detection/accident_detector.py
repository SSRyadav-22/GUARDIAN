import cv2
import numpy as np
from collections import defaultdict, deque

class AccidentDetector:
    """
    Hybrid accident detector using 3 signals:
      1. TRAJECTORY CONVERGENCE - vehicles heading toward each other
      2. SUDDEN STOP            - fast vehicle abruptly halts  
      3. POST-CRASH STILLNESS   - vehicle stopped mid-road after moving

    Tuned specifically for:
    - Dashcam fisheye footage at night
    - T-bone / intersection collisions
    - Noisy YOLO bounding boxes (centers jitter ~5-10px per frame)
    - CPU-only inference (Intel Iris Xe)
    """

    def __init__(self):
        self.pos_history   = defaultdict(lambda: deque(maxlen=30))
        self.spd_history   = defaultdict(lambda: deque(maxlen=30))
        self.still_counter = defaultdict(int)
        self.peak_speed    = defaultdict(float)
        self.confirmed     = set()

        # ── SIGNAL 1: Convergence ───────────────────────────────────────────
        # Minimum speed to be considered "moving toward other car"
        self.MIN_APPROACH_SPEED = 3.0       # lowered: real boxes move ~16px/frame
        # Dot product threshold - how strongly must they point at each other
        self.CONVERGENCE_DIST   = 40        # lowered from 80: easier to trigger

        # ── SIGNAL 2: Sudden Stop ───────────────────────────────────────────
        # Must have been moving at least this fast at peak
        self.MIN_PEAK_SPEED     = 5.0       # lowered from 6.0
        # Current speed as fraction of peak — below this = "stopped"
        self.STOP_RATIO         = 0.30      # raised slightly: noise makes 0.25 miss
        # Smooth over more frames to fight jitter (was 5, now 8)
        self.SMOOTH_WINDOW      = 8

        # ── SIGNAL 3: Stillness ─────────────────────────────────────────────
        # Speed below this = "stationary"
        self.STILL_SPEED_THRESH = 2.5       # raised from 1.5: jitter causes ~2px drift
        # Consecutive frames below threshold needed
        self.STILL_FRAME_COUNT  = 6         # lowered from 8: fire faster
        # Must have been moving before (reuse MIN_PEAK_SPEED)

        # ── GATES ───────────────────────────────────────────────────────────
        self.MIN_HISTORY        = 4         # lowered from 5: fire earlier
        self.DEPTH_FRACTION     = 0.6       # relaxed for T-bone geometry
        self.MAX_PAIR_DISTANCE  = 400       # px center-to-center (widened)

    # ── INTERNAL HELPERS ────────────────────────────────────────────────────

    def _center(self, box):
        return ((box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0)

    def _dist(self, p1, p2):
        return float(np.sqrt((p1[0]-p2[0])**2 + (p1[1]-p2[1])**2))

    def _smooth_speed(self, tid):
        hist = list(self.spd_history[tid])
        if not hist:
            return 0.0
        # Use wider window to suppress YOLO jitter
        window = hist[-self.SMOOTH_WINDOW:]
        return float(np.mean(window))

    def _velocity_vector(self, tid):
        pos = list(self.pos_history[tid])
        if len(pos) < 3:
            return (0.0, 0.0)
        # Average over last 5 displacements (more stable than 3)
        n = min(5, len(pos) - 1)
        vecs = [(pos[i][0]-pos[i-1][0], pos[i][1]-pos[i-1][1])
                for i in range(len(pos)-n, len(pos))]
        return (float(np.mean([v[0] for v in vecs])),
                float(np.mean([v[1] for v in vecs])))

    # ── KINEMATICS UPDATE ────────────────────────────────────────────────────

    def _update(self, tid, box):
        cx, cy = self._center(box)
        pos = self.pos_history[tid]

        if len(pos) > 0:
            speed = self._dist((cx, cy), pos[-1])
            self.spd_history[tid].append(speed)
            self.peak_speed[tid] = max(self.peak_speed[tid], speed)

            if speed < self.STILL_SPEED_THRESH:
                self.still_counter[tid] += 1
            else:
                # Decay slowly instead of hard reset
                # This prevents a single noisy frame from resetting 6 frames of stillness
                self.still_counter[tid] = max(0, self.still_counter[tid] - 1)

        pos.append((cx, cy))

    # ── SIGNAL 1: TRAJECTORY CONVERGENCE ────────────────────────────────────

    def _signal_convergence(self, id1, box1, id2, box2):
        if (len(self.pos_history[id1]) < self.MIN_HISTORY or
                len(self.pos_history[id2]) < self.MIN_HISTORY):
            return False

        s1 = self._smooth_speed(id1)
        s2 = self._smooth_speed(id2)
        if max(s1, s2) < self.MIN_APPROACH_SPEED:
            return False

        c1 = self._center(box1)
        c2 = self._center(box2)
        v1 = self._velocity_vector(id1)
        v2 = self._velocity_vector(id2)

        to_c2 = (c2[0]-c1[0], c2[1]-c1[1])
        to_c1 = (c1[0]-c2[0], c1[1]-c2[1])

        dot1 = v1[0]*to_c2[0] + v1[1]*to_c2[1]
        dot2 = v2[0]*to_c1[0] + v2[1]*to_c1[1]

        return dot1 > self.CONVERGENCE_DIST or dot2 > self.CONVERGENCE_DIST

    # ── SIGNAL 2: SUDDEN STOP ────────────────────────────────────────────────

    def _signal_sudden_stop(self, tid):
        if len(self.spd_history[tid]) < self.MIN_HISTORY:
            return False
        peak = self.peak_speed[tid]
        if peak < self.MIN_PEAK_SPEED:
            return False
        current = self._smooth_speed(tid)
        fired = current < (peak * self.STOP_RATIO)
        return fired

    # ── SIGNAL 3: POST-CRASH STILLNESS ──────────────────────────────────────

    def _signal_stillness(self, tid):
        return (self.still_counter[tid] >= self.STILL_FRAME_COUNT and
                self.peak_speed[tid] >= self.MIN_PEAK_SPEED)

    # ── MAIN DETECT ──────────────────────────────────────────────────────────

    def detect(self, frame, detections):
        accident_detected = False
        crashed_ids = set()

        # Update kinematics for every tracked vehicle
        for det in detections:
            self._update(det['track_id'], det['box'])

        # Check every pair
        for i in range(len(detections)):
            for j in range(i + 1, len(detections)):
                d1, d2 = detections[i], detections[j]

                # Skip person-only pairs
                if d1['cls_id'] == 0 and d2['cls_id'] == 0:
                    continue

                id1, id2 = d1['track_id'], d2['track_id']
                pair_key = tuple(sorted([id1, id2]))

                # Already confirmed — keep marking
                if pair_key in self.confirmed:
                    crashed_ids.update([id1, id2])
                    accident_detected = True
                    continue

                box1, box2 = d1['box'], d2['box']
                c1 = self._center(box1)
                c2 = self._center(box2)

                # Gate 1: Distance
                if self._dist(c1, c2) > self.MAX_PAIR_DISTANCE:
                    continue

                # Gate 2: Same road plane (depth check)
                h1 = box1[3] - box1[1]
                h2 = box2[3] - box2[1]
                y_diff = abs(box1[3] - box2[3])
                if y_diff > min(h1, h2) * self.DEPTH_FRACTION:
                    continue

                # Count signals
                sig_conv  = self._signal_convergence(id1, box1, id2, box2)
                sig_stop  = self._signal_sudden_stop(id1) or self._signal_sudden_stop(id2)
                sig_still = self._signal_stillness(id1)   or self._signal_stillness(id2)

                signals = sum([sig_conv, sig_stop, sig_still])
                signal_names = ([" CONVERGE"] * sig_conv +
                                [" STOP"]     * sig_stop +
                                [" STILL"]    * sig_still)

                # Need 2 of 3 signals
                if signals >= 2:
                    self.confirmed.add(pair_key)
                    crashed_ids.update([id1, id2])
                    accident_detected = True

                    cx = int((c1[0] + c2[0]) / 2)
                    cy = int((c1[1] + c2[1]) / 2)

                    cv2.circle(frame, (cx, cy), 25, (0, 0, 255), -1)
                    cv2.circle(frame, (cx, cy), 30, (255, 255, 255), 3)
                    cv2.putText(frame, "CRASH!", (cx - 38, cy - 38),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 255), 3)
                    cv2.putText(frame, "+".join(signal_names).strip(),
                                (cx - 60, cy + 50),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)

                    print(f"CRASH | IDs:{id1},{id2} | "
                          f"Signals:{signal_names} | "
                          f"Spd1:{self._smooth_speed(id1):.1f} "
                          f"Peak1:{self.peak_speed[id1]:.1f} | "
                          f"Spd2:{self._smooth_speed(id2):.1f} "
                          f"Peak2:{self.peak_speed[id2]:.1f} | "
                          f"Still:{self.still_counter[id1]},{self.still_counter[id2]}")

        return frame, accident_detected, crashed_ids

    def reset(self):
        """Call between video sessions."""
        self.pos_history.clear()
        self.spd_history.clear()
        self.still_counter.clear()
        self.peak_speed.clear()
        self.confirmed.clear()