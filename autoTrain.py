import autoUtils
import imgProcess
import time
import sys
import os
import threading
import math
import random
import re
import json
import numpy as np
import cv2
import csv
import win32api
from PyQt5 import QtCore
from PyQt5.QtWidgets import *
from PyQt5.QtCore import Qt

from autoUtils import thread_with_trace
import win32gui


class ClickLogWorker(QtCore.QObject):
    finished = QtCore.pyqtSignal(list)

    def __init__(self, hwnd, log_file):
        super().__init__()
        self.hwnd = hwnd
        self.log_file = log_file
        self.captured_points = []

    def is_key_pressed(self, vk_code):
        return (win32api.GetAsyncKeyState(vk_code) & 0x8000) != 0

    def run(self):
        """Log mouse clicks until ESC is pressed"""
        print(f"[ClickLogWorker] Started with hwnd={self.hwnd}, log_file={self.log_file}")
        try:
            # Clear or create log file
            os.makedirs(os.path.dirname(self.log_file), exist_ok=True)
            with open(self.log_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(
                    f,
                    fieldnames=['ts', 'event', 'screen_x', 'screen_y', 'client_x', 'client_y', 'width', 'height', 'ratio_x', 'ratio_y']
                )
                writer.writeheader()
            
            print("[ClickLogWorker] Ready to capture clicks. Waiting for clicks...")

            esc_pressed_before = False
            click_count = 0
            while True:
                # Check if ESC is pressed
                if self.is_key_pressed(0x1B):  # VK_ESCAPE = 0x1B
                    if not esc_pressed_before:
                        esc_pressed_before = True
                        print("[ClickLogWorker] ESC pressed")
                        time.sleep(0.2)  # debounce
                else:
                    esc_pressed_before = False

                # Check if left mouse button is clicked
                if self.is_key_pressed(0x01):  # VK_LBUTTON = 0x01
                    print("[ClickLogWorker] Left mouse button clicked")
                    # Get cursor position
                    screen = imgProcess.captureWindow(self.hwnd)
                    if screen is not None:
                        h, w = screen.shape[0], screen.shape[1]
                        sx, sy = win32gui.GetCursorPos()
                        cx, cy = win32gui.ScreenToClient(self.hwnd, (sx, sy))

                        print(f"[ClickLogWorker] Mouse at screen ({sx}, {sy}), client ({cx}, {cy}), window ({w}x{h})")

                        # Only log if cursor is inside window
                        if 0 <= cx < w and 0 <= cy < h:
                            rx = cx / max(1, w)
                            ry = cy / max(1, h)
                            ts = int(time.time() * 1000)

                            # Log to file
                            with open(self.log_file, 'a', newline='', encoding='utf-8') as f:
                                writer = csv.DictWriter(
                                    f,
                                    fieldnames=['ts', 'event', 'screen_x', 'screen_y', 'client_x', 'client_y', 'width', 'height', 'ratio_x', 'ratio_y']
                                )
                                writer.writerow({
                                    'ts': ts,
                                    'event': 'LCLICK',
                                    'screen_x': sx,
                                    'screen_y': sy,
                                    'client_x': cx,
                                    'client_y': cy,
                                    'width': w,
                                    'height': h,
                                    'ratio_x': round(rx, 6),
                                    'ratio_y': round(ry, 6)
                                })

                            self.captured_points.append((cx, cy))
                            click_count += 1
                            print(f"[ClickLogWorker] Recorded click #{click_count}: ({cx}, {cy})")

                            # Wait for mouse button release
                            while self.is_key_pressed(0x01):
                                time.sleep(0.05)
                            time.sleep(0.1)
                        else:
                            print(f"[ClickLogWorker] Click outside window - ignored")
                    else:
                        print("[ClickLogWorker] Failed to capture screen")

                # If ESC was pressed, finish
                if esc_pressed_before and not self.is_key_pressed(0x1B):
                    print("[ClickLogWorker] ESC released - finishing capture")
                    break

                time.sleep(0.05)

        except Exception as e:
            print(f"[ClickLogWorker] ERROR: {e}")
            import traceback
            traceback.print_exc()

        # Load captured points from the log file and return them
        print(f"[ClickLogWorker] Loading points from log...")
        self.loadPointsFromLog()
        print(f"[ClickLogWorker] Emitting {len(self.captured_points)} points")
        self.finished.emit(self.captured_points)

    def loadPointsFromLog(self):
        """Load the most recent burst of clicks from the log file"""
        if not os.path.exists(self.log_file):
            return

        try:
            rows = []
            with open(self.log_file, 'r', newline='', encoding='utf-8') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    try:
                        ts = int(row.get('ts', 0))
                        cx = int(row.get('client_x', 0))
                        cy = int(row.get('client_y', 0))
                        rows.append((ts, cx, cy))
                    except:
                        pass

            if len(rows) == 0:
                self.captured_points = []
                print("[ClickLogWorker] loadPointsFromLog: No rows found")
                return

            print(f"[ClickLogWorker] loadPointsFromLog: Found {len(rows)} rows")

            # Get the latest burst of clicks (within 5000ms - allow user to click 2 points manually)
            gap_ms = 5000
            burst = [rows[-1]]
            for i in range(len(rows) - 2, -1, -1):
                cur = rows[i]
                nxt = burst[-1]
                if nxt[0] - cur[0] <= gap_ms:
                    burst.append(cur)
                else:
                    break

            print(f"[ClickLogWorker] loadPointsFromLog: Burst has {len(burst)} clicks")

            # Deduplicate points
            burst.reverse()
            points = []
            for _, cx, cy in burst:
                if len(points) == 0 or points[-1] != (cx, cy):
                    points.append((cx, cy))

            print(f"[ClickLogWorker] loadPointsFromLog: After dedup: {len(points)} unique points: {points}")
            self.captured_points = points[:2]  # Keep only first 2 unique points
        except Exception as e:
            print(f"[ClickLogWorker] loadPointsFromLog: ERROR: {e}")
            import traceback
            traceback.print_exc()


class trainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('Auto Train - Click Points Logger')
        self.resize(600, 500)
        self.started = False
        self.isLoggingClicks = False
        self.clickLogFile = './backup/auto_train_click_points.csv'
        self.capturedClickPoints = []
        self.auto = autoTrain()
        
        # Setup UI
        self.setupUI()
        self.addLog('[System] autoTrain started. Ready to capture click points.')

    def setupUI(self):
        """Build simplified UI with log, points list, and start button"""
        centralWidget = QWidget()
        self.setCentralWidget(centralWidget)
        
        layout = QVBoxLayout(centralWidget)
        
        # Title
        titleLabel = QLabel('Auto Train - Click Points Logger')
        titleFont = titleLabel.font()
        titleFont.setPointSize(12)
        titleFont.setBold(True)
        titleLabel.setFont(titleFont)
        layout.addWidget(titleLabel)
        
        # Log area
        logLabel = QLabel('Log:')
        layout.addWidget(logLabel)
        
        self.logText = QPlainTextEdit()
        self.logText.setReadOnly(True)
        self.logText.setMaximumHeight(150)
        layout.addWidget(self.logText)
        
        # Points list
        pointsLabel = QLabel('Captured Click Points:')
        layout.addWidget(pointsLabel)
        
        self.pointsList = QListWidget()
        self.pointsList.setMaximumHeight(120)
        layout.addWidget(self.pointsList)
        
        # Buttons layout
        buttonLayout = QHBoxLayout()
        
        self.captureBtn = QPushButton('Lấy 2 điểm (Click + ESC)')
        self.captureBtn.clicked.connect(self.startCaptureClicks)
        buttonLayout.addWidget(self.captureBtn)
        
        self.startBtn = QPushButton('Start')
        self.startBtn.setStyleSheet('background-color: #4CAF50; color: white; font-weight: bold;')
        self.startBtn.clicked.connect(self.startClicked)
        buttonLayout.addWidget(self.startBtn)
        
        layout.addLayout(buttonLayout)
        
        # Account input (optional, for future use)
        accLayout = QHBoxLayout()
        accLabel = QLabel('Account titles (comma separated):')
        self.accInput = QLineEdit()
        self.accInput.setPlaceholderText('e.g., Game Window 1, Game Window 2')
        accLayout.addWidget(accLabel)
        accLayout.addWidget(self.accInput)
        layout.addLayout(accLayout)
        
        layout.addStretch()

    def addLog(self, message):
        """Add message to log"""
        timestamp = time.strftime('%H:%M:%S')
        log_msg = f'[{timestamp}] {message}'
        self.logText.appendPlainText(log_msg)
        # Auto scroll to bottom
        scrollBar = self.logText.verticalScrollBar()
        scrollBar.setValue(scrollBar.maximum())

    def getGameHwnd(self):
        """Get game window handle from account titles"""
        acc_titles = [t.strip() for t in self.accInput.text().split(',') if t.strip()]
        print(f"[UI] getGameHwnd: Looking for titles: {acc_titles}")
        if not acc_titles:
            print("[UI] getGameHwnd: No titles entered!")
            QMessageBox.warning(self, 'Error', 'Please enter at least one account title')
            return 0
        
        for title in acc_titles:
            print(f"[UI] getGameHwnd: Looking for '{title}'...")
            hwnd = autoUtils.getHandle(title)
            print(f"[UI] getGameHwnd: Got hwnd={hwnd}")
            if hwnd != 0 and win32gui.IsWindow(hwnd):
                print(f"[UI] getGameHwnd: Found valid window hwnd={hwnd}")
                return hwnd
        
        print(f"[UI] getGameHwnd: No valid window found")
        QMessageBox.warning(self, 'Error', f'Game window not found. Titles: {acc_titles}')
        return 0

    def startCaptureClicks(self):
        """Start capturing click points"""
        print("[UI] startCaptureClicks called")
        hwnd = self.getGameHwnd()
        if hwnd == 0:
            print("[UI] Failed to get game hwnd")
            return

        self.addLog(f'Started capturing clicks. hwnd={hwnd}. Click 2 points in the game, then press ESC...')
        self.captureBtn.setEnabled(False)
        print("[UI] Creating and starting ClickLogWorker...")
        
        # Start logging in a separate thread
        self.clickLogWorker = ClickLogWorker(hwnd, self.clickLogFile)
        self.clickLogWorker.finished.connect(self.onClickLoggingFinished)
        
        # Start worker in a new thread
        self.clickLogThread = QtCore.QThread()
        self.clickLogWorker.moveToThread(self.clickLogThread)
        
        # Make sure worker starts when thread starts
        def start_worker():
            print("[Worker Thread] Worker thread started, running capture...")
            self.clickLogWorker.run()
        
        self.clickLogThread.started.connect(start_worker)
        self.clickLogThread.start()
        print("[UI] ClickLogWorker thread started")

    def onClickLoggingFinished(self, points):
        """Handle click logging completion"""
        print(f"[UI] onClickLoggingFinished called with {len(points)} points: {points}")
        self.captureBtn.setEnabled(True)
        self.capturedClickPoints = points
        self.isLoggingClicks = False
        
        self.addLog(f'Captured {len(points)} unique click points')
        self.updatePointsList()
        
        if len(points) >= 2:
            # Load the captured points as macro points
            hwnd = self.getGameHwnd()
            if hwnd != 0:
                screen = imgProcess.captureWindow(hwnd)
                if screen is not None:
                    h, w = screen.shape[0], screen.shape[1]
                    
                    # Convert to ratios and save
                    for i, point in enumerate(points[:2]):
                        rx = point[0] / max(1, w)
                        ry = point[1] / max(1, h)
                        point_name = 'a' if i == 0 else 'b'
                        self.auto.setMacroPoint(point_name, rx, ry)
                        self.addLog(f'Saved macro point {point_name.upper()}: ({point[0]}, {point[1]})')

    def updatePointsList(self):
        """Update the points list display"""
        self.pointsList.clear()
        for i, point in enumerate(self.capturedClickPoints, 1):
            item_text = f'Point {i}: ({point[0]}, {point[1]})'
            self.pointsList.addItem(item_text)

    def startClicked(self):
        """Start or stop auto training"""
        if not self.started:
            if len(self.capturedClickPoints) < 2:
                QMessageBox.warning(self, 'Error', 'Please capture at least 2 click points first!')
                return
            
            acc_titles = [t.strip() for t in self.accInput.text().split(',') if t.strip()]
            if not acc_titles:
                QMessageBox.warning(self, 'Error', 'Please enter account titles')
                return
            
            self.started = True
            self.startBtn.setText('Stop')
            self.startBtn.setStyleSheet('background-color: #f44336; color: white; font-weight: bold;')
            self.captureBtn.setEnabled(False)
            self.accInput.setEnabled(False)
            
            print(f"[UI] startClicked: About to initAutoTrain with titles: {acc_titles}")
            self.initAutoTrain(acc_titles)
            print(f"[UI] startClicked: After initAutoTrain, hwnd list: {self.auto.hwnd}")
            print(f"[UI] startClicked: About to call auto.start()")
            self.auto.start()
            print(f"[UI] startClicked: After auto.start()")
            self.addLog('Auto Train started!')
        else:
            self.started = False
            self.startBtn.setText('Start')
            self.startBtn.setStyleSheet('background-color: #4CAF50; color: white; font-weight: bold;')
            self.captureBtn.setEnabled(True)
            self.accInput.setEnabled(True)
            
            self.auto.stop()
            self.addLog('Auto Train stopped!')

    def initAutoTrain(self, acc_titles):
        """Initialize auto train with account titles"""
        self.auto.hwnd.clear()
        self.auto.threads.clear()
        self.auto.title.clear()
        self.auto.title = acc_titles
        
        for title in acc_titles:
            hwnd = autoUtils.getHandle(title)
            if hwnd != 0:
                self.auto.hwnd.append(hwnd)
                self.addLog(f'Added account: {title}')



class autoTrain():
    def __init__(self):
        self.sanxuat = imgProcess.getImg('./img/sanxuat.png')
        self.thiensu = imgProcess.getImg('./img/ok.png')
        self.ketban = imgProcess.getImg('./img/khong.png')
        self.chatrieng = False
        self.threads = []
        self.title = []
        self.hwnd = []
        self.delay = 0.5
        self.next_point_index = {}
        self.move_counter = {}
        self.runtime_log_path = './backup/auto_train_runtime.log'
        self.base_client_size = (1050, 686)
        self.last_click_zone = {}
        self.same_zone_click_count = {}
        self.last_unstuck_at = {}
        self.unstuck_zone_threshold = 3
        self.unstuck_cooldown = 6.0
        self.corner_stuck_level = {}
        self.logged_scale_for_hwnd = set()
        self.click_jitter = 10
        self.prev_motion_frame = {}
        self.static_fight_count = {}
        self.motion_static_threshold = 2.2
        self.motion_trigger_count = 3
        self.coord_last_value = {}
        self.coord_last_changed_at = {}
        self.coord_last_read_at = {}
        self.coord_poll_interval = 1.0
        self.coord_stuck_seconds = 6.0
        self.map_cfg_path = './account/auto_train_map_config.json'
        self.map_cfg = self.loadMapConfig()
        self.map_button_imgs = []
        self.map_open_indicator_imgs = []
        self.teleport_templates = []
        if self.map_cfg.get('enabled', False):
            map_img_paths = [
                self.map_cfg.get('map_button_image', './img/image.png'),
                './img/daily/nhanbando.png',
                './img/image.png'
            ]
            seen = set()
            for p in map_img_paths:
                if p in seen:
                    continue
                seen.add(p)
                if os.path.exists(p):
                    self.map_button_imgs.append(imgProcess.getImg(p))

            for p in ['./img/truma/loadmap.png', './img/daily/nhanbando.png']:
                if os.path.exists(p):
                    self.map_open_indicator_imgs.append(imgProcess.getImg(p))

            # Auto-load templates that represent teleports/portals to avoid clicking them.
            tele_keywords = ['tele', 'portal', 'warp']
            img_root = './img'
            for root, _, files in os.walk(img_root):
                for name in files:
                    lower_name = name.lower()
                    if not any(k in lower_name for k in tele_keywords):
                        continue
                    if not lower_name.endswith(('.png', '.jpg', '.jpeg', '.bmp', '.webp')):
                        continue
                    full_path = os.path.join(root, name).replace('\\', '/')
                    tpl = imgProcess.getImg(full_path)
                    if tpl is not None:
                        self.teleport_templates.append((full_path, tpl))

            if len(self.teleport_templates) > 0:
                self.writeRuntimeLog(f'tele_templates_loaded count={len(self.teleport_templates)}')
        self.map_last_click_at = {}
        self.map_not_found_logged_at = {}
        self.map_route_next_index = {}
        self.circle_angle_map = {}
        self.two_point_next_index = {}
        self.turn_in_battle = {}
        self.turn_last_battle_end_at = {}
        self.turn_next_move_at = {}
        self.brightness_baseline = {}
        self.brightness_dark_streak = {}
        self.brightness_bright_streak = {}
        self.brightness_is_battle = {}
        self.running = False
        self.two_point_click_interval = 5.0

    def writeRuntimeLog(self, message):
        try:
            now = time.strftime('%Y-%m-%d %H:%M:%S')
            log_dir = os.path.dirname(self.runtime_log_path)
            if log_dir:
                os.makedirs(log_dir, exist_ok=True)
            with open(self.runtime_log_path, 'a', encoding='utf-8') as f:
                f.write(f'[{now}] {message}\n')
        except Exception:
            pass

    def loadMapConfig(self):
        default_cfg = {
            'enabled': True,
            'map_button_image': './img/image.png',
            'click_interval_seconds': 3.5,
            'stuck_repath_interval_seconds': 1.3,
            'safe_edge_margin_ratio': 0.11,
            'corner_escape_enabled': True,
            'corner_escape_trigger_repeat': 5,
            'corner_escape_push_px': 240,
            'corner_escape_side_px': 170,
            'tele_avoid_enabled': True,
            'tele_avoid_tolerance': 0.72,
            'tele_avoid_radius_px': 115,
            'turn_based_mode': True,
            'turn_move_interval_min_seconds': 0.45,
            'turn_move_interval_max_seconds': 0.9,
            'turn_post_battle_wait_seconds': 0.35,
            'brightness_detection_enabled': True,
            'brightness_enter_battle_delta': 14.0,
            'brightness_exit_battle_delta': 9.0,
            'brightness_min_dark_threshold': 65.0,
            'brightness_streak_need': 2,
            'macro_mode': 'circle',
            'macro_center_ratio': None,
            'macro_point_a_ratio': None,
            'macro_point_b_ratio': None,
            'macro_circle_radius_px': 120,
            'always_patrol': False,
            'map_trigger_mode': 'always',
            'map_coord_max': {
                'x': 200,
                'y': 200
            },
            'map_click_area_ratio': {
                'x_min': 0.16,
                'x_max': 0.86,
                'y_min': 0.14,
                'y_max': 0.82
            },
            'target_range_ratio': {
                'x_min': 0.42,
                'x_max': 0.66,
                'y_min': 0.22,
                'y_max': 0.46
            },
            'map_route_points_ratio': [None, None, None, None]
        }

        try:
            cfg_dir = os.path.dirname(self.map_cfg_path)
            if cfg_dir:
                os.makedirs(cfg_dir, exist_ok=True)

            if not os.path.exists(self.map_cfg_path):
                with open(self.map_cfg_path, 'w', encoding='utf-8') as f:
                    json.dump(default_cfg, f, ensure_ascii=False, indent=2)
                return default_cfg

            with open(self.map_cfg_path, 'r', encoding='utf-8') as f:
                cfg = json.load(f)

            if not isinstance(cfg, dict):
                return default_cfg

            for k, v in default_cfg.items():
                if k not in cfg:
                    cfg[k] = v

            tr = cfg.get('target_range_ratio', {})
            if not isinstance(tr, dict):
                cfg['target_range_ratio'] = default_cfg['target_range_ratio'].copy()
            else:
                for k, v in default_cfg['target_range_ratio'].items():
                    if k not in tr:
                        tr[k] = v

            area = cfg.get('map_click_area_ratio', {})
            if not isinstance(area, dict):
                cfg['map_click_area_ratio'] = default_cfg['map_click_area_ratio'].copy()
            else:
                for k, v in default_cfg['map_click_area_ratio'].items():
                    if k not in area:
                        area[k] = v

            mc = cfg.get('map_coord_max', {})
            if not isinstance(mc, dict):
                cfg['map_coord_max'] = default_cfg['map_coord_max'].copy()
            else:
                for k, v in default_cfg['map_coord_max'].items():
                    if k not in mc:
                        mc[k] = v

            route = cfg.get('map_route_points_ratio', None)
            if not isinstance(route, list):
                cfg['map_route_points_ratio'] = [None, None, None, None]
            else:
                route = route[:4]
                while len(route) < 4:
                    route.append(None)
                cfg['map_route_points_ratio'] = route

            return cfg
        except Exception:
            return default_cfg

    def _setRatioPointCfg(self, key, rx, ry):
        rx = max(0.0, min(1.0, float(rx)))
        ry = max(0.0, min(1.0, float(ry)))
        self.map_cfg[key] = {'x': round(rx, 6), 'y': round(ry, 6)}
        self.saveMapConfig()

    def setMacroMode(self, mode):
        mode = str(mode).strip().lower()
        if mode not in ['circle', 'two_point']:
            mode = 'circle'
        self.map_cfg['macro_mode'] = mode
        self.saveMapConfig()
        self.writeRuntimeLog(f'macro_mode_set mode={mode}')

    def setMacroPoint(self, point_name, rx, ry):
        key_map = {
            'center': 'macro_center_ratio',
            'a': 'macro_point_a_ratio',
            'b': 'macro_point_b_ratio'
        }
        cfg_key = key_map.get(str(point_name).lower().strip())
        if cfg_key is None:
            return
        self._setRatioPointCfg(cfg_key, rx, ry)
        self.writeRuntimeLog(f'macro_point_saved name={point_name} ratio=({rx:.3f},{ry:.3f})')

    def _getRatioPoint(self, key):
        item = self.map_cfg.get(key)
        if not isinstance(item, dict):
            return None
        if 'x' not in item or 'y' not in item:
            return None
        rx = float(item['x'])
        ry = float(item['y'])
        if not (0.0 <= rx <= 1.0 and 0.0 <= ry <= 1.0):
            return None
        return (rx, ry)

    def hasTwoMacroPoints(self):
        return self._getRatioPoint('macro_point_a_ratio') is not None and self._getRatioPoint('macro_point_b_ratio') is not None

    def getMacroTarget(self, hwnd, screen_size):
        # Prioritize 2-point mode if both points are defined (like cua_yeu behavior)
        p_a = self._getRatioPoint('macro_point_a_ratio')
        p_b = self._getRatioPoint('macro_point_b_ratio')
        if p_a is not None and p_b is not None:
            next_idx = self.two_point_next_index.get(hwnd, 0) % 2
            target_ratio = p_a if next_idx == 0 else p_b
            self.two_point_next_index[hwnd] = (next_idx + 1) % 2
            target = self.ratioToPoint(target_ratio, screen_size)
            return (target, f'macro_2p_{"a" if next_idx == 0 else "b"}')

        # Fall back to circle mode if configured
        mode = str(self.map_cfg.get('macro_mode', 'circle')).lower().strip()
        if mode == 'two_point' and (p_a is None or p_b is None):
            return (None, None)

        center_ratio = self._getRatioPoint('macro_center_ratio')
        if center_ratio is None:
            return (None, None)

        center = self.ratioToPoint(center_ratio, screen_size)
        radius_px = int(float(self.map_cfg.get('macro_circle_radius_px', 120)))
        radius_px = max(25, min(radius_px, min(screen_size[0], screen_size[1]) // 3))

        angle = float(self.circle_angle_map.get(hwnd, 0.0))
        self.circle_angle_map[hwnd] = (angle + 45.0) % 360.0
        rad = math.radians(angle)

        point = (
            int(center[0] + math.cos(rad) * radius_px),
            int(center[1] + math.sin(rad) * radius_px)
        )
        point = self.clampPoint(point, screen_size)
        return (point, 'macro_circle')

    def saveMapConfig(self):
        try:
            cfg_dir = os.path.dirname(self.map_cfg_path)
            if cfg_dir:
                os.makedirs(cfg_dir, exist_ok=True)
            with open(self.map_cfg_path, 'w', encoding='utf-8') as f:
                json.dump(self.map_cfg, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def setRoutePoint(self, point_index, rx, ry):
        idx = max(1, min(4, int(point_index))) - 1
        route = self.map_cfg.get('map_route_points_ratio', [None, None, None, None])
        if not isinstance(route, list):
            route = [None, None, None, None]
        while len(route) < 4:
            route.append(None)

        rx = max(0.0, min(1.0, float(rx)))
        ry = max(0.0, min(1.0, float(ry)))
        route[idx] = {'x': round(rx, 6), 'y': round(ry, 6)}
        self.map_cfg['map_route_points_ratio'] = route
        self.saveMapConfig()
        self.writeRuntimeLog(f'map_route_saved point={idx + 1} ratio=({rx:.3f},{ry:.3f})')

    def getRoutePoints(self):
        route = self.map_cfg.get('map_route_points_ratio', [])
        points = []
        if not isinstance(route, list):
            return points
        for item in route:
            if not isinstance(item, dict):
                continue
            if 'x' not in item or 'y' not in item:
                continue
            rx = float(item['x'])
            ry = float(item['y'])
            if 0.0 <= rx <= 1.0 and 0.0 <= ry <= 1.0:
                points.append((rx, ry))
        return points

    def clampPoint(self, point, size):
        x = max(10, min(int(point[0]), size[0] - 10))
        y = max(10, min(int(point[1]), size[1] - 10))
        return (x, y)

    def scalePoint(self, point, size):
        base_w, base_h = self.base_client_size
        w, h = size
        if base_w <= 0 or base_h <= 0:
            return point
        scaled = (
            int(round(point[0] * (w / base_w))),
            int(round(point[1] * (h / base_h)))
        )
        return self.clampPoint(scaled, size)

    def ratioToPoint(self, ratio_point, size):
        w, h = size
        return self.clampPoint((int(round(w * ratio_point[0])), int(round(h * ratio_point[1]))), size)

    def jitterPoint(self, point, size):
        dx = random.randint(-self.click_jitter, self.click_jitter)
        dy = random.randint(-self.click_jitter, self.click_jitter)
        return self.clampPoint((point[0] + dx, point[1] + dy), size)

    def keepPointAwayFromEdge(self, point, size):
        w, h = size
        ratio = float(self.map_cfg.get('safe_edge_margin_ratio', 0.11))
        ratio = max(0.03, min(0.25, ratio))
        margin = int(min(w, h) * ratio)
        margin = max(14, min(margin, 180))

        x = max(margin, min(int(point[0]), w - margin))
        y = max(margin, min(int(point[1]), h - margin))
        return (x, y)

    def findTeleportPoints(self, screen):
        points = []
        if screen is None:
            return points
        if not bool(self.map_cfg.get('tele_avoid_enabled', True)):
            return points
        if len(self.teleport_templates) == 0:
            return points

        tolerance = float(self.map_cfg.get('tele_avoid_tolerance', 0.72))
        tolerance = max(0.55, min(0.95, tolerance))

        for path, tpl in self.teleport_templates:
            p = imgProcess.findImgPoint(tpl, screen, tolerance)
            if p == (0, 0):
                continue

            duplicated = False
            for ex in points:
                if math.hypot(ex[0] - p[0], ex[1] - p[1]) < 16:
                    duplicated = True
                    break
            if not duplicated:
                points.append(p)

        return points

    def avoidForbiddenPoints(self, target, forbidden_points, screen_size):
        if len(forbidden_points) == 0:
            return target, False

        avoid_radius = max(40.0, float(self.map_cfg.get('tele_avoid_radius_px', 115)))

        def min_dist(pt):
            return min(math.hypot(pt[0] - fp[0], pt[1] - fp[1]) for fp in forbidden_points)

        current = self.keepPointAwayFromEdge(target, screen_size)
        if min_dist(current) >= avoid_radius:
            return current, False

        best = current
        best_score = min_dist(current)

        for _ in range(10):
            angle = random.uniform(0, math.pi * 2)
            r = avoid_radius + random.uniform(10, 40)
            candidate = (
                int(current[0] + math.cos(angle) * r),
                int(current[1] + math.sin(angle) * r)
            )
            candidate = self.keepPointAwayFromEdge(candidate, screen_size)
            score = min_dist(candidate)
            if score > best_score:
                best = candidate
                best_score = score
            if score >= avoid_radius:
                return candidate, True

        return best, (best != current)

    def randomPointFromRatioRange(self, size):
        tr = self.map_cfg.get('target_range_ratio', {})
        x_min = float(tr.get('x_min', 0.42))
        x_max = float(tr.get('x_max', 0.66))
        y_min = float(tr.get('y_min', 0.22))
        y_max = float(tr.get('y_max', 0.46))

        # Mode A: ratio [0..1]
        if max(abs(x_min), abs(x_max), abs(y_min), abs(y_max)) <= 1.5:
            x_min = max(0.0, min(1.0, x_min))
            x_max = max(0.0, min(1.0, x_max))
            y_min = max(0.0, min(1.0, y_min))
            y_max = max(0.0, min(1.0, y_max))

            if x_min > x_max:
                x_min, x_max = x_max, x_min
            if y_min > y_max:
                y_min, y_max = y_max, y_min

            rx = random.uniform(x_min, x_max)
            ry = random.uniform(y_min, y_max)
            return self.ratioToPoint((rx, ry), size), f'ratio({rx:.3f},{ry:.3f})'

        # Mode B: game coordinates (e.g. 100..170 in a 0..200 map)
        map_max = self.map_cfg.get('map_coord_max', {})
        max_x = max(1.0, float(map_max.get('x', 200)))
        max_y = max(1.0, float(map_max.get('y', 200)))

        if x_min > x_max:
            x_min, x_max = x_max, x_min
        if y_min > y_max:
            y_min, y_max = y_max, y_min

        gx = random.uniform(x_min, x_max)
        gy = random.uniform(y_min, y_max)
        gx = max(0.0, min(max_x, gx))
        gy = max(0.0, min(max_y, gy))

        area = self.map_cfg.get('map_click_area_ratio', {})
        ax0 = float(area.get('x_min', 0.16))
        ax1 = float(area.get('x_max', 0.86))
        ay0 = float(area.get('y_min', 0.14))
        ay1 = float(area.get('y_max', 0.82))

        ax0 = max(0.0, min(1.0, ax0))
        ax1 = max(0.0, min(1.0, ax1))
        ay0 = max(0.0, min(1.0, ay0))
        ay1 = max(0.0, min(1.0, ay1))

        if ax0 > ax1:
            ax0, ax1 = ax1, ax0
        if ay0 > ay1:
            ay0, ay1 = ay1, ay0

        rx = ax0 + (gx / max_x) * (ax1 - ax0)
        ry = ay0 + (gy / max_y) * (ay1 - ay0)
        return self.ratioToPoint((rx, ry), size), f'game_coord({gx:.1f},{gy:.1f})'

    def mapPatrolClick(self, hwnd, screen, screen_size, is_stuck=False):
        if not self.map_cfg.get('enabled', False):
            return False
        if len(self.map_button_imgs) == 0:
            return False

        trigger_mode = str(self.map_cfg.get('map_trigger_mode', 'always')).lower().strip()
        if trigger_mode not in ['always', 'stuck']:
            trigger_mode = 'always' if bool(self.map_cfg.get('always_patrol', False)) else 'stuck'

        if trigger_mode == 'stuck' and not is_stuck:
            return False

        now = time.time()
        interval = float(self.map_cfg.get('click_interval_seconds', 9.0))
        stuck_interval = max(0.4, float(self.map_cfg.get('stuck_repath_interval_seconds', 2.2)))
        required_interval = stuck_interval if is_stuck else interval
        last_click = self.map_last_click_at.get(hwnd, 0)
        if now - last_click < required_interval:
            return False

        p_map_btn = (0, 0)
        for tpl in self.map_button_imgs:
            p_map_btn = imgProcess.findImgPoint(tpl, screen, 0.68)
            if p_map_btn != (0, 0):
                break

        if p_map_btn == (0, 0):
            last_not_found = self.map_not_found_logged_at.get(hwnd, 0)
            if now - last_not_found >= 8.0:
                self.writeRuntimeLog(f'map_button_not_found hwnd={hwnd} trigger_mode={trigger_mode}')
                self.map_not_found_logged_at[hwnd] = now
            return False

        autoUtils.click(hwnd, p_map_btn)
        self.writeRuntimeLog(f'map_button_clicked hwnd={hwnd} point={p_map_btn} trigger_mode={trigger_mode} stuck={is_stuck} via=post')
        time.sleep(0.18)

        map_open_confirmed = True
        if len(self.map_open_indicator_imgs) > 0:
            map_open_confirmed = False

            def detect_map_open():
                screen_after_local = imgProcess.captureWindow(hwnd)
                if screen_after_local is None:
                    return (False, (0, 0))
                for tpl in self.map_open_indicator_imgs:
                    p_open_local = imgProcess.findImgPoint(tpl, screen_after_local, 0.62)
                    if p_open_local != (0, 0):
                        return (True, p_open_local)
                return (False, (0, 0))

            opened, p_open = detect_map_open()
            if opened:
                map_open_confirmed = True
                self.writeRuntimeLog(f'map_open_detected hwnd={hwnd} point={p_open}')
            else:
                # Retry with synchronous click for UI elements that ignore PostMessage.
                autoUtils.clickusingSend(hwnd, p_map_btn)
                self.writeRuntimeLog(f'map_button_retry hwnd={hwnd} point={p_map_btn} via=send')
                time.sleep(0.25)
                opened, p_open = detect_map_open()
                if opened:
                    map_open_confirmed = True
                    self.writeRuntimeLog(f'map_open_detected hwnd={hwnd} point={p_open} retry=1')
                else:
                    self.writeRuntimeLog(f'map_open_not_detected hwnd={hwnd} continue_target_click=1')

        route_points = self.getRoutePoints()
        if len(route_points) > 0 and not is_stuck:
            next_idx = self.map_route_next_index.get(hwnd, 0) % len(route_points)
            target = self.ratioToPoint(route_points[next_idx], screen_size)
            source_desc = f'route_point_{next_idx + 1}/{len(route_points)}'
            self.map_route_next_index[hwnd] = (next_idx + 1) % len(route_points)
        else:
            target, source_desc = self.randomPointFromRatioRange(screen_size)
            if is_stuck:
                source_desc += '_stuck_repath'

        target = self.keepPointAwayFromEdge(target, screen_size)

        tele_points = []
        if bool(self.map_cfg.get('tele_avoid_enabled', True)):
            screen_for_tele = imgProcess.captureWindow(hwnd)
            if screen_for_tele is None:
                screen_for_tele = screen
            tele_points = self.findTeleportPoints(screen_for_tele)
            if len(tele_points) > 0:
                adjusted, moved = self.avoidForbiddenPoints(target, tele_points, screen_size)
                if moved:
                    self.writeRuntimeLog(
                        f'tele_avoid_adjusted hwnd={hwnd} from={target} to={adjusted} tele_points={tele_points}'
                    )
                    target = adjusted
                    source_desc += '_avoid_tele'

        autoUtils.click(hwnd, target)
        self.map_last_click_at[hwnd] = now
        self.writeRuntimeLog(
            f'map_target_clicked hwnd={hwnd} target={target} source={source_desc} trigger_mode={trigger_mode} '
            f'stuck={is_stuck} map_open_confirmed={map_open_confirmed}'
        )
        return True

    def clickAndTrackStuck(self, hwnd, point, tag):
        # Send both async and sync click so the game window reliably receives the movement click.
        autoUtils.click(hwnd, point)
        autoUtils.clickusingSend(hwnd, point)
        zone_size = 24
        zone = (point[0] // zone_size, point[1] // zone_size)
        last_zone = self.last_click_zone.get(hwnd)
        if zone == last_zone:
            self.same_zone_click_count[hwnd] = self.same_zone_click_count.get(hwnd, 0) + 1
        else:
            self.same_zone_click_count[hwnd] = 1
            self.last_click_zone[hwnd] = zone

        self.writeRuntimeLog(
            f'move_click hwnd={hwnd} tag={tag} point={point} zone={zone} same_zone_count={self.same_zone_click_count[hwnd]}'
        )

    def doCornerEscape(self, hwnd, current_point, other_point, screen_size, reason='corner'):
        vx = other_point[0] - current_point[0]
        vy = other_point[1] - current_point[1]
        norm = max(1.0, math.hypot(vx, vy))
        ux, uy = vx / norm, vy / norm

        push = max(120, int(float(self.map_cfg.get('corner_escape_push_px', 240))))
        side = max(90, int(float(self.map_cfg.get('corner_escape_side_px', 170))))
        sign = random.choice([-1, 1])

        p1 = (
            int(current_point[0] - ux * push + random.randint(-20, 20)),
            int(current_point[1] - uy * push + random.randint(-20, 20))
        )
        p2 = (
            int(p1[0] + (-uy) * side * sign + random.randint(-16, 16)),
            int(p1[1] + ux * side * sign + random.randint(-16, 16))
        )

        p1 = self.keepPointAwayFromEdge(self.clampPoint(p1, screen_size), screen_size)
        p2 = self.keepPointAwayFromEdge(self.clampPoint(p2, screen_size), screen_size)

        self.writeRuntimeLog(f'corner_escape_start hwnd={hwnd} reason={reason} p1={p1} p2={p2}')
        self.clickAndTrackStuck(hwnd, p1, 'corner_escape_back')
        time.sleep(0.10)
        self.clickAndTrackStuck(hwnd, p2, 'corner_escape_side')
        return True

    def tryUnstuck(self, hwnd, current_index, patrol_points, screen_size):
        now = time.time()
        repeat_count = self.same_zone_click_count.get(hwnd, 0)
        last_unstuck = self.last_unstuck_at.get(hwnd, 0)

        if repeat_count < self.unstuck_zone_threshold:
            self.corner_stuck_level[hwnd] = 0
            return False
        if now - last_unstuck < self.unstuck_cooldown:
            return False

        self.corner_stuck_level[hwnd] = self.corner_stuck_level.get(hwnd, 0) + 1

        other_index = 1 - current_index
        current_base = patrol_points[current_index]
        other_base = patrol_points[other_index]

        corner_enabled = bool(self.map_cfg.get('corner_escape_enabled', True))
        corner_trigger_repeat = max(
            self.unstuck_zone_threshold + 1,
            int(self.map_cfg.get('corner_escape_trigger_repeat', 5))
        )
        if corner_enabled and (repeat_count >= corner_trigger_repeat or self.corner_stuck_level.get(hwnd, 0) >= 2):
            self.writeRuntimeLog(
                f'corner_escape_trigger hwnd={hwnd} repeat={repeat_count} level={self.corner_stuck_level.get(hwnd, 0)}'
            )
            self.doCornerEscape(hwnd, current_base, other_base, screen_size, reason='repeat_stuck')
            self.last_unstuck_at[hwnd] = now
            self.next_point_index[hwnd] = other_index
            self.corner_stuck_level[hwnd] = 0
            return True

        dx = other_base[0] - current_base[0]
        dy = other_base[1] - current_base[1]

        # If two patrol points are too close, force a larger opposite push to break obstacles.
        if abs(dx) + abs(dy) < 40:
            dx = 120 if current_index == 0 else -120
            dy = 0
        else:
            dx *= 2
            dy *= 2

        unstuck_base = (other_base[0] + dx, other_base[1] + dy)
        unstuck_scaled = self.clampPoint(unstuck_base, screen_size)

        self.writeRuntimeLog(
            f'stuck_detected hwnd={hwnd} repeat={repeat_count} current_index={current_index} reverse_click={unstuck_scaled}'
        )
        self.clickAndTrackStuck(hwnd, unstuck_scaled, 'unstuck_reverse')

        self.last_unstuck_at[hwnd] = now
        self.next_point_index[hwnd] = other_index
        return True

    def calcMotionScore(self, hwnd, screen):
        h, w = screen.shape[0], screen.shape[1]
        x0 = int(w * 0.18)
        x1 = int(w * 0.82)
        y0 = int(h * 0.18)
        y1 = int(h * 0.86)

        roi = screen[y0:y1:4, x0:x1:4]
        if roi.size == 0:
            return None

        prev = self.prev_motion_frame.get(hwnd)
        self.prev_motion_frame[hwnd] = roi.copy()
        if prev is None or prev.shape != roi.shape:
            return None

        diff = np.abs(roi.astype(np.int16) - prev.astype(np.int16))
        return float(np.mean(diff))

    def tryMotionUnstuck(self, hwnd, current_index, patrol_points, screen_size):
        now = time.time()
        static_count = self.static_fight_count.get(hwnd, 0)
        last_unstuck = self.last_unstuck_at.get(hwnd, 0)

        if static_count < self.motion_trigger_count:
            return False
        if now - last_unstuck < self.unstuck_cooldown:
            return False

        current_point = patrol_points[current_index]
        other_point = patrol_points[1 - current_index]
        vx = other_point[0] - current_point[0]
        vy = other_point[1] - current_point[1]

        if abs(vx) + abs(vy) < 5:
            vx, vy = 1, 0

        perp_x, perp_y = -vy, vx
        norm = max(1.0, math.hypot(perp_x, perp_y))
        push = 180
        escape_point = (
            int(current_point[0] + (perp_x / norm) * push + random.randint(-24, 24)),
            int(current_point[1] + (perp_y / norm) * push + random.randint(-24, 24))
        )
        escape_point = self.clampPoint(escape_point, screen_size)
        escape_point = self.keepPointAwayFromEdge(escape_point, screen_size)

        corner_enabled = bool(self.map_cfg.get('corner_escape_enabled', True))
        if corner_enabled and static_count >= (self.motion_trigger_count + 2):
            self.writeRuntimeLog(
                f'corner_escape_trigger_motion hwnd={hwnd} static_count={static_count} current={current_point} other={other_point}'
            )
            self.doCornerEscape(hwnd, current_point, other_point, screen_size, reason='motion_stuck')
            self.last_unstuck_at[hwnd] = now
            self.static_fight_count[hwnd] = 0
            self.next_point_index[hwnd] = 1 - current_index
            return True

        self.writeRuntimeLog(
            f'motion_stuck_detected hwnd={hwnd} static_count={static_count} reverse_click={escape_point}'
        )
        self.clickAndTrackStuck(hwnd, escape_point, 'unstuck_motion')

        self.last_unstuck_at[hwnd] = now
        self.static_fight_count[hwnd] = 0
        self.next_point_index[hwnd] = 1 - current_index
        return True

    def extractCoordFromTopRight(self, screen):
        h, w = screen.shape[0], screen.shape[1]
        x0 = int(w * 0.74)
        x1 = int(w * 0.99)
        y0 = int(h * 0.00)
        y1 = int(h * 0.09)

        roi = screen[y0:y1, x0:x1]
        if roi.size == 0:
            return None

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (3, 3), 0)
        gray = cv2.resize(gray, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

        config = '--oem 3 --psm 7 -c tessedit_char_whitelist=0123456789,.- '
        text = imgProcess.pytesseract.image_to_string(binary, config=config)
        if text is None:
            return None

        text = text.strip()
        match = re.search(r'(\d{1,4})\D+(\d{1,4})', text)
        if not match:
            return None

        return (int(match.group(1)), int(match.group(2)), text)

    def updateCoordinateStuckState(self, hwnd, screen):
        now = time.time()
        last_read = self.coord_last_read_at.get(hwnd, 0)
        if now - last_read < self.coord_poll_interval:
            return False
        self.coord_last_read_at[hwnd] = now

        data = self.extractCoordFromTopRight(screen)
        if data is None:
            return False

        coord = (data[0], data[1])
        raw_text = data[2]

        if hwnd not in self.coord_last_value:
            self.coord_last_value[hwnd] = coord
            self.coord_last_changed_at[hwnd] = now
            self.writeRuntimeLog(f'coord_read hwnd={hwnd} coord={coord} raw="{raw_text}"')
            return False

        if coord != self.coord_last_value[hwnd]:
            self.coord_last_value[hwnd] = coord
            self.coord_last_changed_at[hwnd] = now
            self.writeRuntimeLog(f'coord_changed hwnd={hwnd} coord={coord} raw="{raw_text}"')
            return False

        stationary = now - self.coord_last_changed_at.get(hwnd, now)
        self.writeRuntimeLog(f'coord_same hwnd={hwnd} coord={coord} stationary={stationary:.1f}s')
        if stationary >= self.coord_stuck_seconds:
            self.writeRuntimeLog(
                f'coord_stuck_detected hwnd={hwnd} coord={coord} stationary={stationary:.1f}s threshold={self.coord_stuck_seconds:.1f}s'
            )
            return True
        return False

    def calcSceneBrightness(self, screen):
        h, w = screen.shape[0], screen.shape[1]
        x0 = int(w * 0.12)
        x1 = int(w * 0.88)
        y0 = int(h * 0.14)
        y1 = int(h * 0.86)

        roi = screen[y0:y1:4, x0:x1:4]
        if roi.size == 0:
            return None

        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        return float(np.mean(gray))

    def detectBattleState(self, hwnd, screen, check_fight_point):
        icon_outside = check_fight_point != (0, 0)
        if not bool(self.map_cfg.get('brightness_detection_enabled', True)):
            return (not icon_outside), None, None, None, None

        brightness = self.calcSceneBrightness(screen)
        if brightness is None:
            return (not icon_outside), None, None, None, None

        baseline = self.brightness_baseline.get(hwnd)
        if baseline is None:
            baseline = brightness

        if icon_outside:
            baseline = baseline * 0.92 + brightness * 0.08
            self.brightness_baseline[hwnd] = baseline
        else:
            self.brightness_baseline[hwnd] = baseline

        enter_delta = max(3.0, float(self.map_cfg.get('brightness_enter_battle_delta', 14.0)))
        exit_delta = max(2.0, float(self.map_cfg.get('brightness_exit_battle_delta', 9.0)))
        min_dark = max(25.0, float(self.map_cfg.get('brightness_min_dark_threshold', 65.0)))
        streak_need = max(1, int(self.map_cfg.get('brightness_streak_need', 2)))

        dark_threshold = max(min_dark, baseline - enter_delta)
        bright_threshold = max(min_dark + 2.0, baseline - exit_delta)

        dark_streak = self.brightness_dark_streak.get(hwnd, 0)
        bright_streak = self.brightness_bright_streak.get(hwnd, 0)

        if brightness <= dark_threshold:
            dark_streak += 1
            bright_streak = 0
        elif brightness >= bright_threshold:
            bright_streak += 1
            dark_streak = 0

        self.brightness_dark_streak[hwnd] = dark_streak
        self.brightness_bright_streak[hwnd] = bright_streak

        is_battle = self.brightness_is_battle.get(hwnd, not icon_outside)

        if dark_streak >= streak_need:
            is_battle = True
        elif icon_outside and bright_streak >= streak_need:
            is_battle = False

        # Keep icon as a safety fallback when brightness is still in transition.
        if not is_battle and not icon_outside and dark_streak == 0 and bright_streak == 0:
            is_battle = True

        self.brightness_is_battle[hwnd] = is_battle
        return is_battle, brightness, baseline, dark_threshold, bright_threshold

    def start(self):
        print("[autoTrain.start()] START METHOD CALLED!")
        self.running = True
        self.writeRuntimeLog('auto_train_start')
        self.map_route_next_index.clear()
        self.circle_angle_map.clear()
        self.two_point_next_index.clear()
        self.turn_in_battle.clear()
        self.turn_last_battle_end_at.clear()
        self.turn_next_move_at.clear()
        self.brightness_baseline.clear()
        self.brightness_dark_streak.clear()
        self.brightness_bright_streak.clear()
        self.brightness_is_battle.clear()
        print(f"[autoTrain.start()] Creating threads for {len(self.hwnd)} hwnd(s): {self.hwnd}")
        for hwnd in self.hwnd:
            print(f"[autoTrain.start()] Creating thread for hwnd={hwnd}")
            self.createThread(hwnd)
        print(f"[autoTrain.start()] Starting {len(self.threads)} threads")
        for thread in self.threads:
            print(f"[autoTrain.start()] Starting thread: {thread}")
            thread.start()
        print(f"[autoTrain.start()] All threads started!")

    def stop(self):
        self.writeRuntimeLog('auto_train_stop')
        self.running = False
        for thread in self.threads:
            try:
                print(f"[stop] Killing thread: {thread}")
                if hasattr(thread, 'kill'):
                    thread.kill()
                thread.join(timeout=1.0)
            except Exception as e:
                print(f"[stop] Error killing thread: {e}")

    def createThread(self,hwnd):
        print(f"[createThread] Creating thread_with_trace for hwnd={hwnd}")
        try:
            th = threading.Thread(target=self.doWork, args=(hwnd,), daemon=True)
            print(f"[createThread] threading.Thread created: {th}")
        except Exception as e:
            print(f"[createThread] ERROR creating thread_with_trace: {e}")
            import traceback
            traceback.print_exc()
            return
        self.threads.append(th)
        print(f"[createThread] Thread appended to list, total threads: {len(self.threads)}")

    def doWork(self, hwnd):
        print(f"[doWork] STARTED for hwnd={hwnd}!!!")
        if (self.chatrieng == False):
            # Patrol in lower-middle area using screen ratios (avoid hardcoded corner click).
            patrol_ratios = [(0.16, 0.74), (0.84, 0.74)]
        else:
            patrol_ratios = [(0.16, 0.68), (0.84, 0.68)]

        if hwnd not in self.next_point_index:
            self.next_point_index[hwnd] = 0
        if hwnd not in self.move_counter:
            self.move_counter[hwnd] = 0
        if hwnd not in self.same_zone_click_count:
            self.same_zone_click_count[hwnd] = 0
        if hwnd not in self.last_unstuck_at:
            self.last_unstuck_at[hwnd] = 0
        if hwnd not in self.static_fight_count:
            self.static_fight_count[hwnd] = 0
        if hwnd not in self.coord_last_changed_at:
            self.coord_last_changed_at[hwnd] = time.time()
        if hwnd not in self.turn_in_battle:
            self.turn_in_battle[hwnd] = False
        if hwnd not in self.turn_last_battle_end_at:
            self.turn_last_battle_end_at[hwnd] = 0.0
        if hwnd not in self.turn_next_move_at:
            self.turn_next_move_at[hwnd] = 0.0

        setup_logged = False

        while self.running:
            screen = imgProcess.captureWindow(hwnd)
            if screen is None:
                time.sleep(max(0.3, self.delay))
                continue

            screen_h, screen_w = screen.shape[0], screen.shape[1]
            screen_size = (screen_w, screen_h)
            if hwnd not in self.logged_scale_for_hwnd:
                base_w, base_h = self.base_client_size
                sx = screen_w / base_w
                sy = screen_h / base_h
                self.writeRuntimeLog(
                    f'screen_scale hwnd={hwnd} capture={screen_w}x{screen_h} base={base_w}x{base_h} scale_x={sx:.3f} scale_y={sy:.3f}'
                )
                self.logged_scale_for_hwnd.add(hwnd)

            patrol_points = [self.ratioToPoint(patrol_ratios[0], screen_size), self.ratioToPoint(patrol_ratios[1], screen_size)]
            if not setup_logged:
                distance = math.dist(patrol_points[0], patrol_points[1])
                self.writeRuntimeLog(
                    f'train_setup hwnd={hwnd} mode={"chat_rieng" if self.chatrieng else "chat_mat"} p1={patrol_points[0]} p2={patrol_points[1]} distance={distance:.2f}'
                )
                if distance < 30:
                    self.writeRuntimeLog(f'warn_points_too_close hwnd={hwnd} distance={distance:.2f} (looks like straight movement)')
                setup_logged = True

            # If user captured 2 macro points, always patrol between them continuously
            # like move_to_cua_yeu: click each loop without waiting for battle-state checks.
            if self.hasTwoMacroPoints():
                macro_target, macro_source = self.getMacroTarget(hwnd, screen_size)
                if macro_target is not None:
                    macro_target = self.keepPointAwayFromEdge(macro_target, screen_size)
                    self.clickAndTrackStuck(hwnd, macro_target, macro_source)
                    self.move_counter[hwnd] = self.move_counter.get(hwnd, 0) + 1
                    self.writeRuntimeLog(
                        f'move_step hwnd={hwnd} step={self.move_counter[hwnd]} target={macro_source} mode=force_two_point'
                    )
                time.sleep(self.two_point_click_interval)
                continue

            checkFight = imgProcess.findImgPoint (self.sanxuat, screen)
            checkTshp = imgProcess.findImgPoint (self.thiensu, screen)
            checkKetban = imgProcess.findImgPoint (self.ketban, screen)

            is_battle, brightness, brightness_base, dark_th, bright_th = self.detectBattleState(hwnd, screen, checkFight)

            if checkTshp != (0, 0):
                autoUtils.click(hwnd, checkTshp)
                time.sleep(1)
            if checkKetban != (0, 0):
                autoUtils.click(hwnd, checkKetban)
                time.sleep(1)
            if not is_battle:
                now = time.time()
                turn_based_mode = bool(self.map_cfg.get('turn_based_mode', True))

                if self.turn_in_battle.get(hwnd, False):
                    self.turn_in_battle[hwnd] = False
                    self.turn_last_battle_end_at[hwnd] = now
                    self.turn_next_move_at[hwnd] = now + random.uniform(0.2, 0.6)
                    self.writeRuntimeLog(f'turn_battle_end hwnd={hwnd} next_move_at={self.turn_next_move_at[hwnd]:.3f}')

                min_interval = float(self.map_cfg.get('turn_move_interval_min_seconds', 1.2))
                max_interval = float(self.map_cfg.get('turn_move_interval_max_seconds', 2.4))
                if min_interval < 0.2:
                    min_interval = 0.2
                if max_interval < min_interval:
                    max_interval = min_interval

                post_battle_wait = max(0.0, float(self.map_cfg.get('turn_post_battle_wait_seconds', 1.0)))

                # For turn-based games, wait for movement cadence and a short post-battle grace period.
                if turn_based_mode:
                    last_battle_end = self.turn_last_battle_end_at.get(hwnd, 0.0)
                    if now < self.turn_next_move_at.get(hwnd, 0.0) or (now - last_battle_end) < post_battle_wait:
                        time.sleep(self.delay)
                        continue

                coord_stuck = self.updateCoordinateStuckState(hwnd, screen)
                motion_score = self.calcMotionScore(hwnd, screen)
                if motion_score is not None:
                    if motion_score < self.motion_static_threshold:
                        self.static_fight_count[hwnd] = self.static_fight_count.get(hwnd, 0) + 1
                    else:
                        self.static_fight_count[hwnd] = 0

                if coord_stuck:
                    self.static_fight_count[hwnd] = max(self.static_fight_count.get(hwnd, 0), self.motion_trigger_count)

                is_stuck_now = self.static_fight_count.get(hwnd, 0) >= self.motion_trigger_count
                macro_target, macro_source = self.getMacroTarget(hwnd, screen_size)
                used_macro = False
                target_index = self.next_point_index.get(hwnd, 0)

                if macro_target is not None:
                    macro_target = self.keepPointAwayFromEdge(macro_target, screen_size)
                    self.clickAndTrackStuck(hwnd, macro_target, macro_source)
                    used_macro = True
                else:
                    self.mapPatrolClick(hwnd, screen, screen_size, is_stuck=is_stuck_now)
                    target_point = patrol_points[target_index]
                    target_point = self.jitterPoint(target_point, screen_size)
                    target_point = self.keepPointAwayFromEdge(target_point, screen_size)
                    self.clickAndTrackStuck(hwnd, target_point, f'patrol_p{target_index + 1}')

                self.move_counter[hwnd] = self.move_counter.get(hwnd, 0) + 1
                if turn_based_mode:
                    self.turn_next_move_at[hwnd] = now + random.uniform(min_interval, max_interval)
                self.writeRuntimeLog(
                    f'move_step hwnd={hwnd} step={self.move_counter[hwnd]} target={macro_source if used_macro else ("p1" if target_index == 0 else "p2")} '
                    f'motion={motion_score if motion_score is not None else "na"} static_count={self.static_fight_count.get(hwnd, 0)} '
                    f'brightness={brightness if brightness is not None else "na"} base={brightness_base if brightness_base is not None else "na"} '
                    f'dark_th={dark_th if dark_th is not None else "na"} bright_th={bright_th if bright_th is not None else "na"}'
                )

                if not used_macro:
                    unstuck_used = self.tryMotionUnstuck(hwnd, target_index, patrol_points, screen_size)
                    if not unstuck_used:
                        unstuck_used = self.tryUnstuck(hwnd, target_index, patrol_points, screen_size)
                    if not unstuck_used:
                        self.next_point_index[hwnd] = 1 - target_index
            else:
                if not self.turn_in_battle.get(hwnd, False):
                    self.turn_in_battle[hwnd] = True
                    self.writeRuntimeLog(
                        f'turn_battle_start hwnd={hwnd} brightness={brightness if brightness is not None else "na"} '
                        f'base={brightness_base if brightness_base is not None else "na"} '
                        f'dark_th={dark_th if dark_th is not None else "na"}'
                    )
                self.static_fight_count[hwnd] = 0
                self.prev_motion_frame.pop(hwnd, None)
            time.sleep(self.delay)
if __name__ == '__main__':
    app = QApplication(sys.argv)
    win = trainWindow()
    win.show()
    sys.exit(app.exec_())