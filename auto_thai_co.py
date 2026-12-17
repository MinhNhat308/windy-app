from gui import autoTemplate
import imgProcess
import postinput
import sys
import os
import json

import threading
import time
import traceback

import numpy as np
from PyQt5 import QtCore
from PyQt5.QtWidgets import QMainWindow, QLabel, QLineEdit, QPushButton, QApplication, QMessageBox
import win32gui
import win32process
import autoUtils
import enum
from tele_npc_fast import close_handle, open_process_rw, read_map_id

HERE = os.path.dirname(os.path.abspath(__file__))
CLICKS_PATH = os.path.join(HERE, "resources", "thai_co_clicks.json")
# Thánh Ước Địa — home map for Thái Cổ Ma Thần. Fight instance leaves this id.
THAI_CO_HOME_MAP_ID = 20
NPC_THAI_CO = "Thái Cổ Ma Thần"
MAP_THAI_CO = "Thánh Ước Địa"
# NW stand-off tile relative to the boss at (194,52). Standing here renders the
# boss bottom-centre (nameplate ~y=464) with its torso clear of the 12-cell
# skill plate, which is the only geometry where the body click engages.
THAI_CO_STANDOFF = (191, 40)


def _A(rel):
    """Resolve a project-relative asset path against this file's folder."""
    rel = rel.replace("\\", "/")
    if rel.startswith("./"):
        rel = rel[2:]
    return os.path.join(HERE, rel)


DEFAULT_CLICKS = {
    "thai_co_skill": [161, 605],
    "nhiemvu_btn": [982, 649],
    "qphu_tab": [0, 0],
    "thaicomathan": [0, 0],
    "bo_btn": [0, 0],
    "co_btn": [0, 0],
    "dialog_mathan_offset_from_roikhoi": [-68, -124],
    "boss_click": [0, 0],
    # Double-click the grey (empty) part of a HUD HP bar to full-heal (verified
    # live: player red-fill 0.55 -> 1.0). Points sit on the RIGHT half of each
    # bar so they land on empty grey while HP is low; a double-click there
    # heals that actor to full. Native HUD (measured with grid): player bar
    # y≈42 x83-179, pet bar y≈107 x70-173.
    "hp_player": [150, 42],
    "hp_pet": [140, 107],
}


class menu_thai_co(QMainWindow, autoTemplate.Ui_MainWindow):
    def __init__(self):
        super(menu_thai_co, self).__init__()
        self.setupUi(self)
        self.setWindowTitle('Windy - VPT App | Auto Thai Co')
        self.resize(430, 380)
        self.started = False
        self.auto = autoThaiCo()
        self.titleList = [self.lineEdit1, self.lineEdit2, self.lineEdit3, self.lineEdit4, self.lineEdit5]
        self.lineEdit3.setVisible(False)
        self.lineEdit4.setVisible(False)
        self.lineEdit5.setVisible(False)
        self.setupStatsUI()
        self.startBtn.clicked.connect(self.startBtnClicked)
        self.delayLine.setText('500')
        self.statsTimer = QtCore.QTimer(self)
        self.statsTimer.timeout.connect(self.refreshStatsUI)
        self.statsTimer.start(1000)
        self.refreshStatsUI()

    def setupStatsUI(self):
        self.expEstimateLabel = QLabel('exp/1 boss', self.centralwidget)
        self.expEstimateLabel.setGeometry(180, 55, 80, 20)

        self.expEstimateLine = QLineEdit(self.centralwidget)
        self.expEstimateLine.setGeometry(260, 55, 150, 20)
        self.expEstimateLine.setText(str(self.auto.exp_per_loop_estimate))

        self.statsTitleLabel = QLabel('Thong ke realtime', self.centralwidget)
        self.statsTitleLabel.setGeometry(180, 150, 220, 20)

        self.loopCountLabel = QLabel('Vong lap: 0', self.centralwidget)
        self.loopCountLabel.setGeometry(180, 170, 240, 20)

        self.bossCountLabel = QLabel('Boss da an: 0', self.centralwidget)
        self.bossCountLabel.setGeometry(180, 190, 240, 20)

        self.expEstimateTotalLabel = QLabel('EXP uoc tinh: 0', self.centralwidget)
        self.expEstimateTotalLabel.setGeometry(180, 210, 240, 20)

        self.elapsedLabel = QLabel('Thoi gian: 00:00:00', self.centralwidget)
        self.elapsedLabel.setGeometry(180, 230, 240, 20)

        self.loopRateLabel = QLabel('Vong/gio: 0.00', self.centralwidget)
        self.loopRateLabel.setGeometry(180, 250, 240, 20)

        self.stateLabel = QLabel('State: nhanQ1', self.centralwidget)
        self.stateLabel.setGeometry(180, 270, 240, 20)

        self.errorLabel = QLabel('Loi vong lap: 0', self.centralwidget)
        self.errorLabel.setGeometry(180, 290, 240, 20)

        self.brandSignatureLabel = QLabel('Signature: Windy Studio', self.centralwidget)
        self.brandSignatureLabel.setGeometry(260, 333, 160, 20)

        self.startBtn.setGeometry(180, 330, 75, 23)

    def formatNumber(self, num):
        try:
            return f'{int(num):,}'
        except Exception:
            return str(num)

    def refreshStatsUI(self):
        stats = self.auto.getStatsSnapshot()
        self.loopCountLabel.setText(f'Vong lap: {self.formatNumber(stats["loop_count"])}')
        self.bossCountLabel.setText(f'Boss da an: {self.formatNumber(stats["boss_count"])}')
        self.expEstimateTotalLabel.setText(f'EXP uoc tinh: {self.formatNumber(stats["estimated_total_exp"])}')
        self.elapsedLabel.setText(f'Thoi gian: {stats["elapsed_text"]}')
        self.loopRateLabel.setText(f'Vong/gio: {stats["loops_per_hour"]:.2f}')
        self.stateLabel.setText(f'State: {stats["state_name"]}')
        self.errorLabel.setText(f'Loi vong lap: {self.formatNumber(stats["loop_error_count"])}')

    def closeEvent(self, event):
        if self.started == True:
            self.auto.stop()
        event.accept()

    def startBtnClicked(self):
        self.auto.titleList.clear()
        if not self.started:
            self.started = True
            self.startBtn.setText('stop')
            self.auto.delay = int(self.delayLine.text()) * 0.001
            exp_text = self.expEstimateLine.text().replace(',', '').strip()
            try:
                self.auto.exp_per_loop_estimate = int(exp_text) if exp_text != '' else 0
            except Exception:
                self.auto.exp_per_loop_estimate = 0
                self.expEstimateLine.setText('0')
            for item in self.titleList:
                if item.text() != "":
                    self.auto.titleList.append(item.text())
            self.auto.state = state.nhanQ1
            self.auto.startLegacy()

        else:
            self.started = False
            self.startBtn.setText('start')
            self.auto.stop()


class state(enum.Enum):
    nhanQ1 = 1
    danhBoss1 = 2
    boQ1 = 3
    doiKeysangacc2 = 7
    nhanQ2 = 4
    danhBoss2 = 5
    boQ2 = 6
    doiKeysangacc1 = 8


def _as_point(value):
    if not value or len(value) < 2:
        return (0, 0)
    try:
        x, y = int(value[0]), int(value[1])
    except Exception:
        return (0, 0)
    if x <= 0 and y <= 0:
        return (0, 0)
    return (x, y)


class autoThaiCo:
    """
    Thai Co farm:
    - Click cố định (NPC / Nhận / N.vụ / Bỏ) sau calibrate.
    - Hết trận: phòng không đổi map_id (vẫn 20). Theo dõi Bay mất → Bay hiện lại (+Thong tin).
    - Ảnh status còn cần cho vào/ra phòng; thao tác UI dùng tọa độ đã seed.
    """

    def __init__(self, hwnd=None, handle=None, clicks=None, on_log=None):
        # Status templates only (runtime scan)
        self.sanxuat = imgProcess.getImg(_A('./img/thai_co/bay.png'))
        self.thongtin = imgProcess.getImg(_A('./img/thai_co/thongtin.png'))
        self.nhanQ = imgProcess.getImg(_A('./img/nhantraQ/nhan.png'))
        self.nhanQ2 = imgProcess.getImg(_A('./img/nhantraQ/nhan2.png'))
        self.roikhoi = imgProcess.getImg(_A('./img/nhantraQ/roikhoi.png'))
        self.co = imgProcess.getImg(_A('./img/nhantraQ/co.png'))
        self.bo = imgProcess.getImg(_A('./img/thai_co/bo.png'))
        self.thangnhomtruong = imgProcess.getImg(_A('./img/thai_co/thangnhomtruong.png'))
        self.nhiemvuopen = imgProcess.getImg(_A('./img/thai_co/nhiemvuopen.png'))
        close_btn_path = _A('./img/thai_co/dongnhiemvu.png')
        if not os.path.exists(close_btn_path):
            close_btn_path = _A('./img/thai_co/nhiemvu_close.png')
        self.nhiemvuclose = imgProcess.getImg(close_btn_path) if os.path.exists(close_btn_path) else None

        # Calibration-only templates (seed fixed clicks once)
        self._tpl_thaicomathan = imgProcess.getImg(_A('./img/thai_co/thaicomathan.png'))
        self._tpl_thaicoselected = imgProcess.getImg(_A('./img/thai_co/thaicomathanselected.png'))
        self._tpl_qphu = imgProcess.getImg(_A('./img/thai_co/qphu.png'))
        self._tpl_qphuselected = imgProcess.getImg(_A('./img/thai_co/qphuselected.png'))
        npc_danh_path = _A('./img/thai_co/npc_danh.png')
        self._tpl_npc_danh = imgProcess.getImg(npc_danh_path) if os.path.exists(npc_danh_path) else None

        hinh_nhiemvu_path = _A('./img/thai_co/hinh_nhiemvu.png')
        self.hinh_nhiemvu = imgProcess.getImg(hinh_nhiemvu_path) if os.path.exists(hinh_nhiemvu_path) else None
        self.hinh_nhiemvu_backup = []
        for i in range(1, 5):
            hinh_backup_path = _A(f'./img/thai_co/hinh_nhiemvu{i}.png')
            if os.path.exists(hinh_backup_path):
                self.hinh_nhiemvu_backup.append(imgProcess.getImg(hinh_backup_path))

        self.auto_refresh_interval = 300
        self.auto_last_refresh = {}
        self.auto_quick_refresh_interval = 1.2
        self.auto_last_quick_refresh = {}
        self.auto_button_point = (1029, 605)
        self.auto_btn_on = self.loadFirstExistingImage([
            './img/thai_co/Auto.png',
            './img/thai_co/auto.png',
            './img/resetAuto/Auto.png',
            './img/resetAuto/auto.png'
        ])
        self.auto_btn_off = self.loadFirstExistingImage([
            './img/thai_co/Auto_tat.png',
            './img/thai_co/auto_tat.png',
            './img/thai_co/autoTat.png',
            './img/resetAuto/Auto_tat.png',
            './img/resetAuto/auto_tat.png',
            './img/resetAuto/autoTat.png'
        ])
        # Turn-based fight menu Auto (right stack) — NOT the world Auto button
        self.combat_auto = self.loadFirstExistingImage(['./img/auto.png'])
        self.combat_auto_point = (959, 357)
        self.runtime_log_path = './backup/auto_thai_co_runtime.log'
        self.loop_stats_path = './backup/auto_thai_co_loop_stats.txt'
        self.heartbeat_interval = 300
        self.last_heartbeat = 0
        self.loop_error_count = 0
        self.loop_count = 0
        self.loop_stat_interval = 30
        self.last_loop_stat_write = 0
        self.run_started_at = 0
        self.exp_per_loop_estimate = 0

        self.titleList = []
        self.handleList = []
        self.auto_thread = None
        self.delay = 0
        self.state = state.nhanQ1
        self.clickTC = True
        self.clicks = self.loadClicks()
        if clicks:
            self.clicks.update({k: v for k, v in clicks.items()
                                if not str(k).startswith("_")})
        # Single-window mode (UI runner): hwnd/handle supplied up front, so the
        # bot never needs to resolve window titles and never asks for 2 accs.
        self.hwnd = int(hwnd) if hwnd else 0
        self.h = handle
        self.on_log = on_log
        self._stop = threading.Event()
        self._thread = None
        self.cycles = 0
        self.last_cycle_s = 0.0
        # Fight instance keeps map_id=20. Track via Bay UI: Bay gone → in fight;
        # Bay back after that → fight done.
        self._fight_entered = False
        self._fight_saw_ui = False
        self._fight_t0 = 0
        self._auto_clicked_fight = False
        self._last_popup_check = 0.0
        self._home_map_id = THAI_CO_HOME_MAP_ID

    def loadFirstExistingImage(self, paths):
        for path in paths:
            path = _A(path)
            if os.path.exists(path):
                return imgProcess.getImg(path)
        return None

    def loadClicks(self):
        data = dict(DEFAULT_CLICKS)
        try:
            if os.path.isfile(CLICKS_PATH):
                with open(CLICKS_PATH, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    data.update({k: v for k, v in raw.items() if not str(k).startswith("_")})
        except Exception:
            pass
        return data

    def saveClicks(self):
        try:
            os.makedirs(os.path.dirname(CLICKS_PATH), exist_ok=True)
            out = dict(self.clicks)
            out["_comment"] = (
                "Fixed UI clicks for Auto Thai Co. Status still uses bay/thongtin/Auto/nhan only."
            )
            with open(CLICKS_PATH, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=2)
        except Exception as ex:
            self.writeRuntimeLog(f'save_clicks_failed: {ex}')

    def pt(self, key):
        return _as_point(self.clicks.get(key))

    def setPt(self, key, point):
        if point and point != (0, 0):
            self.clicks[key] = [int(point[0]), int(point[1])]
            self.saveClicks()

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

    def writeLoopStats(self):
        try:
            stats = self.getStatsSnapshot()
            log_dir = os.path.dirname(self.loop_stats_path)
            if log_dir:
                os.makedirs(log_dir, exist_ok=True)
            with open(self.loop_stats_path, 'w', encoding='utf-8') as f:
                f.write('Auto Thai Co Loop Stats\n')
                f.write(f'Updated At: {time.strftime("%Y-%m-%d %H:%M:%S")}\n')
                f.write(f'Total Loops: {stats["loop_count"]}\n')
                f.write(f'Boss Kills: {stats["boss_count"]}\n')
                f.write(f'Elapsed: {stats["elapsed_text"]}\n')
                f.write(f'Loops Per Hour: {stats["loops_per_hour"]:.2f}\n')
                f.write(f'State: {stats["state_name"]}\n')
                f.write(f'Loop Errors: {stats["loop_error_count"]}\n')
                f.write(f'Exp Per Loop Estimate: {stats["exp_per_loop_estimate"]}\n')
                f.write(f'Estimated Total EXP: {stats["estimated_total_exp"]}\n')
                f.write(f'MaThan click: {self.pt("thaicomathan")}\n')
        except Exception:
            pass

    def getStatsSnapshot(self):
        now = time.time()
        elapsed_seconds = 0
        if self.run_started_at > 0:
            elapsed_seconds = int(now - self.run_started_at)

        hours = elapsed_seconds // 3600
        minutes = (elapsed_seconds % 3600) // 60
        seconds = elapsed_seconds % 60
        elapsed_text = f'{hours:02d}:{minutes:02d}:{seconds:02d}'

        loops_per_hour = 0.0
        if elapsed_seconds > 0:
            loops_per_hour = self.loop_count * 3600.0 / elapsed_seconds

        return {
            'loop_count': self.loop_count,
            'boss_count': self.loop_count,
            'exp_per_loop_estimate': self.exp_per_loop_estimate,
            'estimated_total_exp': int(self.loop_count * self.exp_per_loop_estimate),
            'elapsed_text': elapsed_text,
            'loops_per_hour': loops_per_hour,
            'state_name': self.state.name,
            'loop_error_count': self.loop_error_count,
        }

    def log(self, message):
        """Emit one log line: runtime file + optional UI callback."""
        self.writeRuntimeLog(message)
        line = f"[{self._elapsed():6.2f}s] {message}"
        if self.on_log is not None:
            try:
                self.on_log(line)
            except Exception:
                pass
        else:
            print(line, flush=True)
        return line

    def _elapsed(self):
        if not self.run_started_at:
            return 0.0
        return time.time() - self.run_started_at

    def stop(self):
        """Ask the loop to stop after the current step (no trace-kill)."""
        self._stop.set()

    def stopped(self):
        return self._stop.is_set()

    def start(self):
        """Single-window entry point used by the desktop UI / API runner."""
        if not self.hwnd:
            self.getHandle()
            if not self.handleList or not self.handleList[0]:
                self.log('Khong tim thay cua so game. Kiem tra title acc roi start lai.')
                return False
            self.hwnd = self.handleList[0]
        self._reset_run_state()
        self._thread = threading.Thread(target=self.run, daemon=True)
        self._thread.start()
        return True

    # Kept for the legacy PyQt window, which still collects titleList.
    def startLegacy(self):
        self.getHandle()
        if len(self.handleList) < 2 or self.handleList[0] == 0 or self.handleList[1] == 0:
            self.log('Khong tim thay du 2 cua so game. Kiem tra title acc roi start lai.')
            return False
        self._reset_run_state()
        self._thread = threading.Thread(
            target=self.run, args=(self.handleList[0], self.handleList[1]), daemon=True)
        self._thread.start()
        return True

    def _reset_run_state(self):
        self._stop.clear()
        self.loop_error_count = 0
        self.loop_count = 0
        self.cycles = 0
        self.last_cycle_s = 0.0
        self.last_heartbeat = 0
        self.last_loop_stat_write = 0
        self._fight_entered = False
        self._fight_saw_ui = False
        self._fight_t0 = 0
        self._auto_clicked_fight = False
        self._tele_once_done = False
        self.state = state.nhanQ1
        self.run_started_at = time.time()
        self.log('Auto Thai Co started')

    def getHandle(self):
        self.handleList.clear()
        for item in self.titleList:
            hwnd = autoUtils.getHandle(item)
            self.handleList.append(hwnd)

    def _uses_two_accounts(self, hwnd2):
        return bool(hwnd2) and hwnd2 != self.hwnd and win32gui.IsWindow(hwnd2)

    def run(self, hwnd1=None, hwnd2=None):
        """Main loop. Single window unless a distinct hwnd2 is passed."""
        hwnd1 = int(hwnd1 or self.hwnd or 0)
        two = self._uses_two_accounts(hwnd2)
        hwnd2 = int(hwnd2) if two else hwnd1
        if not hwnd1 or not win32gui.IsWindow(hwnd1):
            self.log(f'window not found (hwnd1={hwnd1}), stopping')
            return
        if two:
            self.log(f'two-account mode hwnd1={hwnd1} hwnd2={hwnd2}')
        else:
            self.log(f'single-account mode hwnd={hwnd1}')
        cycle_t0 = time.time()
        while not self._stop.is_set():
            try:
                if not win32gui.IsWindow(hwnd1) or (two and not win32gui.IsWindow(hwnd2)):
                    self.getHandle()
                    if len(self.handleList) >= 1 and win32gui.IsWindow(self.handleList[0]):
                        hwnd1 = self.handleList[0]
                        two = self._uses_two_accounts(
                            self.handleList[1] if len(self.handleList) > 1 else 0)
                        hwnd2 = self.handleList[1] if two else hwnd1
                    else:
                        time.sleep(1)
                        continue

                try:
                    (x, y, x1, y1) = win32gui.GetWindowRect(hwnd1)
                except Exception:
                    time.sleep(0.5)
                    continue
                if (x1 - x) != 1066 or (y1 - y) != 724:
                    autoUtils.ResizeWindow(hwnd1)
                if two:
                    try:
                        (a, b, a1, b1) = win32gui.GetWindowRect(hwnd2)
                        if (a1 - a) != 1066 or (b1 - b) != 724:
                            autoUtils.ResizeWindow(hwnd2)
                    except Exception:
                        pass

                now = time.time()
                if now - self.last_heartbeat >= self.heartbeat_interval:
                    self.log(f'heartbeat state={self.state.name} hwnd1={hwnd1} hwnd2={hwnd2}')
                    self.last_heartbeat = now

                before = self.loop_count
                if self.state == state.boQ1:
                    if self.boQ1(hwnd1):
                        self.state = state.nhanQ1

                elif self.state == state.nhanQ1:
                    if self.doNhanQ(hwnd1):
                        self.state = state.danhBoss1

                elif self.state == state.danhBoss1:
                    if self.danhboss(hwnd1):
                        self.loop_count += 1
                        self.clickHinhNhiemVu(hwnd1)
                        self.healFullHp(hwnd1)
                        self.state = state.boQ1

                elif self.state == state.doiKeysangacc2:
                    if self.doiKey(hwnd1):
                        self.state = state.boQ2

                elif self.state == state.boQ2:
                    if self.boQ1(hwnd2):
                        self.state = state.nhanQ2

                elif self.state == state.nhanQ2:
                    if self.doNhanQ(hwnd2):
                        self.state = state.danhBoss2

                elif self.state == state.danhBoss2:
                    if self.danhboss(hwnd2):
                        self.loop_count += 1
                        self.clickHinhNhiemVu(hwnd2)
                        self.healFullHp(hwnd2)
                        self.state = state.boQ2

                elif self.state == state.doiKeysangacc1:
                    if self.doiKey(hwnd2):
                        self.state = state.boQ1

                if self.loop_count > before:
                    total = time.time() - cycle_t0
                    cycle_t0 = time.time()
                    self.cycles = self.loop_count
                    self.last_cycle_s = total
                    self.log(f'cycle {self.cycles} total={total:.1f}s')

                now = time.time()
                if now - self.last_loop_stat_write >= self.loop_stat_interval:
                    self.writeLoopStats()
                    self.last_loop_stat_write = now

                time.sleep(self.delay)
            except SystemExit:
                break
            except Exception as ex:
                self.loop_error_count += 1
                self.log(f'loop_error#{self.loop_error_count}: {ex}')
                self.writeRuntimeLog(traceback.format_exc().strip())
                now = time.time()
                if now - self.last_loop_stat_write >= self.loop_stat_interval:
                    self.writeLoopStats()
                    self.last_loop_stat_write = now
                time.sleep(max(0.5, self.delay))
        self.writeLoopStats()
        self.log(f'stopped (loops={self.loop_count}, errors={self.loop_error_count})')

    def seedClickFromScreen(self, key, screen, templates, tol=0.7):
        if self.pt(key) != (0, 0) or screen is None:
            return self.pt(key)
        for tpl in templates:
            if tpl is None:
                continue
            p = imgProcess.findImgPoint(tpl, screen, tol)
            if p != (0, 0):
                self.setPt(key, p)
                self.writeRuntimeLog(f'seed_click {key}={p}')
                return p
        return (0, 0)

    def clickCombatAuto(self, hwnd) -> bool:
        """Click Auto in turn-based fight menu (right stack), not world Auto."""
        screen = imgProcess.captureWindow(hwnd)
        pt = (0, 0)
        if screen is not None and self.combat_auto is not None:
            p = imgProcess.findImgPoint(self.combat_auto, screen, 0.55)
            # World Auto sits ~y=275 with Bay visible; combat Auto is lower (~350-400).
            if p != (0, 0) and 300 <= int(p[1]) <= 430 and int(p[0]) >= 900:
                pt = p
        if pt == (0, 0):
            pt = self.combat_auto_point or (959, 357)
        autoUtils.click(hwnd, pt)
        time.sleep(0.2)
        self.writeRuntimeLog(f'combat_auto_click {pt}')
        return True

    def setGameAuto(self, hwnd, want_on: bool) -> bool:
        """
        OFF at NPC (world Auto). ON inside fight = combat-menu Auto @ ~959,357
        (world Auto button does nothing in turn-based battle).
        """
        screen = imgProcess.captureWindow(hwnd)
        if screen is None:
            return False

        combat_auto_vis = (
            self.combat_auto is not None
            and imgProcess.findImgPoint(self.combat_auto, screen, 0.55) != (0, 0)
        )
        thongtin_vis = (
            self.thongtin is not None
            and imgProcess.findImgPoint(self.thongtin, screen, 0.7) != (0, 0)
        )
        in_fight_ui = combat_auto_vis or thongtin_vis

        if want_on and in_fight_ui:
            return self.clickCombatAuto(hwnd)

        p_on = (
            imgProcess.findImgPoint(self.auto_btn_on, screen, 0.72)
            if self.auto_btn_on is not None
            else (0, 0)
        )
        p_off = (
            imgProcess.findImgPoint(self.auto_btn_off, screen, 0.72)
            if self.auto_btn_off is not None
            else (0, 0)
        )
        is_on = p_on != (0, 0)
        is_off = p_off != (0, 0)

        if want_on:
            if is_on:
                return True
            pt = p_off if is_off else (self.auto_button_point or (1029, 605))
            autoUtils.click(hwnd, pt)
            time.sleep(0.2)
            return True

        if is_off:
            return True
        if is_on:
            autoUtils.click(hwnd, p_on)
            time.sleep(0.2)
            return True
        return False

    def refreshAutoIfNeeded(self, hwnd, force=False):
        # No auto-click Auto — user controls Auto manually.
        return

    # -------------------------------------------------- idle popup guards
    # These used to fire on every loop iteration: a blind click at (986,46)
    # plus a full-screen template capture, twice per 0.5 s, forever — even in
    # the middle of a fight. That is a lot of stray clicks on the HUD and it
    # was the main source of "random" misbehaviour. They are now throttled to
    # once per POPUP_CHECK_INTERVAL and skipped while a fight is on screen.
    POPUP_CHECK_INTERVAL = 20.0
    POPUP_CANDIDATES = (
        ('./img/ok.png', (450, 300, 660, 470)),
        ('./img/nhantraQ/co.png', (450, 300, 660, 470)),
    )

    def _popup_check(self, hwnd):
        now = time.time()
        if now - getattr(self, '_last_popup_check', 0.0) < self.POPUP_CHECK_INTERVAL:
            return
        self._last_popup_check = now
        screen = imgProcess.captureWindow(hwnd)
        if screen is None:
            return
        # Skip while a fight is on screen: the fight panel shares the HUD area
        # and a stray click there costs a turn.
        p_tt = imgProcess.findImgPoint(self.thongtin, screen, 0.7)
        if p_tt != (0, 0) and int(p_tt[0]) >= 880:
            return
        for path, box in self.POPUP_CANDIDATES:
            tpl = imgProcess.getImg(_A(path))
            if tpl is None:
                continue
            p = imgProcess.findImgPoint(tpl, screen, 0.85)
            if p != (0, 0) and box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]:
                autoUtils.click(hwnd, p)
                time.sleep(0.35)
                self.log(f'popup dismissed {os.path.basename(path)} at {p}')
                return

    def fixThienSu(self, hwnd):
        self._popup_check(hwnd)

    def fixGiaiTru(self, hwnd):
        self._popup_check(hwnd)

    def doiKey(self, hwndkey):
        res = False
        nhom = (850, 649)
        autoUtils.click(hwndkey, nhom)
        time.sleep(0.5)
        screen = imgProcess.captureWindow(hwndkey)
        if screen is None:
            return False
        thangnhom = imgProcess.findImgPoint(self.thangnhomtruong, screen)
        if thangnhom != (0, 0):
            secondKey = (thangnhom[0] + 12, thangnhom[1] - 146)
            autoUtils.click(hwndkey, secondKey)
            time.sleep(0.5)
            autoUtils.click(hwndkey, thangnhom)
            time.sleep(0.5)
            res = True
        return res

    def readMapId(self, hwnd):
        """Current map_id from process memory. -1 if unreadable."""
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            handle = open_process_rw(pid)
            try:
                return int(read_map_id(handle))
            finally:
                close_handle(handle)
        except Exception:
            return -1

    def healFullHp(self, hwnd, times: int = 3):
        """Full-heal player + pet by double-clicking the grey part of each HP bar.

        Verified live on this client: double-clicking the empty (grey) right
        half of the player HP bar took its red fill from 55% to 100%, and the
        pet bar heals the same way. The old implementation only right-clicked
        the bars (which just opens the actor info window and heals nothing), so
        the character went into every fight at partial HP and died.

        Points are fixed HUD coords (hp_player / hp_pet); double-click on the
        right half lands on grey while HP is low and on fill once full, which is
        harmless. Three rounds are plenty to top both actors up.
        """
        player = self.pt("hp_player") or (150, 42)
        pet = self.pt("hp_pet") or (140, 107)
        for _ in range(max(1, int(times))):
            postinput.double_click(hwnd, player)
            time.sleep(0.12)
            postinput.double_click(hwnd, pet)
            time.sleep(0.12)

    def _find_nameplate(self, screen):
        """Locate the Thái Cổ Ma Thần mint-green nameplate; return (cx, cy).

        Template detection is unusable here: npc_danh.png / npc_nhanq.png
        contain the player sprite and match the wrong actor, and the stale
        thaicomathan.png nameplate scores ~0.40 at the current zoom. The boss
        nameplate, however, is a distinctive bright-mint text strip
        (BGR≈193,242,193) ~86 px wide x ~9 px tall, while foliage green is far
        darker. Detect that band directly.
        """
        h, w = screen.shape[:2]
        # World view only: skip HUD (left panel, right buttons, chat, skill bar).
        x0, x1 = 200, min(940, w)
        y0, y1 = 40, min(560, h)
        if x1 <= x0 or y1 <= y0:
            return None
        sub = screen[y0:y1, x0:x1]
        B = sub[..., 0].astype(int)
        G = sub[..., 1].astype(int)
        R = sub[..., 2].astype(int)
        mint = ((G > 200) & (G > R + 25) & (G > B + 25)
                & (np.abs(R - B) < 45) & (R > 120))
        if not mint.any():
            return None
        proj = mint.sum(axis=1)
        rows = np.where(proj >= 5)[0]
        if len(rows) == 0:
            return None
        bands = []
        s = rows[0]
        p = rows[0]
        for r in rows[1:]:
            if r - p > 4:
                bands.append((s, p))
                s = r
            p = r
        bands.append((s, p))
        candidates = []
        for (a, b) in bands:
            if not (6 <= (b - a + 1) <= 22):
                continue
            rowmask = mint[a:b + 1]
            cols = rowmask.sum(axis=0)
            xs = np.where(cols >= 1)[0]
            if len(xs) == 0:
                continue
            runs = []
            rs0 = xs[0]
            pr = xs[0]
            for x in xs[1:]:
                if x - pr > 6:
                    runs.append((rs0, pr))
                    rs0 = x
                pr = x
            runs.append((rs0, pr))
            rs, re = max(runs, key=lambda t: t[1] - t[0])
            width = re - rs
            fill = int(rowmask[:, rs:re + 1].sum())
            if not (60 <= width <= 130) or fill < 60:
                continue
            candidates.append((abs(width - 86), -fill, (rs + re) // 2 + x0,
                               (a + b) // 2 + y0))
        if not candidates:
            return None
        candidates.sort()
        _, _, cx, cy = candidates[0]
        # Sanity gate: from the NW stand-off the boss nameplate always lands in
        # the lower-centre of the play area (measured x 540-620, y 440-510).
        # Detection on a flying / off-screen frame otherwise returns stray mint
        # foliage strips at (855,145) or (690,472), which the body click then
        # follows into empty ground.
        if not (500 <= cx <= 680 and 400 <= cy <= 540):
            return None
        return (int(cx), int(cy))

    def findBossClick(self, hwnd):
        """Return the BODY click point for Thái Cổ Ma Thần (nameplate - 48px).

        Verified live: a plain click on the boss body (≈ nameplate_x,
        nameplate_y-48) starts the turn-based fight, while clicking the
        mid-screen player / right-clicking does nothing. Body is what we want.
        """
        screen = imgProcess.captureWindow(hwnd)
        if screen is None:
            return (0, 0)
        band = self._find_nameplate(screen)
        if band is None:
            return (0, 0)
        cx, cy = band
        body = (int(cx), max(8, int(cy) - 48))
        self.setPt("boss_click", body)
        self.log(f'boss nameplate {(cx, cy)} -> body click {body}')
        return body

    def _in_fight(self, screen):
        """Reliable in-fight signal: the right-hand button column disappears.

        Measured live on this client: while walking the world, the far-right
        vertical column (Nạp / Chế tạo / Luyện / Sản xuất / Auto / Bay) shows
        ~2600-3000 teal pixels; inside the turn-based fight the same strip is
        empty (~100 px, just the rounded frame edge). This is far more stable
        than template matching thongtin.png / bay.png, which both false-positive
        on the world HUD.
        """
        if screen is None:
            return False
        h, w = screen.shape[:2]
        x0, x1 = int(w * 0.94), int(w * 0.995)
        y0, y1 = int(h * 0.15), int(h * 0.62)
        roi = screen[y0:y1, x0:x1]
        B, G, R = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
        teal = int(((G > 120) & (B > 90) & (R < 110) & (G > R + 30)).sum())
        return teal < 800

    def danhboss(self, hwnd):
        # Done when the fight UI (right button column) returns after the battle.
        # (Thai Co room does NOT change map_id — stays 20.)
        if self._stop.is_set():
            return False
        screen = imgProcess.captureWindow(hwnd)
        if screen is None:
            return False

        fighting = self._in_fight(screen)
        if fighting:
            self._out_fight_streak = 0
            if not getattr(self, "_fight_saw_ui", False):
                self._fight_t0 = time.time()
                self._auto_clicked_fight = False
            self._fight_entered = True
            self._fight_saw_ui = True
            self._engage_combat_auto(hwnd)
            return False

        # Was in a fight and the sidebar is back -> battle finished.
        # Debounce: the sidebar can flicker back for a single frame mid-fight
        # (animation stall), which would otherwise be read as "fight over".
        if getattr(self, "_fight_saw_ui", False):
            self._out_fight_streak = getattr(self, "_out_fight_streak", 0) + 1
            t0 = getattr(self, "_fight_t0", 0) or 0
            if self._out_fight_streak < 3:
                return False
            if t0 and (time.time() - t0) >= 8.0:
                self._fight_entered = False
                self._fight_saw_ui = False
                self._fight_t0 = 0
                self._out_fight_streak = 0
                self._auto_clicked_fight = False
                # A death respawns the character on map 38 (Bàng Bốc Thánh) or
                # map 9, NOT home. The sidebar also returns on death, so the
                # same "fight finished" signal fires either way. Distinguish by
                # map id: a real win stays on the home map (fight instance keeps
                # map_id=20); a death drops us elsewhere. Death must NOT count as
                # a cycle — recover the map and keep engaging.
                mid = self.readMapId(hwnd)
                if mid != -1 and mid != THAI_CO_HOME_MAP_ID:
                    self.log(f'died in fight (respawn map_id={mid}), recovering')
                    self._ensure_home_map(hwnd)
                    return False
                self.log('fight finished, sidebar back')
                return True

        # Map guard. Measured live: any ground click on this map walks the
        # character 100-190 units and has twice pushed it through the map gate
        # onto map 30. If we are not on the home map, come back before doing
        # anything else.
        if not self._ensure_home_map(hwnd):
            return False

        # TELE ONCE. The user requires exactly one teleport to the boss for the
        # whole session. After that the character never leaves the boss tile, so
        # we only fly-teleport on the very first engage. Subsequent cycles keep
        # the character in place and just re-accept / fight / abandon there.
        if not getattr(self, '_tele_once_done', False):
            if not self._at_standoff(hwnd):
                self._go_standoff(hwnd)
            self._tele_once_done = True
            self.log('boss: first teleport done (no further teleports)')

        # tele_npc leaves us airborne; an NPC/monster cannot be clicked in the
        # air ("Không thể nhấn khi đang trên không"). This was the ROOT CAUSE of
        # every past stall: while flying, the chat-name click only walks and the
        # NPC dialog never opens. Land first, always.
        if not self._ensure_grounded(hwnd):
            self.log('danhboss: could not ground, retrying next tick')
            return False

        # Turn-in state: after a win the tracker flips from the red "kill"
        # objective to the gold 'Tìm Học Giả Tà Ma Budle' line. At that stage the
        # boss cannot be fought and Budle's 'Xong' is disabled, so engaging is
        # impossible. Report the fight as "finished" so the run loop advances to
        # boQ1, which abandons the stage; the next danhboss then re-accepts the
        # kill objective and fights again.
        if self._tracker_turn_in(screen):
            self.log('tracker at turn-in stage -> handing off to boQ')
            self._turn_in_seen = getattr(self, '_turn_in_seen', 0) + 1
            return True

        self._engage_boss(hwnd, screen)
        return False

    def _read_xy(self, hwnd):
        """Current map coords via the same pointer chain the tele stack uses."""
        try:
            import tele_npc_fast as tele

            handle = self.h
            owned = False
            if handle is None:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                handle = tele.open_process_rw(pid)
                owned = True
            try:
                pb = tele.resolve_base_pointer(handle, tele.MY_POINTER, "module")
                xa = tele.resolve_target_addr(handle, pb, tele.OFFSET_TOADO_X)
                ya = tele.resolve_target_addr(handle, pb, tele.OFFSET_TOADO_Y)
                return (tele.read_f64(handle, xa) / 10.0,
                        tele.read_f64(handle, ya) / 10.0)
            finally:
                if owned:
                    tele.close_handle(handle)
        except Exception as ex:
            self.log(f'read_xy failed: {ex}')
            return None

    def _at_standoff(self, hwnd):
        p = self._read_xy(hwnd)
        if p is None:
            return False
        dx = p[0] - THAI_CO_STANDOFF[0]
        dy = p[1] - THAI_CO_STANDOFF[1]
        return (dx * dx + dy * dy) ** 0.5 <= 8.0

    def _go_standoff(self, hwnd):
        """Fly-teleport to the NW stand-off tile, then land on it."""
        try:
            import tele_npc_fast as tele

            tele.tele_map_point(hwnd, MAP_THAI_CO, THAI_CO_STANDOFF)
            time.sleep(0.5)
            self.log(f'tele standoff {THAI_CO_STANDOFF}')
        except Exception as ex:
            self.log(f'tele standoff failed: {ex}')

    def _find_chat_boss_name(self, screen):
        """Locate the gold 'Thái Cổ Ma Thần' name in the chat log.

        Verified live on this client — this is the cleanest way to reach the
        boss: clicking that name makes the client navigate the character in a
        straight line to the NPC (no random ground wandering) and either opens
        the "Đối thoại" window (quest not yet accepted) or drops straight into
        the turn-based fight (quest already accepted).

        The chat log is a fixed block in the bottom-left. Measured native: the
        group line '[Nhóm][Windy]:[Thái Cổ Ma Thần]' sits at y≈557 on a
        686-px-tall frame, with the gold NPC name ending the line. Earlier
        versions scanned up to h*0.92 and caught the bottom action bar's gold
        text, walking the character away — so keep the band tight to the log.
        """
        if screen is None:
            return None
        h, w = screen.shape[:2]
        x0, x1 = 8, min(int(w * 0.42), w)
        y0, y1 = int(h * 0.76), min(int(h * 0.85), h)
        if x1 <= x0 or y1 <= y0:
            return None
        roi = screen[y0:y1, x0:x1]
        B = roi[:, :, 0].astype(int)
        G = roi[:, :, 1].astype(int)
        R = roi[:, :, 2].astype(int)
        gold = (R > 185) & (G > 135) & (B < 130) & (R > B + 60)
        if int(gold.sum()) < 20:
            return None
        rows = np.nonzero(gold.sum(axis=1) >= 8)[0]
        if len(rows) == 0:
            return None
        bands = []
        s = rows[0]
        p = rows[0]
        for r in rows[1:]:
            if r - p > 4:
                bands.append((s, p))
                s = r
            p = r
        bands.append((s, p))
        # Bottom-most band is the newest chat line (the NPC name). Take the
        # widest CONTIGUOUS gold run within it — foliage highlights and stray
        # glyphs elsewhere in the band are isolated single columns and must not
        # stretch the span (that previously pushed the click onto the ground).
        best = None
        for (a, b) in bands:
            sub = gold[a:b + 1]
            if int(sub.sum()) < 30:
                continue
            if best is None or (a + b) > best[0]:
                best = ((a + b), a, b, sub)
        if best is None:
            return None
        _, a, b, sub = best
        colsum = sub.sum(axis=0)
        cols = np.nonzero(colsum >= 1)[0]
        if len(cols) == 0:
            return None
        runs = []
        rs = pr = int(cols[0])
        for c in cols[1:]:
            c = int(c)
            if c - pr > 12:
                runs.append((rs, pr))
                rs = c
            pr = c
        runs.append((rs, pr))
        left, right = max(runs, key=lambda t: t[1] - t[0])
        if (right - left) < 60:
            return None
        # The line is '[Nhóm][Windy]:[Thái Cổ Ma Thần]'; the boss name is the
        # right-hand token of the run, so click ~75% across it.
        cx = int(left + (right - left) * 0.75) + x0
        cy = int((a + b) // 2) + y0
        return (cx, cy)

    # Fixed chat-line fallback: the '[Nhóm][Windy]:[Thái Cổ Ma Thần]' line
    # renders at this native point on every frame. A grounded click here opens
    # the NPC dialog even when the gold colour has faded to white (the earlier
    # "chat faded -> can't click" theory was wrong; the real blocker was the
    # character being airborne).
    CHAT_BOSS_FIXED = (144, 558)

    def _open_boss_dialog(self, hwnd, max_wait=6.0):
        """Open the boss NPC dialog by clicking its name in the chat log.

        Verified live: when the character is GROUNDED the chat-name click pops
        the 'Đối thoại' window within ~1 s with almost no movement. While
        airborne the game rejects every NPC click ("Không thể nhấn khi đang
        trên không"), so grounding first is mandatory. The chat line is clicked
        at the detected gold point when available, otherwise the fixed
        CHAT_BOSS_FIXED point (works whether the text is gold or faded).
        NOTE: if the quest is already accepted this same click drops straight
        into the fight instead of opening a dialog — callers must check
        `_in_fight` as well.
        """
        clicks = 0
        t0 = time.time()
        last_click = -10.0
        while time.time() - t0 < max_wait:
            if self._stop.is_set():
                return False
            screen = imgProcess.captureWindow(hwnd)
            if self._in_fight(screen):
                return False
            if self._dialog_open(screen):
                return True
            if clicks < 5 and (time.time() - last_click) >= 1.4:
                pt = self._find_chat_boss_name(screen) or self.CHAT_BOSS_FIXED
                autoUtils.click(hwnd, pt)
                clicks += 1
                last_click = time.time()
                self.log(f'chat boss name clicked {pt}')
            time.sleep(0.3)
        screen = imgProcess.captureWindow(hwnd)
        return self._dialog_open(screen)

    def _wait_fight(self, hwnd, max_wait=15.0):
        """Poll until the in-fight sidebar appears (or timeout)."""
        t0 = time.time()
        while time.time() - t0 < max_wait:
            if self._stop.is_set():
                return False
            if self._in_fight(imgProcess.captureWindow(hwnd)):
                return True
            time.sleep(0.4)
        return self._in_fight(imgProcess.captureWindow(hwnd))

    # 'NPC nhiệm vụ' panel (opened by clicking the quest line in the dialog).
    # Verified live on this client at native scale.
    QUEST_ROW = (272, 336)        # 'Thái Cổ Ma Thần 13-12' line in dialog
    QUEST_NHAN = (268, 422)       # 'Nhận' pill in the quest panel

    def _accept_quest_in_dialog(self, hwnd):
        """Accept the stage from the open dialog: click quest line → 'Nhận'.

        Verified live: the solid 'Nhận' pill in the 'NPC nhiệm vụ' panel is the
        real accept button (native 268,422). The dialog's 'Chiến...' pill does
        NOT accept the stage on its own — it just closes the dialog when no
        stage is held. Once 'Nhận' is pressed the quest objective appears in the
        right-hand tracker (trackerActive -> True).
        """
        autoUtils.click(hwnd, self.QUEST_ROW)
        time.sleep(1.3)
        for pt in (self.QUEST_NHAN, (268, 417), (268, 427),
                   (272, 422), (264, 422), (285, 424)):
            if self._stop.is_set():
                return False
            autoUtils.click(hwnd, pt)
            time.sleep(1.0)
            if self.trackerActive(imgProcess.captureWindow(hwnd)):
                self.log(f'quest accepted via {pt}')
                return True
        self.log('quest accept failed (tracker still empty)')
        return False

    def _engage_boss(self, hwnd, screen=None):
        """Accept the stage (if needed) then start the fight — no teleport.

        Verified live end to end on a grounded character at the boss tile:

          A. Quest not in hand: click the chat name -> 'Đối thoại' dialog ->
             click the quest row -> 'Nhận' -> tracker shows the red kill
             objective (trackerActive True). Then B.
          B. Quest in hand: click the chat name again -> the turn-based fight
             starts within ~2 s with the character staying put.

        The caller guarantees the character is GROUNDED and already at the
        boss; this method never teleports and never moves the character by
        walking — the chat-name click is the only navigation and from the boss
        tile it does not move at all.

        Each loop is bounded so a stuck state can never spin forever.
        """
        # If the N.vụ panel is still open (a failed/half Bỏ leaves it up), it
        # covers the chat log and the boss, so every chat-name click lands on
        # the panel instead of the NPC and "quest accept failed" repeats
        # forever. Clear it before doing anything.
        if self._panel_open(imgProcess.captureWindow(hwnd)):
            self.closeNhiemVu(hwnd)
            if self._panel_open(imgProcess.captureWindow(hwnd)):
                self.log('engage: quest panel would not close')
                return False
        for attempt in range(5):
            if self._stop.is_set():
                return False

            # Already in the fight (the chat click jumped us in).
            if self._in_fight(imgProcess.captureWindow(hwnd)):
                self._mark_fight('chat')
                return True

            screen = imgProcess.captureWindow(hwnd)

            if self.trackerActive(screen):
                # Quest in hand: click chat name -> fight starts in ~2 s.
                pt = self._find_chat_boss_name(screen) or self.CHAT_BOSS_FIXED
                autoUtils.click(hwnd, pt)
                self.log(f'fight attempt {attempt + 1}: chat name {pt}')
                if self._wait_fight(hwnd, 10.0):
                    self._mark_fight('chat')
                    return True
                # Fallback: a dialog may have opened — press 'Chiến đấu'.
                if self._dialog_open(imgProcess.captureWindow(hwnd)):
                    if self._click_chien_dau(hwnd):
                        self._mark_fight('chiendau')
                        return True
                continue

            # No quest yet: open the dialog and accept the stage.
            if self._open_boss_dialog(hwnd):
                if self._accept_quest_in_dialog(hwnd):
                    continue          # loop back; tracker now active -> fight
            if self._in_fight(imgProcess.captureWindow(hwnd)):
                self._mark_fight('chat')
                return True

        self.log('boss engage failed after retries')
        return False

    def _mark_fight(self, how):
        self._fight_t0 = time.time()
        self._auto_clicked_fight = False
        self._fight_entered = True
        self._fight_saw_ui = True
        self.log(f'fight started via {how}')
        return True

    def _dialog_open(self, screen):
        """NPC dialog is up: large teal title/body plate in the upper-left."""
        if screen is None:
            return False
        roi = screen[60:230, 90:740]
        B, G, R = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
        teal = int(((G > 90) & (B > 90) & (R < 95)).sum())
        return teal > 9000
    def _click_chien_dau(self, hwnd):
        """Click the 'Chiến đấu' pill in the open NPC dialog.

        Verified live: the pill is at native (317,163) on this client and the
        dialog always opens in the same place, so a fixed click is reliable.
        Its colour is not stable (warm orange on some frames, teal on others),
        so colour matching is only used to refine the point when it clearly
        finds a filled pill to the right of the NPC portrait. Returns True once
        the fight UI appears (sidebar gone).
        """
        screen = imgProcess.captureWindow(hwnd)
        if screen is None:
            return False
        cands = []
        # Refine with the orange pill, but only to the RIGHT of the portrait
        # (portrait red was previously dragging the centre onto the face).
        y0, y1, x0, x1 = 135, 180, 285, 360
        roi = screen[y0:y1, x0:x1]
        B, G, R = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
        mask = (R > 170) & (G > 90) & (G < 200) & (B < 130) & (R > B + 40)
        ys, xs = np.nonzero(mask)
        if len(xs) > 250:
            cx = (int(xs.min()) + int(xs.max())) // 2 + x0
            cy = (int(ys.min()) + int(ys.max())) // 2 + y0
            if 290 <= cx <= 345 and 150 <= cy <= 175:
                cands.append((cx, cy))
        cands.extend([(317, 163), (317, 158), (317, 168), (313, 163), (321, 163)])

        seen = set()
        for pt in cands:
            if pt in seen:
                continue
            seen.add(pt)
            postinput.click(hwnd, pt)
            # The fight does not appear instantly: with the quest in hand the
            # client first walks/approaches and only then switches to the
            # turn-based screen (measured 1-3 s). With the quest NOT in hand the
            # same click only accepts the stage and closes the dialog. Poll long
            # enough to tell these apart, otherwise we reopen the dialog and
            # cancel a fight that was about to start.
            t0 = time.time()
            closed = False
            while time.time() - t0 < 6.0:
                time.sleep(0.4)
                s2 = imgProcess.captureWindow(hwnd)
                if self._in_fight(s2):
                    self.log(f'chien dau clicked {pt}')
                    return True
                if not self._dialog_open(s2):
                    closed = True
            if closed:
                self.log(f'chien dau {pt}: dialog closed (accepted?)')
                return False
            # Dialog still open -> the point missed the pill; try the next.
        self.log('chien dau button not found')
        return False

    def _ensure_grounded(self, hwnd, reads: int = 6):
        """Land before clicking the boss.

        tele_npc leaves the character AIRBORNE (it flies to reach the tile and
        never lands). Clicking an NPC/monster while flying does nothing — the
        game silently ignores it ("không thể nhấn khi đang trên không"), which
        was the whole reason danhboss could never start a fight. Press F /
        tap the 'Xuống' pill until the fly widget shows 'Bay' only.
        """
        try:
            import tele_npc_fast as tele
        except Exception as ex:
            self.log(f'ground check import failed: {ex}')
            return True
        unknown = 0
        for _ in range(reads):
            if self._stop.is_set():
                return False
            p_bay, p_xuong = tele._fly_ui_points(hwnd)
            if p_bay != (0, 0) and p_xuong == (0, 0):
                return True                      # grounded
            if p_xuong != (0, 0):
                self.log('airborne -> landing')
                autoUtils.click(hwnd, (int(p_xuong[0]), int(p_xuong[1])))
                time.sleep(0.4)
                continue
            unknown += 1
            time.sleep(0.35)
            if unknown >= 2:
                self.pressF(hwnd)
                time.sleep(0.5)
        p_bay, p_xuong = tele._fly_ui_points(hwnd)
        grounded = p_bay != (0, 0) and p_xuong == (0, 0)
        if not grounded:
            self.log(f'could not confirm grounding (bay={p_bay} xuong={p_xuong})')
        return grounded

    def pressF(self, hwnd):
        try:
            import postinput
            postinput.press(hwnd, "F")
        except Exception as ex:
            self.log(f'press F failed: {ex}')

    def _ensure_home_map(self, hwnd):
        """Return to Thánh Ước Địa (map 20) when a stray click walked us off it."""
        try:
            import tele_npc_fast as tele

            handle = self.h
            owned = False
            if handle is None:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                handle = tele.open_process_rw(pid)
                owned = True
        except Exception as ex:
            self.log(f'map guard handle failed: {ex}')
            return True
        try:
            try:
                mid = tele.read_map_id(handle)
            except Exception as ex:
                self.log(f'map guard read failed: {ex}')
                return True
            if mid == THAI_CO_HOME_MAP_ID:
                return True
            self.log(f'off home map (map_id={mid}), returning to {MAP_THAI_CO}')
            # On death-respawn maps (38, 9) the Bay toggle is unresponsive, so
            # fly-teleport (tele_npc) can never confirm flight and spins forever.
            # The world map still opens and a calibrated click lands us on the
            # home map, so use that path first.
            try:
                clicks = tele.load_map_clicks()
                target = clicks.get(tele._norm(MAP_THAI_CO))
                recovered = False
                if target is not None and tele.open_world_map(hwnd):
                    tele.ensure_worldmap_page(hwnd, handle, target[2])
                    tele.pm_click(hwnd, (target[0], target[1]))
                    time.sleep(2.4)
                    try:
                        mid2 = tele.read_map_id(handle)
                    except Exception:
                        mid2 = -1
                    if mid2 == THAI_CO_HOME_MAP_ID:
                        self.log('map guard: world-map click recovered to home')
                        recovered = True
                if not recovered:
                    tele.tele_npc(hwnd, NPC_THAI_CO, map_name=MAP_THAI_CO)
                    time.sleep(0.6)
            except Exception as ex:
                self.log(f'map guard tele failed: {ex}')
            return False
        finally:
            if owned:
                try:
                    tele.close_handle(handle)
                except Exception:
                    pass

    def _click_boss_held(self, hwnd, pt):
        """Click the boss sprite while sticky-holding the stand-off tile.

        Measured live: the clickable stand-off is the NPC tile itself, and a
        plain click there resolves as a ground walk. The teleport stack lands
        correctly because it keeps writing dest XY through the click; do the
        same here and verify the character did not move.
        """
        bx, by = int(pt[0]), int(pt[1])
        tele = None
        handle = self.h
        hold_owned = False
        xa = ya = None
        try:
            import tele_npc_fast as tele

            if handle is None:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                handle = tele.open_process_rw(pid)
                hold_owned = True
            else:
                hold_owned = False
            pb = tele.resolve_base_pointer(handle, tele.MY_POINTER, "module")
            xa = tele.resolve_target_addr(handle, pb, tele.OFFSET_TOADO_X)
            ya = tele.resolve_target_addr(handle, pb, tele.OFFSET_TOADO_Y)
            before = (tele.read_f64(handle, xa) / 10.0, tele.read_f64(handle, ya) / 10.0)
        except Exception as ex:
            self.log(f'boss click hold setup failed: {ex}')
            before = None
            hold_owned = False

        try:
            autoUtils.click(hwnd, (bx, by))
            time.sleep(0.35)
            if before is not None:
                for _ in range(24):
                    tele._write_xy(handle, xa, ya, before[0], before[1])
                    time.sleep(0.02)
                time.sleep(0.2)
                after = (tele.read_f64(handle, xa) / 10.0, tele.read_f64(handle, ya) / 10.0)
                dx = after[0] - before[0]
                dy = after[1] - before[1]
                dist = (dx * dx + dy * dy) ** 0.5
                if dist > 3.0:
                    self.log(f'boss click walked {dist:.1f}u {before}->{after}, restoring')
                    for _ in range(16):
                        tele._write_xy(handle, xa, ya, before[0], before[1])
                        time.sleep(0.02)
                else:
                    self.log(f'boss click held at {after}')
        finally:
            if hold_owned and handle is not None:
                try:
                    tele.close_handle(handle)
                except Exception:
                    pass

    def _engage_combat_auto(self, hwnd):
        """Press the battle-menu Auto once per fight.

        The world Auto button does nothing in a turn-based battle; the battle
        command panel has its own Auto at a fixed spot. Without this the bot
        would stand in the fight forever waiting for a human to click it.
        """
        if self._auto_clicked_fight:
            return
        self._auto_clicked_fight = True
        pt = self.combat_auto_point or (959, 357)
        autoUtils.click(hwnd, pt)
        time.sleep(0.35)
        self.log(f'combat auto clicked {pt}')

    def clickHinhNhiemVu(self, hwnd):
        # Quest reward icon after kill — keep light multi-scale status grab.
        hinh_can_thu = []
        if self.hinh_nhiemvu is not None:
            hinh_can_thu.append(self.hinh_nhiemvu)
        hinh_can_thu.extend(self.hinh_nhiemvu_backup)
        if not hinh_can_thu:
            return False

        scales = [0.88, 0.94, 1.0, 1.06, 1.12]
        for _ in range(4):
            screen = imgProcess.captureWindow(hwnd)
            if screen is None:
                time.sleep(0.08)
                continue
            for hinh in hinh_can_thu:
                p_nhiemvu = imgProcess.findImgPointMultiScale(
                    hinh, screen, scales=scales, tolerance=0.76
                )
                if p_nhiemvu != (0, 0):
                    autoUtils.click(hwnd, p_nhiemvu)
                    time.sleep(0.3)
                    return True
            time.sleep(0.08)
        return False

    def clickThaiCo(self, hwnd):
        autoUtils.click(hwnd, self.pt("thai_co_skill") or (161, 605))

    def clickThaiCoMaThanDialog(self, hwnd, screen=None):
        """Pick Thái Cổ Ma Thần line in skill dialog via fixed offset from 'rời khỏi' chrome."""
        if screen is None:
            screen = imgProcess.captureWindow(hwnd)
        if screen is None:
            return False

        p_roikhoi = imgProcess.findImgPoint(self.roikhoi, screen)
        if p_roikhoi == (0, 0):
            return False

        off = self.clicks.get("dialog_mathan_offset_from_roikhoi") or [-68, -124]
        try:
            dx, dy = int(off[0]), int(off[1])
        except Exception:
            dx, dy = -68, -124
        p_quest = imgProcess.OffsetPoint(p_roikhoi, dx, dy)
        autoUtils.click(hwnd, p_quest)
        time.sleep(0.1)
        return True

    def _validNhanPoint(self, p):
        # Dialog Nhận only — reject sidebar / skillbar false-positives.
        return p != (0, 0) and 150 < int(p[0]) < 700 and 250 < int(p[1]) < 520

    def clickNhanIfReady(self, hwnd, screen=None):
        """Status: nhận button visible → quest offer ready."""
        if screen is None:
            screen = imgProcess.captureWindow(hwnd)
        if screen is None:
            return False

        p = imgProcess.findImgPoint(self.nhanQ2, screen)
        if self._validNhanPoint(p):
            autoUtils.click(hwnd, p)
            time.sleep(0.08)
            screen = imgProcess.captureWindow(hwnd)

        if screen is None:
            return False
        p = imgProcess.findImgPoint(self.nhanQ, screen)
        if self._validNhanPoint(p):
            autoUtils.click(hwnd, p)
            time.sleep(0.08)
            return True
        return False

    def clickNpcForNhan(self, hwnd):
        """Open the Thái Cổ Ma Thần dialog the way the Tele tab does.

        Clicking the boss sprite while the character is standing *on* it is a
        ground click: measured live, one such click walked the character 111
        map units and, once, walked it through the map gate onto map 30. The
        teleport stack already solves this — `tele_npc_and_click` keeps
        writing the destination XY (sticky hold) while it lands and clicks, so
        the sprite click registers instead of turning into a walk.

        Returns True when the "Rời khỏi" dialog chrome is on screen.
        """
        try:
            import tele_npc_fast as tele

            info = tele.tele_npc_and_click(
                hwnd,
                NPC_THAI_CO,
                map_name=MAP_THAI_CO,
                template_path=_A('./img/thai_co/npc_nhanq.png'),
                click_npc=True,
            )
        except Exception as ex:
            self.log(f'npc dialog: tele_npc_and_click failed: {ex}')
            return False
        time.sleep(0.35)
        screen = imgProcess.captureWindow(hwnd)
        ok = screen is not None and \
            imgProcess.findImgPoint(self.roikhoi, screen, 0.6) != (0, 0)
        self.log(f'npc dialog open={ok} sprite={info.get("before_click") or info.get("clicked")}')
        return ok

    # Quest tracker (right side, under 'Nhiệm vụ'). The tracker is drawn over
    # live terrain, so the box must be wide enough to capture the full text
    # (red kill-line glyphs measured x821-910) yet must not read the gold
    # button column. Text is separated from terrain by its black outline:
    # empty terrain over the box reads dark≈980, real text reads dark≥2000, so
    # dark-pixel count is the reliable discriminator (see _tracker_turn_in).
    TRACKER_BOX = (800, 175, 915, 235)

    def trackerActive(self, screen=None):
        """Quest tracker shows the Thái Cổ Ma Thần KILL objective in bright red.

        Measured on live frames over TRACKER_BOX: with the kill objective up
        there are ≈220 near-pure-red glyph pixels, with no quest 0. The old
        x1=895 right edge truncated the red text (x821-910) down to ~82 and made
        this read False while the quest was actually active; x1=915 fixes that.
        """
        screen = screen if screen is not None else imgProcess.captureWindow(self.hwnd)
        if screen is None:
            return False
        x0, y0, x1, y1 = self.TRACKER_BOX
        roi = screen[y0:y1, x0:x1]
        b = roi[..., 0].astype(np.int16)
        g = roi[..., 1].astype(np.int16)
        r = roi[..., 2].astype(np.int16)
        pure_red = int(((r > 150) & (g < 80) & (b < 80)).sum())
        return pure_red >= 100

    def _tracker_turn_in(self, screen=None):
        """Quest is accepted but at the TURN-IN stage ('Tìm Học Giả Tà Ma Budle').

        Verified live: after a win the tracker objective flips from the red
        kill line to a gold 'Tìm Học Giả Tà Ma Budle' line (0 red, gold text
        with a black outline). The tracker is transparent over terrain, so the
        gold mask alone was false-positive on sandy/sunlit ground (an empty
        tracker read gold≈150-223). The text's black outline is the reliable
        separator: empty terrain reads dark≈980, real text reads dark≥2000. So a
        turn-in frame needs gold text AND a high dark-outline count AND no red.
        """
        screen = screen if screen is not None else imgProcess.captureWindow(self.hwnd)
        if screen is None:
            return False
        x0, y0, x1, y1 = self.TRACKER_BOX
        roi = screen[y0:y1, x0:x1]
        b = roi[..., 0].astype(np.int16)
        g = roi[..., 1].astype(np.int16)
        r = roi[..., 2].astype(np.int16)
        red = int(((r > 150) & (g < 80) & (b < 80)).sum())
        gold = int(((r > 190) & (g > 140) & (b < 120) & (r > b + 70)).sum())
        dark = int(((r < 70) & (g < 70) & (b < 70)).sum())
        return red < 40 and gold >= 150 and dark >= 1500

    def questAlreadyAccepted(self, hwnd) -> bool:
        """True if the tracker already shows the Thái Cổ Ma Thần objective."""
        return self.trackerActive(imgProcess.captureWindow(hwnd))

    def doNhanQ(self, hwnd):
        """Prepare to accept the stage; the accept itself happens in danhboss.

        Verified live: the stage is taken by opening the boss dialog (chat-name
        click) → clicking the quest row → 'Nhận'. That is exactly what
        `_engage_boss` does on the next state, so there is nothing to click
        here. This state only guarantees the character is GROUNDED — while
        airborne the game rejects every NPC click with "Không thể nhấn khi đang
        trên không", which was the real reason accept/fight never worked.
        """
        if self._in_fight(imgProcess.captureWindow(hwnd)):
            return True
        self._ensure_grounded(hwnd)
        self.log('nhanQ: grounded, danhboss will open dialog + accept + fight')
        return True

    def selectQuestRowInDialog(self, hwnd, screen=None):
        """Pick the Thái Cổ Ma Thần line inside the open NPC dialog.

        The dialog's quest list sits a fixed offset above the "Rời khỏi"
        button; measured live: Rời khỏi at (339,460) -> quest row (271,336),
        and that row then exposes "Nhận" at (283,424).
        """
        screen = screen if screen is not None else imgProcess.captureWindow(hwnd)
        if screen is None:
            return False
        p_roikhoi = imgProcess.findImgPoint(self.roikhoi, screen, 0.6)
        if p_roikhoi == (0, 0):
            return False
        off = self.clicks.get("dialog_mathan_offset_from_roikhoi") or [-68, -124]
        try:
            dx, dy = int(off[0]), int(off[1])
        except Exception:
            dx, dy = -68, -124
        pt = (int(p_roikhoi[0]) + dx, int(p_roikhoi[1]) + dy)
        autoUtils.click(hwnd, pt)
        self.log(f'quest row clicked {pt}')
        time.sleep(0.5)
        return True

    def selectThaiCoMaThan(self, hwnd):
        """Direct click Thái Cổ Ma Thần in quest list (fixed coords after first seed)."""
        mathan = self.pt("thaicomathan")
        if mathan == (0, 0):
            screen = imgProcess.captureWindow(hwnd)
            mathan = self.seedClickFromScreen(
                "thaicomathan",
                screen,
                [self._tpl_thaicomathan, self._tpl_thaicoselected],
            )
            if mathan == (0, 0):
                return False

        autoUtils.click(hwnd, mathan)
        time.sleep(0.1)
        return True

    def findThaiCoMaThanOnScreen(self, screen):
        """Locate Thái Cổ Ma Thần row in open N.vụ list (scan, not blind fixed click)."""
        if screen is None:
            return (0, 0)
        for tpl in (self._tpl_thaicomathan, self._tpl_thaicoselected):
            if tpl is None:
                continue
            p = imgProcess.findImgPoint(tpl, screen, 0.7)
            if p != (0, 0):
                return p
            p = imgProcess.findImgPointMultiScale(
                tpl, screen, scales=[0.85, 0.92, 1.0, 1.08, 1.15], tolerance=0.6
            )
            if p != (0, 0):
                return p
        return (0, 0)

    # --- Verified live UI coordinates (1050x686 client) ------------------
    NV_BTN = (962, 646)          # bottom bar 'N.vụ'
    NV_TAB_DANHAN = (240, 137)   # 'Đã nhận' tab
    NV_TAB_CONHAN = (330, 137)   # 'Có thể nhận' tab
    NV_TREE_PHU = (291, 220)     # 'Nhiệm vụ phụ' node
    # 'Thái Cổ Ma Thần 13-...' row in 'Đã nhận' — the gold-highlighted band.
    # Verified live: it is the first child row under 'Nhiệm vụ phụ' at a
    # fixed position, NOT marked with a red arrow (the old red-arrow detector
    # never found it, so the quest was never actually abandoned).
    QUEST_DANHAN_ROW = (280, 197)
    DIALOG_BO = (303, 448)       # 'Bỏ' button in quest detail panel (verified)
    CONFIRM_CO = (488, 378)      # 'Có' in the abandon-confirm dialog (verified)

    def _panel_open(self, screen):
        if screen is None:
            return False
        roi = screen[60:200, 100:700]
        B, G, R = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
        return int(((G > 90) & (B > 90) & (R < 95)).sum()) > 9000

    def _confirm_prompt(self, screen):
        """The abandon-confirmation is a bright white caption over the panel."""
        if screen is None:
            return False
        roi = screen[300:480, 300:800]
        return int((roi.min(axis=2) > 200).sum()) > 1200

    def _tracker_has_thai_co(self, screen=None):
        return self.trackerActive(screen)

    def boQ1(self, hwnd):
        """Abandon the Thái Cổ Ma Thần quest via N.vụ → Đã nhận → Bỏ → Có.

        Verified live end to end on this client (both the kill stage and the
        turn-in stage): the quest row in the 'Đã nhận' tab is the gold-
        highlighted band at a fixed position (QUEST_DANHAN_ROW), not a
        red-arrowed row, so a fixed click is used. Steps:
          N.vụ (962,646) → 'Đã nhận' tab → quest row (280,197) →
          Bỏ (303,448) → confirm 'Có' (488,378).
        """
        if self._stop.is_set():
            return False
        if self._in_fight(imgProcess.captureWindow(hwnd)):
            return False

        postinput.press(hwnd, "ESC")
        time.sleep(0.3)
        screen = None
        for attempt in range(3):
            autoUtils.click(hwnd, self.NV_BTN)
            time.sleep(0.9)
            screen = imgProcess.captureWindow(hwnd)
            if self._panel_open(screen):
                break
            self.log(f'boQ: panel not open (attempt {attempt + 1})')
            postinput.press(hwnd, "ESC")
            time.sleep(0.4)
        if not self._panel_open(screen):
            self.log('boQ: N.vụ panel did not open')
            return False

        # 'Đã nhận' tab, then the fixed gold-highlighted quest row.
        autoUtils.click(hwnd, self.NV_TAB_DANHAN)
        time.sleep(0.8)
        autoUtils.click(hwnd, self.QUEST_DANHAN_ROW)
        time.sleep(0.8)

        # 'Bỏ'
        autoUtils.click(hwnd, self.DIALOG_BO)
        time.sleep(0.9)
        screen = imgProcess.captureWindow(hwnd)
        if self._confirm_prompt(screen):
            autoUtils.click(hwnd, self.CONFIRM_CO)
            time.sleep(1.2)
        self.closeNhiemVu(hwnd)
        screen = imgProcess.captureWindow(hwnd)
        # Abandonment succeeded if the quest panel is closed AND the tracker no
        # longer shows the kill objective. Checking only the (transient) confirm
        # prompt read the pre-close frame and mis-reported abandoned=False even
        # when the quest had actually been dropped.
        ok = (not self._panel_open(screen)) and (not self.trackerActive(screen))
        self.log(f'boQ: abandoned={ok}')
        return True

    def _find_quest_row(self, screen):
        """Return the click point of the red-arrowed quest row in the list."""
        if screen is None:
            return None
        # left tree area of the quest panel
        y0, y1, x0, x1 = 150, 420, 185, 400
        roi = screen[y0:y1, x0:x1]
        B, G, R = roi[:, :, 0].astype(int), roi[:, :, 1].astype(int), roi[:, :, 2].astype(int)
        red = (R > 150) & (G < 80) & (B < 80)
        ys, xs = np.nonzero(red)
        if len(xs) < 8:
            return None
        # cluster rows by y, take topmost cluster (the active quest)
        order = np.argsort(ys)
        y_first = int(ys[order[0]])
        sel = np.abs(ys - y_first) < 14
        cx = int(xs[sel].mean()) + x0 + 90   # click to the right of the arrow
        cy = int(ys[sel].mean()) + y0
        return (cx, cy)

    def boQ(self, hwnd):
        screen = imgProcess.captureWindow(hwnd)
        bo = self.pt("bo_btn")
        if bo == (0, 0):
            bo = self.seedClickFromScreen("bo_btn", screen, [self.bo])
        if bo != (0, 0):
            autoUtils.click(hwnd, bo)
            time.sleep(0.12)

        screen = imgProcess.captureWindow(hwnd)
        co = self.pt("co_btn")
        if co == (0, 0):
            co = self.seedClickFromScreen("co_btn", screen, [self.co])
        if co != (0, 0):
            autoUtils.click(hwnd, co)
            time.sleep(0.12)

        self.closeNhiemVu(hwnd)

    def closeNhiemVu(self, hwnd):
        screen = imgProcess.captureWindow(hwnd)
        if screen is None:
            return
        if not self._panel_open(screen):
            return
        if self.nhiemvuclose is not None:
            p_close = imgProcess.findImgPoint(self.nhiemvuclose, screen, 0.85)
            if p_close != (0, 0):
                autoUtils.click(hwnd, p_close)
                time.sleep(0.3)
                if not self._panel_open(imgProcess.captureWindow(hwnd)):
                    return
        if imgProcess.findImgPoint(self.nhiemvuopen, screen) != (0, 0):
            autoUtils.click(hwnd, self.NV_BTN)
            time.sleep(0.3)
            if not self._panel_open(imgProcess.captureWindow(hwnd)):
                return
        # Panel still open — ESC clears it without moving the mouse. Verify
        # after each press; a single ESC sometimes only closes a sub-dialog
        # (the Bỏ/Có prompt) and leaves the main quest panel up, which then
        # swallows every later chat-name click and strands the bot.
        try:
            from tele_vpt import _press

            for _ in range(4):
                _press(hwnd, "ESC")
                time.sleep(0.35)
                if not self._panel_open(imgProcess.captureWindow(hwnd)):
                    return
        except Exception:
            pass

    def checkFight(self, hwnd, screen=None):
        # Fight UI = Thông tin on right. Bay visible ⇒ usually outside fight,
        # but Bay template can false-match mid-fight — trust Thông tin X band.
        screen = screen if screen is not None else imgProcess.captureWindow(hwnd)
        if screen is None:
            return True
        p_tt = imgProcess.findImgPoint(self.thongtin, screen, 0.7)
        thongtin_up = p_tt != (0, 0) and int(p_tt[0]) >= 880
        bay_up = imgProcess.findImgPoint(self.sanxuat, screen, 0.7) != (0, 0)
        if thongtin_up and (not bay_up or int(p_tt[1]) > 300):
            if not self._fight_saw_ui:
                self._fight_t0 = time.time()
                self._auto_clicked_fight = False
            self._fight_entered = True
            self._fight_saw_ui = True
            return True
        return False

    def checkFightDone(self, hwnd, screen=None):
        """True when Thông tin gone + Bay back, after really being in fight ≥8s."""
        if not getattr(self, "_fight_saw_ui", False):
            return False
        t0 = getattr(self, "_fight_t0", 0) or 0
        if t0 and (time.time() - t0) < 8.0:
            return False
        screen = screen if screen is not None else imgProcess.captureWindow(hwnd)
        if screen is None:
            return False
        thongtin_up = imgProcess.findImgPoint(self.thongtin, screen, 0.7) != (0, 0)
        bay_up = imgProcess.findImgPoint(self.sanxuat, screen, 0.7) != (0, 0)
        if (not thongtin_up) and bay_up:
            self._fight_entered = False
            self._fight_saw_ui = False
            self._fight_t0 = 0
            self._auto_clicked_fight = False
            return True
        return False

    def checkFight2(self, hwnd):
        # Legacy: thongtin visible (often true entire instance — prefer checkFightDone).
        screen = imgProcess.captureWindow(hwnd)
        if screen is None:
            return False
        return imgProcess.findImgPoint(self.thongtin, screen) != (0, 0)


if __name__ == '__main__':
    app = QApplication(sys.argv)
    q = menu_thai_co()
    q.show()
    sys.exit(app.exec_())
