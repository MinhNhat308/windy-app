from gui import autotrain
import autoUtils
import imgProcess
import time
import sys
import os
import math
import random
import re
import json
import numpy as np
import cv2
from PyQt5 import QtCore
from PyQt5.QtWidgets import *

from autoUtils import thread_with_trace
import win32gui

class trainWindow(QMainWindow,autotrain.Ui_MainWindow):
    def __init__(self):
        super(trainWindow, self).__init__()
        self.setupUi(self)
        self.resize(340, 265)
        self.started = False
        self.chatRadioButton.setText('chat mật')
        self.boxRadioButton.setText('chat riêng')
        self.textBoxList = [self.lineEdit1,self.lineEdit2,self.lineEdit3,self.lineEdit4,self.lineEdit5]
        self.auto = autoTrain()
        self.delayLine.setText('1500')
        self.chatRadioButton.setChecked(True)
        self.startBtn.clicked.connect(self.startClicked)
        self.setupMapPointButtons()
        self.captureDelayMs = 2000
        self.syncMacroModeUi()

    def setupMapPointButtons(self):
        self.mapPointLabel = QLabel('Lấy vị trí map (1 -> 4)', self.centralwidget)
        self.mapPointLabel.setGeometry(176, 150, 155, 16)

        self.mapPointButtons = []
        x_positions = [178, 216, 254, 292]
        for idx, x in enumerate(x_positions, start=1):
            btn = QPushButton(f'{idx}', self.centralwidget)
            btn.setGeometry(x, 170, 34, 24)
            btn.clicked.connect(lambda _=False, i=idx: self.captureMapPoint(i))
            self.mapPointButtons.append(btn)

        self.macroLabel = QLabel('Macro cửa sổ', self.centralwidget)
        self.macroLabel.setGeometry(176, 198, 150, 16)

        self.captureCenterBtn = QPushButton('Tâm', self.centralwidget)
        self.captureCenterBtn.setGeometry(176, 216, 46, 24)
        self.captureCenterBtn.clicked.connect(lambda: self.captureMacroPoint('center'))

        self.captureABtn = QPushButton('A', self.centralwidget)
        self.captureABtn.setGeometry(226, 216, 34, 24)
        self.captureABtn.clicked.connect(lambda: self.captureMacroPoint('a'))

        self.captureBBtn = QPushButton('B', self.centralwidget)
        self.captureBBtn.setGeometry(264, 216, 34, 24)
        self.captureBBtn.clicked.connect(lambda: self.captureMacroPoint('b'))

        self.macroModeBox = QComboBox(self.centralwidget)
        self.macroModeBox.setGeometry(302, 216, 34, 24)
        self.macroModeBox.addItems(['O', '2P'])
        self.macroModeBox.currentIndexChanged.connect(self.onMacroModeChanged)

    def getAnyGameHwnd(self):
        for title_box in self.textBoxList:
            title = title_box.text().strip()
            if title == '':
                continue
            hwnd = autoUtils.getHandle(title)
            if hwnd != 0 and win32gui.IsWindow(hwnd):
                return hwnd
        return 0

    def captureMapPoint(self, point_index):
        hwnd = self.getAnyGameHwnd()
        if hwnd == 0:
            QMessageBox.warning(self, 'Auto Train', 'Không tìm thấy cửa sổ game. Nhập title acc trước rồi bấm lại.')
            return

        QMessageBox.information(
            self,
            'Auto Train',
            f'Đang lấy điểm {point_index}. Trong {self.captureDelayMs // 1000} giây tới, rê chuột vào đúng vị trí trên bản đồ.'
        )
        QtCore.QTimer.singleShot(self.captureDelayMs, lambda i=point_index, h=hwnd: self.finishCaptureMapPoint(i, h))

    def captureMacroPoint(self, point_name):
        hwnd = self.getAnyGameHwnd()
        if hwnd == 0:
            QMessageBox.warning(self, 'Auto Train', 'Không tìm thấy cửa sổ game. Nhập title acc trước rồi bấm lại.')
            return

        name_vi = {'center': 'Tâm', 'a': 'Điểm A', 'b': 'Điểm B'}.get(point_name, point_name)
        QMessageBox.information(
            self,
            'Auto Train',
            f'Đang lấy {name_vi}. Trong {self.captureDelayMs // 1000} giây tới, rê chuột vào vị trí mong muốn trong cửa sổ game.'
        )
        QtCore.QTimer.singleShot(self.captureDelayMs, lambda n=point_name, h=hwnd: self.finishCaptureMacroPoint(n, h))

    def finishCaptureMacroPoint(self, point_name, hwnd):
        if hwnd == 0 or not win32gui.IsWindow(hwnd):
            QMessageBox.warning(self, 'Auto Train', 'Cửa sổ game không còn tồn tại. Lấy điểm lại.')
            return

        screen = imgProcess.captureWindow(hwnd)
        if screen is None:
            QMessageBox.warning(self, 'Auto Train', 'Không capture được cửa sổ game để lấy điểm macro.')
            return

        h, w = screen.shape[0], screen.shape[1]
        sx, sy = win32gui.GetCursorPos()
        cx, cy = win32gui.ScreenToClient(hwnd, (sx, sy))

        if cx < 0 or cy < 0 or cx >= w or cy >= h:
            QMessageBox.warning(self, 'Auto Train', 'Con trỏ chưa nằm trong cửa sổ game khi chụp điểm. Bấm lại.')
            return

        rx = cx / max(1, w)
        ry = cy / max(1, h)
        self.auto.setMacroPoint(point_name, rx, ry)
        QMessageBox.information(self, 'Auto Train', f'Đã lưu {point_name}: ({cx}, {cy})')

    def onMacroModeChanged(self):
        mode = 'circle' if self.macroModeBox.currentText() == 'O' else 'two_point'
        self.auto.setMacroMode(mode)

    def syncMacroModeUi(self):
        mode = str(self.auto.map_cfg.get('macro_mode', 'circle')).lower().strip()
        if mode == 'two_point':
            self.macroModeBox.setCurrentText('2P')
        else:
            self.macroModeBox.setCurrentText('O')

    def finishCaptureMapPoint(self, point_index, hwnd):
        if hwnd == 0 or not win32gui.IsWindow(hwnd):
            QMessageBox.warning(self, 'Auto Train', 'Cửa sổ game không còn tồn tại. Lấy điểm lại.')
            return

        screen = imgProcess.captureWindow(hwnd)
        if screen is None:
            QMessageBox.warning(self, 'Auto Train', 'Không capture được cửa sổ game để lấy vị trí map.')
            return

        h, w = screen.shape[0], screen.shape[1]
        sx, sy = win32gui.GetCursorPos()
        cx, cy = win32gui.ScreenToClient(hwnd, (sx, sy))

        if cx < 0 or cy < 0 or cx >= w or cy >= h:
            QMessageBox.warning(
                self,
                'Auto Train',
                f'Con trỏ chưa nằm trong cửa sổ game khi chụp điểm {point_index}. Bấm nút {point_index} để thử lại.'
            )
            return

        rx = cx / max(1, w)
        ry = cy / max(1, h)
        self.auto.setRoutePoint(point_index, rx, ry)
        QMessageBox.information(self, 'Auto Train', f'Đã lưu điểm {point_index}: ({cx}, {cy})')

    def startClicked(self):
        if self.started is False:
            self.started = True
            self.startBtn.setText('stop')
            self.initData()
            self.auto.start()
        else:
            self.started = False
            self.startBtn.setText('start')
            self.auto.stop()

    def initData(self):
        self.auto.hwnd.clear()
        self.auto.threads.clear()
        self.auto.title.clear()
        self.auto.delay = int(self.delayLine.text()) * 0.001
        for title in self.textBoxList:
            if (title.text().strip() != ""):
                self.auto.title.append(title.text())
        for title in self.auto.title:
            hwnd = autoUtils.getHandle(title)
            self.auto.hwnd.append(hwnd)

        if(self.boxRadioButton.isChecked() == True):
            self.auto.chatrieng = True
        if(self.chatRadioButton.isChecked() == True):
            self.auto.chatrieng = False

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
        self.map_last_click_at = {}
        self.map_not_found_logged_at = {}
        self.map_route_next_index = {}
        self.circle_angle_map = {}
        self.two_point_next_index = {}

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
            'click_interval_seconds': 9.0,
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

    def getMacroTarget(self, hwnd, screen_size):
        mode = str(self.map_cfg.get('macro_mode', 'circle')).lower().strip()

        if mode == 'two_point':
            p_a = self._getRatioPoint('macro_point_a_ratio')
            p_b = self._getRatioPoint('macro_point_b_ratio')
            if p_a is None or p_b is None:
                return (None, None)

            next_idx = self.two_point_next_index.get(hwnd, 0) % 2
            target_ratio = p_a if next_idx == 0 else p_b
            self.two_point_next_index[hwnd] = (next_idx + 1) % 2
            target = self.ratioToPoint(target_ratio, screen_size)
            return (target, f'macro_2p_{"a" if next_idx == 0 else "b"}')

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
        last_click = self.map_last_click_at.get(hwnd, 0)
        if now - last_click < interval:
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
        if len(route_points) > 0:
            next_idx = self.map_route_next_index.get(hwnd, 0) % len(route_points)
            target = self.ratioToPoint(route_points[next_idx], screen_size)
            source_desc = f'route_point_{next_idx + 1}/{len(route_points)}'
            self.map_route_next_index[hwnd] = (next_idx + 1) % len(route_points)
        else:
            target, source_desc = self.randomPointFromRatioRange(screen_size)

        autoUtils.click(hwnd, target)
        self.map_last_click_at[hwnd] = now
        self.writeRuntimeLog(
            f'map_target_clicked hwnd={hwnd} target={target} source={source_desc} trigger_mode={trigger_mode} '
            f'stuck={is_stuck} map_open_confirmed={map_open_confirmed}'
        )
        return True

    def clickAndTrackStuck(self, hwnd, point, tag):
        autoUtils.click(hwnd, point)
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

    def tryUnstuck(self, hwnd, current_index, patrol_points, screen_size):
        now = time.time()
        repeat_count = self.same_zone_click_count.get(hwnd, 0)
        last_unstuck = self.last_unstuck_at.get(hwnd, 0)

        if repeat_count < self.unstuck_zone_threshold:
            return False
        if now - last_unstuck < self.unstuck_cooldown:
            return False

        other_index = 1 - current_index
        current_base = patrol_points[current_index]
        other_base = patrol_points[other_index]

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

    def start(self):
        self.writeRuntimeLog('auto_train_start')
        self.map_route_next_index.clear()
        self.circle_angle_map.clear()
        self.two_point_next_index.clear()
        for hwnd in self.hwnd:
            self.createThread(hwnd)
        for thread in self.threads:
            thread.start()
    def stop(self):
        self.writeRuntimeLog('auto_train_stop')
        for thread in self.threads:
            thread.kill()

    def createThread(self,hwnd):
        th = thread_with_trace(target=self.doWork,args=(hwnd,))
        th.daemon = True
        self.threads.append(th)

    def doWork(self, hwnd):
        if (self.chatrieng == False):
            # Patrol in lower-middle area using screen ratios (avoid hardcoded corner click).
            patrol_ratios = [(0.42, 0.74), (0.62, 0.74)]
        else:
            patrol_ratios = [(0.38, 0.67), (0.66, 0.67)]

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

        setup_logged = False

        while (True):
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

            checkFight = imgProcess.findImgPoint (self.sanxuat, screen)
            checkTshp = imgProcess.findImgPoint (self.thiensu, screen)
            checkKetban = imgProcess.findImgPoint (self.ketban, screen)
            if checkTshp != (0, 0):
                autoUtils.click(hwnd, checkTshp)
                time.sleep(1)
            if checkKetban != (0, 0):
                autoUtils.click(hwnd, checkKetban)
                time.sleep(1)
            if checkFight != (0, 0):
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
                    self.clickAndTrackStuck(hwnd, macro_target, macro_source)
                    used_macro = True
                else:
                    self.mapPatrolClick(hwnd, screen, screen_size, is_stuck=is_stuck_now)
                    target_point = patrol_points[target_index]
                    target_point = self.jitterPoint(target_point, screen_size)
                    self.clickAndTrackStuck(hwnd, target_point, f'patrol_p{target_index + 1}')

                self.move_counter[hwnd] = self.move_counter.get(hwnd, 0) + 1
                self.writeRuntimeLog(
                    f'move_step hwnd={hwnd} step={self.move_counter[hwnd]} target={macro_source if used_macro else ("p1" if target_index == 0 else "p2")} '
                    f'motion={motion_score if motion_score is not None else "na"} static_count={self.static_fight_count.get(hwnd, 0)}'
                )

                if not used_macro:
                    unstuck_used = self.tryMotionUnstuck(hwnd, target_index, patrol_points, screen_size)
                    if not unstuck_used:
                        unstuck_used = self.tryUnstuck(hwnd, target_index, patrol_points, screen_size)
                    if not unstuck_used:
                        self.next_point_index[hwnd] = 1 - target_index
            else:
                self.static_fight_count[hwnd] = 0
                self.prev_motion_frame.pop(hwnd, None)
            time.sleep(self.delay)
if __name__ == '__main__':
    app = QApplication(sys.argv)
    win = trainWindow()
    win.show()
    sys.exit(app.exec_())