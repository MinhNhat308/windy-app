import argparse
import csv
import os
import time
from enum import Enum

import win32gui

import autoUtils
import imgProcess

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
MOVE_IMAGE_TOLERANCE = 0.72
MOVE_IMAGE_SCALES = [0.75, 0.82, 0.88, 0.94, 1.0, 1.06, 1.12, 1.2, 1.3]


class Step(Enum):
    NHAN_Q = 1
    XEM_NV = 2
    CHON_NV = 3
    BUTTON_NHAN = 4
    WAIT_NHANQ_DONE = 5
    MOVE_TO_CUA_YEU = 6
    DANH = 7
    WAIT_HOANTHANH_Q = 8
    HUY_NV = 9
    BO_NV = 10
    XAC_NHAN_BO_Q = 11
    CLOSE_CS = 12
    RETURN_TO_NHAN_Q = 13
    DONE = 14


class AutoCuaYeu:
    def __init__(self, title, delay, scan_wait, points_file, gap_ms, return_y):
        self.title = title
        self.delay = delay
        self.scan_wait = scan_wait
        self.points_file = points_file
        self.gap_ms = gap_ms

        self.hwnd = 0
        self.step = Step.NHAN_Q

        self.receive_point = (377, 98)
        self.xem_nv_point = (377, 98)
        self.nhan_nv_point = (377, 98)
        self.button_nhan_point = (377, 98)
        self.move_point = (478, 555)
        self.return_to_nhan_q_point = (self.move_point[0], return_y)

        self.danh_active_seen = False
        self.move_click_cooldown = 1.8
        self.last_move_to_danh_click_ts = 0.0
        self.last_move_to_nhan_q_click_ts = 0.0
        self.return_click_cooldown = 8.0
        self.return_reclick_timeout = 10.0
        self.return_step_clicked_once = False
        self.return_dialog_dismissed_once = False
        self.last_return_status_log_ts = 0.0
        self.return_retry_timeout = 30.0
        self.return_retry_performed_once = False
        self.return_resume_after_combat = False
        self.return_combat_guard = False
        self.button_nhan_click_cooldown = 1.2
        self.last_button_nhan_click_ts = 0.0
        self.button_wait_timeout = 4.0
        self.wait_nhanq_started_ts = 0.0
        self.nhan_nv_stuck_timeout = 30.0
        self.nhan_nv_wait_started_ts = None
        self.cancel_quest_delay = 2.0
        self.bo_nv_popup_wait = 2.0
        self.last_bo_nv_click_ts = 0.0
        self.xac_nhan_click_cooldown = 1.2
        self.last_xac_nhan_click_ts = 0.0
        self.xac_nhan_wait_timeout = 8.0
        self.xac_nhan_clicked_this_cycle = False

        self.nhan_images = self._load_templates([
            ("nhanQ1", "./img/cua_yeu/nhanQ1.png"),
            ("nhanQ2", "./img/cua_yeu/nhanQ2.png"),
        ])
        self.xem_nv_images = self._load_templates([
            ("xemNV", "./img/cua_yeu/xemNV.png"),
            ("xemNV2", "./img/cua_yeu/xemNV2.png"),
        ])
        self.nhan_nv_images = self._load_templates([
            ("nhanNV", "./img/cua_yeu/nhanNV.png"),
            ("nhanNV2", "./img/cua_yeu/nhanNV2.png"),
        ])
        self.button_nhan_images = self._load_templates([
            ("buttonNhan", "./img/cua_yeu/buttonNhan.png"),
        ])
        self.nhan_q_thanh_cong_images = self._load_templates([
            ("nhanQthanhcong", "./img/cua_yeu/nhanQthanhcong.png"),
        ])
        self.move_to_danh_quai_images = self._load_templates([
            ("dichuyenNPCdanhquai", "./img/cua_yeu/dichuyenNPCdanhquai.png"),
        ])
        self.move_to_nhan_q_images = self._load_templates([
            ("dichuyenNPCnhanQ", "./img/cua_yeu/dichuyenNPCnhanQ.png"),
        ])
        self.danh_images = self._load_templates([
            ("danhQ1", "./img/cua_yeu/danhQ1.png"),
            ("danhQ2", "./img/cua_yeu/danhQ2.png"),
            ("danhQ3", "./img/cua_yeu/danhQ3.png"),
            ("danhQ4", "./img/cua_yeu/danhQ4.png"),
            ("danhQ5", "./img/cua_yeu/danhQ5.png"),
            ("danhQ6", "./img/cua_yeu/danhQ6.png"),
        ])
        self.hoan_thanh_q_images = self._load_templates([
            ("hoanthanhQ", "./img/cua_yeu/hoanthanhQ.png"),
        ])
        self.nut_nv_images = self._load_templates([
            ("nutNV", "./img/cua_yeu/nutNV.png"),
            ("nutNV2", "./img/cua_yeu/nutNV2.png"),
            ("nutNV3", "./img/cua_yeu/nutNV3.png"),
        ])
        self.bo_nv_images = self._load_templates([
            ("boNV", "./img/cua_yeu/boNV.png"),
        ])
        self.xac_nhan_bo_q_images = self._load_templates([
            ("xacnhanboQ", "./img/cua_yeu/xacnhanboQ.png"),
        ])
        self.trang_thai_da_bo_q_images = self._load_templates([
            ("trangthaidaboQ", "./img/cua_yeu/trangthaidaboQ.png"),
        ])
        self.tat_cs_images = self._load_templates([
            ("tatCS", "./img/cua_yeu/tatCS.png"),
        ])

        self._load_fixed_path_from_log()

    def _img_path(self, rel_path):
        rel = rel_path.replace("\\", "/").lstrip("./")
        return os.path.join(SCRIPT_DIR, rel.replace("/", os.sep))

    def _load_templates(self, template_defs):
        templates = []
        for name, path in template_defs:
            full_path = path if os.path.isabs(path) else self._img_path(path)
            if os.path.exists(full_path):
                img = imgProcess.getImg(full_path)
                if img is not None:
                    templates.append((name, img))
            else:
                print(f"Khong tim thay template: {full_path}")
        return templates

    def _ensure_handle(self):
        if self.hwnd != 0 and win32gui.IsWindow(self.hwnd):
            return True

        self.hwnd = autoUtils.getHandle(self.title)
        if self.hwnd == 0 or not win32gui.IsWindow(self.hwnd):
            print(f"Khong tim thay cua so: {self.title}")
            return False
        return True

    def _capture(self):
        if not self._ensure_handle():
            return None

        try:
            autoUtils.ResizeWindow(self.hwnd)
        except Exception:
            pass

        return imgProcess.captureWindow(self.hwnd)

    def _click(self, point):
        autoUtils.click(self.hwnd, point)

    def _find_any(self, screen, templates, tolerance=0.82):
        for name, tpl in templates:
            p = imgProcess.findImgPointMultiScale(
                tpl,
                screen,
                scales=[0.82, 0.88, 0.94, 1.0, 1.06, 1.12, 1.2],
                tolerance=tolerance,
            )
            if p != (0, 0):
                return name, p
        return "", (0, 0)

    def _scan_any(self, templates, tolerance=0.82):
        deadline = time.time() + self.scan_wait
        while time.time() < deadline:
            screen = self._capture()
            if screen is None:
                time.sleep(0.05)
                continue

            name, point = self._find_any(screen, templates, tolerance=tolerance)
            if point != (0, 0):
                return name, point

            time.sleep(0.05)

        return "", (0, 0)

    def _click_by_image_then_fallback(self, templates, tolerance, fallback_point, label, allow_fallback=True):
        name, point = self._scan_any(templates, tolerance=tolerance)
        if point != (0, 0):
            self._click(point)
            print(f"[{label}] Match {name} -> click: {point}")
            return True

        if not allow_fallback:
            print(f"[{label}] Khong match anh, tiep tuc cho (khong fallback click).")
            return False

        self._click(fallback_point)
        print(f"[{label}] Khong match anh, click fallback: {fallback_point}")
        return False

    def _scan_and_click_any(self, templates, label, tolerance=0.78):
        name, point = self._scan_any(templates, tolerance=tolerance)
        if point != (0, 0):
            self._click(point)
            print(f"[{label}] Match {name} -> click: {point}")
            return True

        print(f"[{label}] Dang cho anh match...")
        return False

    def _find_move_match(self, screen, templates):
        """Tim 2 anh dichuyenNPC* tren man hinh (giong nhanQ/buttonNhan: chi click khi match)."""
        if screen is None:
            return "", (0, 0)

        for name, tpl in templates:
            point = imgProcess.findImgPoint(tpl, screen, tolerance=MOVE_IMAGE_TOLERANCE)
            if point != (0, 0):
                return name, point
            point = imgProcess.findImgPointMultiScale(
                tpl,
                screen,
                scales=MOVE_IMAGE_SCALES,
                tolerance=max(0.55, MOVE_IMAGE_TOLERANCE - 0.12),
            )
            if point != (0, 0):
                return name, point

        h, w = screen.shape[:2]
        roi = screen[int(h * 0.08):int(h * 0.92), :int(w * 0.62)]
        y_off = int(h * 0.08)
        for name, tpl in templates:
            point = imgProcess.findImgPoint(tpl, roi, tolerance=MOVE_IMAGE_TOLERANCE)
            if point == (0, 0):
                point = imgProcess.findImgPointMultiScale(
                    tpl,
                    roi,
                    scales=MOVE_IMAGE_SCALES,
                    tolerance=max(0.55, MOVE_IMAGE_TOLERANCE - 0.12),
                )
            if point != (0, 0):
                return name, (point[0], point[1] + y_off)

        return "", (0, 0)

    def _scan_and_click_move(self, templates, label):
        deadline = time.time() + self.scan_wait
        while time.time() < deadline:
            screen = self._capture()
            if screen is None:
                time.sleep(0.05)
                continue

            name, point = self._find_move_match(screen, templates)
            if point != (0, 0):
                self._click(point)
                print(f"[{label}] Match {name} -> click: {point}")
                return True
            time.sleep(0.05)

        print(f"[{label}] Dang cho anh dichuyen...")
        return False

    def _read_click_rows(self):
        rows = []
        with open(self.points_file, "r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                parsed = self._parse_click_row(row)
                if parsed is not None:
                    rows.append(parsed)
        return rows

    def _parse_click_row(self, row):
        try:
            if row.get("event", "") not in ("LCLICK", "F8"):
                return None
            event = row["event"]
            ts = int(row["ts"])
            cx = int(row["client_x"])
            cy = int(row["client_y"])
            return (ts, event, (cx, cy))
        except Exception:
            return None

    def _collect_latest_burst(self, rows):
        burst = [rows[-1]]
        for i in range(len(rows) - 2, -1, -1):
            cur = rows[i]
            nxt = burst[-1]
            if nxt[0] - cur[0] <= self.gap_ms:
                burst.append(cur)
            else:
                break
        burst.reverse()
        return burst

    def _dedupe_points(self, burst):
        points = []
        for _, _, p in burst:
            if len(points) == 0 or points[-1] != p:
                points.append(p)
        return points

    def _load_fixed_path_from_log(self):
        if not os.path.exists(self.points_file):
            print(f"Khong thay file log diem: {self.points_file}. Dung diem mac dinh.")
            return

        rows = self._read_click_rows()
        if len(rows) < 1:
            print("Log diem khong du diem. Dung diem mac dinh.")
            return

        lclick_rows = [r for r in rows if r[1] == "LCLICK"]
        points = []
        if len(lclick_rows) > 0:
            burst = self._collect_latest_burst(lclick_rows)
            points = self._dedupe_points(burst)

        if len(points) >= 1:
            self.receive_point = points[0]
        if len(points) >= 2:
            self.xem_nv_point = points[1]
        if len(points) >= 3:
            self.nhan_nv_point = points[2]
        if len(points) >= 4:
            self.button_nhan_point = points[3]

        f8_rows = [r for r in rows if r[1] == "F8"]
        if len(f8_rows) > 0:
            latest_f8_point = f8_rows[-1][2]
            # Keep X on the same axis as move_point, use captured Y for return.
            self.return_to_nhan_q_point = (self.move_point[0], latest_f8_point[1])

        print("Da nap diem cho buoc nhan nhiem vu tu log click:")
        print(f"- Nhan Q     : {self.receive_point}")
        print(f"- Xem NV     : {self.xem_nv_point}")
        print(f"- Nhan NV    : {self.nhan_nv_point}")
        print(f"- Button nhan: {self.button_nhan_point}")
        print(f"- Move       : {self.move_point}")
        print(f"- Return     : {self.return_to_nhan_q_point}")

    def _do_nhan_q(self):
        # Auto-resync: if UI already moved ahead, jump to the correct step.
        screen = self._capture()
        if screen is None:
            time.sleep(0.2)
            return

        name_xem, point_xem = self._find_any(screen, self.xem_nv_images, tolerance=0.78)
        if point_xem != (0, 0):
            print(f"[NHAN_Q] Da thay {name_xem} -> dong bo sang XEM_NV")
            self.step = Step.XEM_NV
            return

        name_nhan_nv, point_nhan_nv = self._find_any(screen, self.nhan_nv_images, tolerance=0.8)
        if point_nhan_nv != (0, 0):
            print(f"[NHAN_Q] Da thay {name_nhan_nv} -> dong bo sang CHON_NV")
            self.step = Step.CHON_NV
            return

        matched = self._click_by_image_then_fallback(
            templates=self.nhan_images,
            tolerance=0.78,
            fallback_point=self.receive_point,
            label="NHAN_Q",
            allow_fallback=False,
        )
        if matched:
            time.sleep(self.delay)
            self.step = Step.XEM_NV
        else:
            time.sleep(0.15)

    def _do_xem_nv(self):
        matched = self._click_by_image_then_fallback(
            templates=self.xem_nv_images,
            tolerance=0.8,
            fallback_point=self.xem_nv_point,
            label="XEM_NV",
            allow_fallback=False,
        )
        if matched:
            time.sleep(self.delay)
            self.step = Step.CHON_NV
        else:
            time.sleep(0.15)

    def _do_chon_nv(self):
        if self.nhan_nv_wait_started_ts is None:
            self.nhan_nv_wait_started_ts = time.time()

        screen = self._capture()
        if screen is None:
            time.sleep(0.2)
            return

        name_done, point_done = self._find_any(screen, self.nhan_q_thanh_cong_images, tolerance=0.74)
        if point_done != (0, 0):
            print(f"[NHAN_NV] Da thay {name_done} -> bo qua CHON_NV, chuyen WAIT_NHANQ_DONE")
            self.wait_nhanq_started_ts = time.time()
            self.nhan_nv_wait_started_ts = None
            self.step = Step.WAIT_NHANQ_DONE
            return

        name_btn, point_btn = self._find_any(screen, self.button_nhan_images, tolerance=0.8)
        if point_btn != (0, 0):
            print(f"[NHAN_NV] Da thay {name_btn} -> dong bo sang BUTTON_NHAN")
            self.nhan_nv_wait_started_ts = None
            self.step = Step.BUTTON_NHAN
            return

        matched = self._click_by_image_then_fallback(
            templates=self.nhan_nv_images,
            tolerance=0.82,
            fallback_point=self.nhan_nv_point,
            label="NHAN_NV",
            allow_fallback=False,
        )
        if matched:
            time.sleep(self.delay)
            self.nhan_nv_wait_started_ts = None
            self.step = Step.BUTTON_NHAN
        else:
            now = time.time()
            if (now - self.nhan_nv_wait_started_ts) >= self.nhan_nv_stuck_timeout:
                name_move, point_move = self._find_move_match(screen, self.move_to_nhan_q_images)
                if point_move != (0, 0):
                    self._click(point_move)
                    print(
                        f"[NHAN_NV] Qua {self.nhan_nv_stuck_timeout}s -> click {name_move}: {point_move}"
                    )
                    self.nhan_nv_wait_started_ts = time.time()
                    self.step = Step.RETURN_TO_NHAN_Q
                    time.sleep(self.delay)
                    return
                print(
                    f"[NHAN_NV] Qua {self.nhan_nv_stuck_timeout}s nhung chua thay dichuyenNPCnhanQ de click lai."
                )
                self.nhan_nv_wait_started_ts = time.time()
            time.sleep(0.15)

    def _do_button_nhan(self):
        screen = self._capture()
        if screen is None:
            time.sleep(0.2)
            return

        name_done, point_done = self._find_any(screen, self.nhan_q_thanh_cong_images, tolerance=0.74)
        if point_done != (0, 0):
            print(f"[BUTTON_NHAN] Da thay {name_done} -> bo qua click button, chuyen WAIT_NHANQ_DONE")
            self.wait_nhanq_started_ts = time.time()
            self.step = Step.WAIT_NHANQ_DONE
            return

        now = time.time()
        if now - self.last_button_nhan_click_ts < self.button_nhan_click_cooldown:
            print("[BUTTON_NHAN] Da click gan day, dang cho nhanQthanhcong...")
            time.sleep(0.15)
            return

        name_btn, point_btn = self._find_any(screen, self.button_nhan_images, tolerance=0.8)
        if point_btn != (0, 0):
            self._click(point_btn)
            self.last_button_nhan_click_ts = now
            self.wait_nhanq_started_ts = now
            print(f"[BUTTON_NHAN] Match {name_btn} -> click: {point_btn}. Chuyen WAIT_NHANQ_DONE")
            self.step = Step.WAIT_NHANQ_DONE
            time.sleep(0.2)
        else:
            print("[BUTTON_NHAN] Dang cho buttonNhan...")
            time.sleep(0.15)

    def _do_wait_nhanq_done(self):
        name, point = self._scan_any(self.nhan_q_thanh_cong_images, tolerance=0.74)
        if point != (0, 0):
            print(f"[WAIT_NHANQ_DONE] Tim thay {name} -> {point}")
            time.sleep(self.delay)
            self.step = Step.MOVE_TO_CUA_YEU
            return

        if self.wait_nhanq_started_ts > 0 and (time.time() - self.wait_nhanq_started_ts) >= self.button_wait_timeout:
            print("[WAIT_NHANQ_DONE] Qua timeout, quay lai BUTTON_NHAN de click lai.")
            self.step = Step.BUTTON_NHAN
            return

        print("[WAIT_NHANQ_DONE] Dang cho nhanQthanhcong...")
        time.sleep(0.15)

    def _scan_danh_image(self):
        screen = self._capture()
        if screen is None:
            return "", (0, 0)
        return self._find_any(screen, self.danh_images, tolerance=0.78)

    def _do_move_to_cua_yeu(self):
        now = time.time()
        if now - self.last_move_to_danh_click_ts >= self.move_click_cooldown:
            if self._scan_and_click_move(self.move_to_danh_quai_images, "MOVE_TO_CUA_YEU"):
                self.last_move_to_danh_click_ts = now
                time.sleep(self.delay)
                return

        name, point = self._scan_danh_image()
        if point != (0, 0):
            self.danh_active_seen = False
            print(f"[MOVE_TO_CUA_YEU] Tim thay {name} -> {point}, chuyen DANH")
            self.step = Step.DANH
            return

        print("[MOVE_TO_CUA_YEU] Dang cho dichuyenNPCdanhquai / danhQ...")
        time.sleep(0.15)

    def _do_danh(self):
        name_done, point_done = self._scan_any(self.hoan_thanh_q_images, tolerance=0.78)
        if point_done != (0, 0):
            print(f"[DANH] Tim thay {name_done} -> {point_done}")
            if self.return_resume_after_combat:
                print("[DANH] Combat xen trong luong ve Q xong -> quay lai NHAN_Q")
                self.return_resume_after_combat = False
                self.danh_active_seen = False
                self._reset_return_cycle()
                self.step = Step.NHAN_Q
                return
            self.step = Step.WAIT_HOANTHANH_Q
            return

        name, point = self._scan_danh_image()
        if point != (0, 0):
            if self.return_resume_after_combat:
                print(f"[DANH] Dang cho combat xen duong ket thuc ({name})...")
                time.sleep(0.15)
                return

            self.danh_active_seen = True
            self._click(point)
            print(f"[DANH] Match {name} -> click: {point}")
            time.sleep(self.delay)
            return

        if self.danh_active_seen is False:
            print("[DANH] Dang cho trang thai danh hien ra...")
            time.sleep(0.15)
            return

        print("[DANH] Dang cho hoanthanhQ...")
        time.sleep(0.15)

    def _do_wait_hoanthanh_q(self):
        screen = self._capture()
        if screen is None:
            time.sleep(0.2)
            return

        name_done, point_done = self._find_any(screen, self.hoan_thanh_q_images, tolerance=0.78)
        if point_done != (0, 0):
            print(f"[WAIT_HOANTHANH_Q] Tim thay {name_done} -> {point_done}")
            time.sleep(self.delay)
            self.step = Step.HUY_NV
            return

        name_nut, point_nut = self._find_any(screen, self.nut_nv_images, tolerance=0.74)
        if point_nut != (0, 0):
            print(f"[WAIT_HOANTHANH_Q] Da thay {name_nut} -> chuyen HUY_NV")
            self.step = Step.HUY_NV
            return

        name_bo, point_bo = self._find_any(screen, self.bo_nv_images, tolerance=0.76)
        if point_bo != (0, 0):
            print(f"[WAIT_HOANTHANH_Q] Da thay {name_bo} -> chuyen BO_NV")
            self.step = Step.BO_NV
            return

        name_xac, point_xac = self._find_any(screen, self.xac_nhan_bo_q_images, tolerance=0.78)
        if point_xac != (0, 0):
            print(f"[WAIT_HOANTHANH_Q] Da thay {name_xac} -> chuyen XAC_NHAN_BO_Q")
            self.step = Step.XAC_NHAN_BO_Q
            return

        name_close, point_close = self._find_any(screen, self.tat_cs_images, tolerance=0.78)
        if point_close != (0, 0):
            print(f"[WAIT_HOANTHANH_Q] Da thay {name_close} -> chuyen CLOSE_CS")
            self.step = Step.CLOSE_CS
            return

        print("[WAIT_HOANTHANH_Q] Dang cho hoanthanhQ / resync trang thai...")
        time.sleep(0.15)

    def _do_huy_nv(self):
        if self._scan_and_click_any(self.nut_nv_images, label="HUY_NV", tolerance=0.74):
            self.xac_nhan_clicked_this_cycle = False
            print(f"[HUY_NV] Doi {self.cancel_quest_delay}s truoc khi bo NV...")
            time.sleep(self.cancel_quest_delay)
            self.step = Step.BO_NV
        else:
            print("[HUY_NV] Dang cho nutNV / nutNV2...")
            time.sleep(0.15)

    def _do_bo_nv(self):
        name_xac, point_xac = self._scan_any(self.xac_nhan_bo_q_images, tolerance=0.78)
        if point_xac != (0, 0):
            print(f"[BO_NV] Da thay {name_xac} -> chuyen sang XAC_NHAN_BO_Q")
            self.step = Step.XAC_NHAN_BO_Q
            return

        now = time.time()
        if now - self.last_bo_nv_click_ts < self.bo_nv_popup_wait:
            print("[BO_NV] Da click boNV, dang doi hop xac nhan hien ra...")
            time.sleep(0.15)
            return

        clicked = self._scan_and_click_any(self.bo_nv_images, label="BO_NV", tolerance=0.76)
        if clicked:
            self.last_bo_nv_click_ts = now
            print("[BO_NV] Da click boNV, cho popup xacnhanboQ...")
        else:
            print("[BO_NV] Dang cho boNV...")
            time.sleep(0.15)

    def _do_xac_nhan_bo_q(self):
        if self.xac_nhan_clicked_this_cycle:
            name_done, point_done = self._scan_any(self.trang_thai_da_bo_q_images, tolerance=0.76)
            if point_done != (0, 0):
                print(f"[XAC_NHAN_BO_Q] Da thay {name_done} sau khi click Co huy Q -> chuyen CLOSE_CS")
                self.step = Step.CLOSE_CS
                return

            name_close, point_close = self._scan_any(self.tat_cs_images, tolerance=0.78)
            if point_close != (0, 0):
                print(f"[XAC_NHAN_BO_Q] Da thay {name_close} sau khi click Co huy Q -> chuyen CLOSE_CS")
                self.step = Step.CLOSE_CS
                return

            if self.last_xac_nhan_click_ts > 0 and (time.time() - self.last_xac_nhan_click_ts) >= self.xac_nhan_wait_timeout:
                print("[XAC_NHAN_BO_Q] Da click Co huy Q nhung chua thay trang thai done, tiep tuc cho/thu click lai.")

        now = time.time()
        if now - self.last_xac_nhan_click_ts < self.xac_nhan_click_cooldown:
            print("[XAC_NHAN_BO_Q] Dang doi cap nhat trang thai da bo Q...")
            time.sleep(0.15)
            return

        if self._scan_and_click_any(self.xac_nhan_bo_q_images, label="XAC_NHAN_BO_Q", tolerance=0.78):
            self.last_xac_nhan_click_ts = now
            self.xac_nhan_clicked_this_cycle = True
            print("[XAC_NHAN_BO_Q] Da click xacnhanboQ, cho cap nhat...")
        else:
            print("[XAC_NHAN_BO_Q] Dang cho xacnhanboQ...")
            time.sleep(0.15)

    def _do_close_cs(self):
        if self._scan_and_click_any(self.tat_cs_images, label="TAT_CS", tolerance=0.78):
            time.sleep(self.delay)
            self.return_step_clicked_once = False
            self.return_dialog_dismissed_once = False
            self.last_return_status_log_ts = 0.0
            self.return_retry_performed_once = False
            self.last_move_to_nhan_q_click_ts = 0.0
            self.return_combat_guard = False
            self.step = Step.RETURN_TO_NHAN_Q
        else:
            print("[TAT_CS] Dang cho tatCS...")
            time.sleep(0.15)

    def _log_return_wait(self, now):
        if now - self.last_return_status_log_ts >= 5.0:
            print("[RETURN_TO_NHAN_Q] Da click roi, dang doi NPC nhan Q hien lai...")
            self.last_return_status_log_ts = now

    def _reset_return_cycle(self):
        self.return_dialog_dismissed_once = False
        self.last_return_status_log_ts = 0.0
        self.return_retry_performed_once = False
        self.last_move_to_nhan_q_click_ts = 0.0
    def _is_return_retry_due(self, now):
        return (
            self.return_step_clicked_once
            and (now - self.last_move_to_nhan_q_click_ts) >= self.return_retry_timeout
        )

    def _sync_return_progress(self, screen):
        name_xem, point_xem = self._find_any(screen, self.xem_nv_images, tolerance=0.78)
        if point_xem != (0, 0):
            print(f"[RETURN_TO_NHAN_Q] Da thay {name_xem} -> tiep tuc XEM_NV")
            self.step = Step.XEM_NV
            return True

        name_nhan_nv, point_nhan_nv = self._find_any(screen, self.nhan_nv_images, tolerance=0.8)
        if point_nhan_nv != (0, 0):
            print(f"[RETURN_TO_NHAN_Q] Da thay {name_nhan_nv} -> tiep tuc CHON_NV")
            self.step = Step.CHON_NV
            return True

        name_nhan_q, point_nhan_q = self._find_any(screen, self.nhan_images, tolerance=0.76)
        if point_nhan_q != (0, 0):
            print(f"[RETURN_TO_NHAN_Q] Da thay {name_nhan_q} -> tiep tuc NHAN_Q")
            self._reset_return_cycle()
            self.step = Step.NHAN_Q
            return True

        return False

    def _do_return_to_nhan_q(self):
        screen = self._capture()
        if screen is None:
            time.sleep(0.2)
            return

        name_danh, point_danh = self._find_any(screen, self.danh_images, tolerance=0.78)
        if point_danh != (0, 0) and self.return_combat_guard:
            print(f"[RETURN_TO_NHAN_Q] Gap combat xen duong {name_danh} -> tam dung RETURN va chuyen DANH")
            self.return_resume_after_combat = True
            self.danh_active_seen = True
            self.step = Step.DANH
            return

        now = time.time()
        can_click_move = (now - self.last_move_to_nhan_q_click_ts) >= self.move_click_cooldown
        if can_click_move and self._scan_and_click_move(self.move_to_nhan_q_images, "RETURN_TO_NHAN_Q"):
            self.last_move_to_nhan_q_click_ts = now
            self.return_step_clicked_once = True
            time.sleep(self.delay)
            return

        if self._sync_return_progress(screen):
            return

        if self._is_return_retry_due(now) and not self.return_retry_performed_once:
            if self._scan_and_click_move(self.move_to_nhan_q_images, "RETURN_TO_NHAN_Q"):
                self.last_move_to_nhan_q_click_ts = now
                print(f"[RETURN_TO_NHAN_Q] Qua {self.return_retry_timeout}s -> click lai dichuyenNPCnhanQ")
            self.return_retry_performed_once = True
            self.return_step_clicked_once = True
            time.sleep(self.delay)
            return

        if self._sync_return_progress(screen):
            return

        if self.return_step_clicked_once:
            self._log_return_wait(now)
        else:
            print("[RETURN_TO_NHAN_Q] Dang cho dichuyenNPCnhanQ...")

        # If the quest window is still open after returning, close it once with ESC
        # so the script can move on without requiring a manual outside click.
        if self.return_step_clicked_once and self.return_dialog_dismissed_once is False:
            autoUtils.sendKey(self.hwnd, autoUtils.virtualKey.key_ESC.value)
            self.return_dialog_dismissed_once = True
            self.last_return_status_log_ts = now
            self.return_combat_guard = True
            print("[RETURN_TO_NHAN_Q] Da gui ESC de dong cua so nhan Q.")

        time.sleep(self.delay)

    def _run_current_step(self):
        if self.step == Step.NHAN_Q:
            self._do_nhan_q()
        elif self.step == Step.XEM_NV:
            self._do_xem_nv()
        elif self.step == Step.CHON_NV:
            self._do_chon_nv()
        elif self.step == Step.BUTTON_NHAN:
            self._do_button_nhan()
        elif self.step == Step.WAIT_NHANQ_DONE:
            self._do_wait_nhanq_done()
        elif self.step == Step.MOVE_TO_CUA_YEU:
            self._do_move_to_cua_yeu()
        elif self.step == Step.DANH:
            self._do_danh()
        elif self.step == Step.WAIT_HOANTHANH_Q:
            self._do_wait_hoanthanh_q()
        elif self.step == Step.HUY_NV:
            self._do_huy_nv()
        elif self.step == Step.BO_NV:
            self._do_bo_nv()
        elif self.step == Step.XAC_NHAN_BO_Q:
            self._do_xac_nhan_bo_q()
        elif self.step == Step.CLOSE_CS:
            self._do_close_cs()
        elif self.step == Step.RETURN_TO_NHAN_Q:
            self._do_return_to_nhan_q()
        elif self.step == Step.DONE:
            print("Da xong buoc nhan Q -> di chuyen -> danh -> huy nhiem vu -> dong cua so.")

    def run(self):
        print(f"Bat dau Auto Cua Yeu cho cua so: {self.title}")
        print("Nhan Ctrl+C de dung.")
        while True:
            if self._capture() is None:
                time.sleep(1.0)
                continue

            self._run_current_step()
            if self.step == Step.DONE:
                return


def parse_args():
    parser = argparse.ArgumentParser(description="Auto Cua Yeu: buoc 1 - nhan nhiem vu")
    parser.add_argument("--title", required=True, help="Ten chinh xac cua so game")
    parser.add_argument("--delay", type=float, default=0.4, help="Delay chung sau moi click")
    parser.add_argument("--scan-wait", type=float, default=1.6, help="Thoi gian quet anh truoc khi fallback")
    parser.add_argument("--points-file", default="./backup/cua_yeu_points.csv", help="File log diem click")
    parser.add_argument("--gap-ms", type=int, default=2500, help="Khoang cach toi da de gom cung 1 dot click")
    parser.add_argument("--return-y", type=int, default=100, help="Toa do Y fallback (chi dung khi co file log diem)")
    return parser.parse_args()


def main():
    args = parse_args()
    app = AutoCuaYeu(
        title=args.title,
        delay=args.delay,
        scan_wait=args.scan_wait,
        points_file=args.points_file,
        gap_ms=args.gap_ms,
        return_y=args.return_y,
    )
    app.run()


if __name__ == "__main__":
    main()