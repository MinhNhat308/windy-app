from gui import autoTemplate
import imgProcess
import sys
import os

import time
import traceback
from PyQt5 import QtCore
from PyQt5.QtWidgets import QMainWindow, QLabel, QLineEdit, QPushButton, QApplication, QMessageBox
from autoUtils import thread_with_trace
import win32gui
import autoUtils
import enum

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
            self.auto.start()

        else:
            self.started = False
            self.startBtn.setText('start')
            self.auto.stop()



class state(enum.Enum):
    nhanQ1 = 1
    danhBoss1 = 2
    boQ1 = 3
    doiKeysangacc2 = 7
    nhanQ2 =4
    danhBoss2 = 5
    boQ2 = 6
    doiKeysangacc1 = 8


class autoThaiCo:
    def __init__(self):
        self.thaico = imgProcess.getImg('./img/thai_co/thai_co.png')
        self.thaico2 = imgProcess.getImg('./img/thai_co/thai_co2.png')
        self.thaicomathan = imgProcess.getImg('./img/thai_co/thaicomathan.png')
        self.thaicoselected = imgProcess.getImg('./img/thai_co/thaicomathanselected.png')
        self.qphuselected = imgProcess.getImg('./img/thai_co/qphuselected.png')
        self.sanxuat = imgProcess.getImg('./img/thai_co/bay.png')
        self.nhiemvu = imgProcess.getImg('./img/nhantraQ/nhiemvu.png')
        self.co = imgProcess.getImg('./img/nhantraQ/co.png')
        self.nhanQ = imgProcess.getImg('./img/nhantraQ/nhan.png')
        self.nhanQ2 = imgProcess.getImg('./img/nhantraQ/nhan2.png')
        self.traQ = imgProcess.getImg('./img/nhantraQ/xong.png')
        self.npc = imgProcess.getImg('./img/nhantraQ/npc nhiem vu.PNG')
        npc_custom_path = './img/thai_co/npc_nhanq.png'
        self.npc_custom = imgProcess.getImg(npc_custom_path) if os.path.exists(npc_custom_path) else None
        npc_danh_path = './img/thai_co/npc_danh.png'
        self.npc_danh = imgProcess.getImg(npc_danh_path) if os.path.exists(npc_danh_path) else None
        self.roikhoi = imgProcess.getImg('./img/nhantraQ/roikhoi.png')
        self.qphu = imgProcess.getImg('./img/thai_co/qphu.png')
        self.bo = imgProcess.getImg('./img/thai_co/bo.png')
        self.thaicoQ = imgProcess.getImg('./img/thai_co/thaicoQ.png')
        self.thongtin = imgProcess.getImg('./img/thai_co/thongtin.png')
        self.thangnhomtruong = imgProcess.getImg('./img/thai_co/thangnhomtruong.png')
        self.nhiemvuopen = imgProcess.getImg('./img/thai_co/nhiemvuopen.png')
        hinh_nhiemvu_path = './img/thai_co/hinh_nhiemvu.png'
        self.hinh_nhiemvu = imgProcess.getImg(hinh_nhiemvu_path) if os.path.exists(hinh_nhiemvu_path) else None
        self.hinh_nhiemvu_backup = []
        for i in range(1, 5):
            hinh_backup_path = f'./img/thai_co/hinh_nhiemvu{i}.png'
            if os.path.exists(hinh_backup_path):
                self.hinh_nhiemvu_backup.append(imgProcess.getImg(hinh_backup_path))
        close_btn_path = './img/thai_co/dongnhiemvu.png'
        if not os.path.exists(close_btn_path):
            close_btn_path = './img/thai_co/nhiemvu_close.png'
        self.nhiemvuclose = imgProcess.getImg(close_btn_path) if os.path.exists(close_btn_path) else None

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
        self.runtime_log_path = './backup/auto_thai_co_runtime.log'
        self.loop_stats_path = './backup/auto_thai_co_loop_stats.txt'
        self.heartbeat_interval = 300
        self.last_heartbeat = 0
        self.loop_error_count = 0
        self.loop_count = 0
        self.loop_stat_interval = 30
        self.last_loop_stat_write = 0
        self.run_started_at = 0
        # Config EXP estimate: set this to your average EXP for 1 boss kill.
        self.exp_per_loop_estimate = 0

        self.titleList = []
        self.handleList = []
        self.auto_thread = None
        self.delay = 0
        self.state = state.nhanQ1
        self.init = True
        self.clickTC = True

        self.p_bo = ()
        self.p_qphu = ()
        self.p_qphuselected = ()
        self.p_nhiemvu = ()
        self.p_co = ()
        self.p_nhanQ = ()
        self.p_nhanQ2 = ()
        self.p_traQ = ()
        self.p_npc = ()
        self.p_roikhoi = ()
        self.p_quest = ()
        self.p_thaicomathan = ()

    def loadFirstExistingImage(self, paths):
        for path in paths:
            if os.path.exists(path):
                return imgProcess.getImg(path)
        return None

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

    def start(self):
        self.getHandle()
        if len(self.handleList) < 2 or self.handleList[0] == 0 or self.handleList[1] == 0:
            print('Khong tim thay du 2 cua so game. Kiem tra title acc roi start lai.')
            return
        self.loop_error_count = 0
        self.loop_count = 0
        self.last_heartbeat = 0
        self.last_loop_stat_write = 0
        self.run_started_at = time.time()
        self.writeRuntimeLog('Auto Thai Co started')
        self.writeLoopStats()
        th = thread_with_trace(target=self.doAuto, args=(self.handleList[0],self.handleList[1], self.delay))
        self.auto_thread = th
        self.auto_thread.start()


    def stop(self):
        if self.auto_thread is not None:
            self.auto_thread.kill()
            self.writeLoopStats()
            self.writeRuntimeLog('Auto Thai Co stopped')

    def getHandle(self):
        self.handleList.clear()
        for item in self.titleList:
            hwnd = autoUtils.getHandle(item)
            self.handleList.append(hwnd)

    def doAuto(self, hwnd1, hwnd2, delay):
        while True:
            try:
                # Window can be closed/recreated while thread is running.
                # Re-acquire handles instead of crashing on invalid hwnd.
                if not win32gui.IsWindow(hwnd1) or not win32gui.IsWindow(hwnd2):
                    self.getHandle()
                    if len(self.handleList) >= 2 and win32gui.IsWindow(self.handleList[0]) and win32gui.IsWindow(self.handleList[1]):
                        hwnd1 = self.handleList[0]
                        hwnd2 = self.handleList[1]
                    else:
                        time.sleep(1)
                        continue

                try:
                    (x, y, x1, y1) = win32gui.GetWindowRect(hwnd1)
                    (a,b,a1,b1) = win32gui.GetWindowRect(hwnd2)
                except Exception:
                    time.sleep(0.5)
                    continue

                w = x1 - x
                h = y1 - y

                if w != 1066 or h != 724:
                    autoUtils.ResizeWindow(hwnd1)
                w1 = a1 - a
                h1 = b1 - b
                if w1 != 1066 or h1 != 724:
                    autoUtils.ResizeWindow(hwnd2)

                self.refreshAutoIfNeeded(hwnd1)
                self.refreshAutoIfNeeded(hwnd2)

                now = time.time()
                if now - self.last_heartbeat >= self.heartbeat_interval:
                    self.writeRuntimeLog(f'heartbeat state={self.state.name} hwnd1={hwnd1} hwnd2={hwnd2}')
                    self.last_heartbeat = now

                if self.state == state.boQ1:
                    self.fixThienSu(hwnd1)
                    self.fixGiaiTru(hwnd1)
                    check = self.boQ1(hwnd1)
                    if check is True:
                        self.state = state.nhanQ1

                elif self.state == state.nhanQ1:
                    self.fixThienSu(hwnd1)
                    self.fixGiaiTru(hwnd1)
                    check = self.doNhanQ(hwnd1)
                    if check is True:
                        self.state = state.danhBoss1

                elif self.state == state.danhBoss1:
                    self.fixThienSu(hwnd1)
                    self.fixGiaiTru(hwnd1)
                    check = self.danhboss(hwnd1)
                    if check is True:
                        self.loop_count += 1
                        self.clickHinhNhiemVu(hwnd1)
                        self.state = state.boQ1

                elif self.state == state.doiKeysangacc2:
                    self.fixThienSu(hwnd1)
                    self.fixGiaiTru(hwnd1)
                    check = self.doiKey(hwnd1)
                    if check is True:
                        self.state = state.boQ2

                elif self.state == state.boQ2:
                    self.fixThienSu(hwnd2)
                    self.fixGiaiTru(hwnd2)
                    check = self.boQ1(hwnd2)
                    if check is True:
                        self.state = state.nhanQ2

                elif self.state == state.nhanQ2:
                    self.fixThienSu(hwnd2)
                    self.fixGiaiTru(hwnd2)
                    check = self.doNhanQ(hwnd2)
                    if check is True:
                        self.state = state.danhBoss2

                elif self.state == state.danhBoss2:
                    self.fixThienSu(hwnd2)
                    self.fixGiaiTru(hwnd2)
                    check = self.danhboss(hwnd2)
                    if check is True:
                        self.loop_count += 1
                        self.clickHinhNhiemVu(hwnd2)
                        self.state = state.boQ2

                elif self.state == state.doiKeysangacc1:
                    self.fixThienSu(hwnd2)
                    self.fixGiaiTru(hwnd2)
                    check = self.doiKey(hwnd2)
                    if check is True:
                        self.state = state.boQ1

                now = time.time()
                if now - self.last_loop_stat_write >= self.loop_stat_interval:
                    self.writeLoopStats()
                    self.last_loop_stat_write = now

                time.sleep(delay)
            except Exception as ex:
                self.loop_error_count += 1
                self.writeRuntimeLog(f'loop_error#{self.loop_error_count}: {ex}')
                self.writeRuntimeLog(traceback.format_exc().strip())
                now = time.time()
                if now - self.last_loop_stat_write >= self.loop_stat_interval:
                    self.writeLoopStats()
                    self.last_loop_stat_write = now
                time.sleep(max(0.5, delay))

    def refreshAutoIfNeeded(self, hwnd, force=False):
        now = time.time()
        if force:
            last = self.auto_last_quick_refresh.get(hwnd, 0)
            if now - last < self.auto_quick_refresh_interval:
                return
            self.auto_last_quick_refresh[hwnd] = now
        else:
            last = self.auto_last_refresh.get(hwnd, 0)
            if now - last < self.auto_refresh_interval:
                return
            self.auto_last_refresh[hwnd] = now

        try:
            screen = imgProcess.captureWindow(hwnd)
        except Exception:
            return

        p_on = (0, 0)
        if self.auto_btn_on is not None:
            p_on = imgProcess.findImgPoint(self.auto_btn_on, screen, 0.75)

        p_off = (0, 0)
        if self.auto_btn_off is not None:
            p_off = imgProcess.findImgPoint(self.auto_btn_off, screen, 0.75)

        # If button is already ON, do nothing to avoid toggling it OFF by mistake.
        if p_on != (0, 0):
            return

        if p_off == (0, 0):
            if not force:
                self.writeRuntimeLog(f'auto_refresh_skip hwnd={hwnd} reason=no_button_detected')
            return

        autoUtils.click(hwnd, p_off)
        time.sleep(0.08)

        if self.auto_btn_off is None:
            return

        screen = imgProcess.captureWindow(hwnd)
        p_off_after = imgProcess.findImgPoint(self.auto_btn_off, screen, 0.75)
        if p_off_after != (0, 0):
            autoUtils.click(hwnd, p_off_after)
            time.sleep(0.08)


    def fixThienSu(self,hwnd):
        random = (986,46)
        thiensu = imgProcess.getImg('./img/ok.png')
        autoUtils.click(hwnd,random)
        time.sleep(0.25)
        screen = imgProcess.captureWindow(hwnd)
        checkThiensu = imgProcess.findImgPoint(thiensu,screen)
        if checkThiensu != (0,0):
            autoUtils.click(hwnd,checkThiensu)
            time.sleep(0.5)



    def fixGiaiTru(self,hwnd):
        random = (986,46)
        giaitru = imgProcess.getImg('./img/nhantraQ/co.png')
        autoUtils.click(hwnd, random)
        time.sleep(0.25)
        screen = imgProcess.captureWindow(hwnd)
        checkGiaitru = imgProcess.findImgPoint(giaitru,screen)
        if checkGiaitru != (0,0):
            autoUtils.click(hwnd,checkGiaitru)
            time.sleep(0.5)

    def doiKey(self,hwndkey):
        res = False
        nhom = (850, 649)
        autoUtils.click(hwndkey, nhom)
        time.sleep(0.5)
        screen = imgProcess.captureWindow(hwndkey)
        thangnhom= imgProcess.findImgPoint(self.thangnhomtruong,screen)
        if thangnhom!=(0, 0):
            secondKey = (thangnhom[0] + 12, thangnhom[1] - 146)
            autoUtils.click(hwndkey, secondKey)
            time.sleep(0.5)
            autoUtils.click(hwndkey, thangnhom)
            time.sleep(0.5)
            res = True
        return res


    def danhboss(self,hwnd):
        # Force a quick auto check before fighting so auto mode is enabled in time.
        self.refreshAutoIfNeeded(hwnd, force=True)
        checkFight = self.checkFight2(hwnd)
        if checkFight is True:
            return True
        else:
            self.clickNpcDanh(hwnd)
            return False

    def clickHinhNhiemVu(self, hwnd):
        hinh_can_thu = []
        if self.hinh_nhiemvu is not None:
            hinh_can_thu.append(self.hinh_nhiemvu)
        hinh_can_thu.extend(self.hinh_nhiemvu_backup)

        if len(hinh_can_thu) == 0:
            return False

        scales = [0.88, 0.94, 1.0, 1.06, 1.12]
        for _ in range(4):
            screen = imgProcess.captureWindow(hwnd)
            for hinh in hinh_can_thu:
                p_nhiemvu = imgProcess.findImgPointMultiScale(
                    hinh,
                    screen,
                    scales=scales,
                    tolerance=0.76
                )
                if p_nhiemvu != (0, 0):
                    autoUtils.click(hwnd, p_nhiemvu)
                    time.sleep(0.3)
                    return True
            time.sleep(0.08)
        return False

    def clickNpcDanh(self, hwnd):
        if self.npc_danh is None:
            return False

        screen = imgProcess.captureWindow(hwnd)
        p_npc_danh = imgProcess.findImgPoint(self.npc_danh, screen, 0.75)
        if p_npc_danh != (0, 0):
            autoUtils.click(hwnd, p_npc_danh)
            time.sleep(0.3)
            return True
        return False

    def doNhanQ(self,hwnd):
        res = False

        # If receive button is already visible, click it first.
        screen = imgProcess.captureWindow(hwnd)
        self.p_nhanQ2 = imgProcess.findImgPoint(self.nhanQ2, screen)
        if self.p_nhanQ2 != (0, 0):
            autoUtils.click(hwnd, self.p_nhanQ2)
            time.sleep(0.3)
            self.clickTC = False

        screen = imgProcess.captureWindow(hwnd)
        self.p_nhanQ = imgProcess.findImgPoint(self.nhanQ, screen)
        if self.p_nhanQ != (0, 0):
            autoUtils.click(hwnd, self.p_nhanQ)
            self.p_nhanQ = (0, 0)
            self.clickTC = True
            return True

        if self.clickTC is True:
            self.clickThaiCo(hwnd)
            time.sleep(0.5)
            self.clickTC = False

        screen = imgProcess.captureWindow(hwnd)
        self.p_roikhoi = imgProcess.findImgPoint(self.roikhoi, screen)
        if self.p_roikhoi != (0, 0):
            self.p_quest = imgProcess.OffsetPoint(self.p_roikhoi, -68, -124)
            autoUtils.click(hwnd, self.p_quest)
            time.sleep(0.5)
            self.p_roikhoi = (0, 0)
            self.p_quest = (0, 0)
            self.clickTC = False

        screen = imgProcess.captureWindow(hwnd)
        self.p_npc = (0, 0)
        if self.npc_custom is not None:
            self.p_npc = imgProcess.findImgPoint(self.npc_custom, screen, 0.75)
        if self.p_npc == (0, 0):
            self.p_npc = imgProcess.findImgPoint(self.npc, screen, 0.7)

        if self.p_npc != (0, 0):
            autoUtils.click(hwnd, self.p_npc)
            time.sleep(0.3)
            self.p_nhanQ2 = imgProcess.findImgPoint(self.nhanQ2, screen)
            if self.p_nhanQ2 != (0, 0):
                autoUtils.click(hwnd, self.p_nhanQ2)
                self.p_nhanQ = (0, 0)
            self.clickTC = False
        else:
            # Retry opening interaction on next loop only when nothing relevant is visible.
            self.clickTC = True

        screen = imgProcess.captureWindow(hwnd)
        self.p_nhanQ = imgProcess.findImgPoint(self.nhanQ, screen)
        if self.p_nhanQ != (0, 0):
            autoUtils.click(hwnd, self.p_nhanQ)
            self.p_nhanQ = (0, 0)
            res = True
            self.clickTC = True
        return res

    def checkNhiemVuBat(self,hwnd):
        screen = imgProcess.captureWindow(hwnd)
        p = imgProcess.findImgPoint(self.npc,screen,0.7)
        if p != (0, 0):
            return True
        else:
            return False

    def boQ1(self, hwnd):
        res = False
        check = self.checkNhiemVuBat(hwnd)
        nv = (982, 649)
        checkFight = self.checkFight(hwnd)
        if checkFight is False:
            if check is False:
                autoUtils.click(hwnd, nv)
                time.sleep(0.5)
            screen = imgProcess.captureWindow(hwnd)
            self.p_npc = imgProcess.findImgPoint(self.npc, screen, 0.7)
            if self.p_npc != (0, 0):
                self.p_thaicomathan = imgProcess.findImgPoint(self.thaicomathan, screen, 0.7)
                thaicoselected = imgProcess.findImgPoint(self.thaicoselected, screen, 0.7)
                if self.p_thaicomathan != (0, 0) or thaicoselected != (0, 0):
                    if self.p_thaicomathan != (0, 0):
                        autoUtils.click(hwnd, self.p_thaicomathan)
                    if thaicoselected != (0, 0):
                        autoUtils.click(hwnd, thaicoselected)
                    time.sleep(0.5)
                    self.boQ(hwnd)
                    res = True
                else:
                    self.p_qphu = imgProcess.findImgPoint(self.qphu, screen)
                    self.p_qphuselected = imgProcess.findImgPoint(self.qphuselected, screen)
                    if self.p_qphuselected != (0, 0):
                        autoUtils.click(hwnd, self.p_qphuselected)
                    else:
                        if self.p_qphu != (0, 0):
                            autoUtils.click(hwnd, self.p_qphu)
                        else:
                            autoUtils.click(hwnd, nv)
                            res = True
                    time.sleep(0.5)
                    screen = imgProcess.captureWindow(hwnd)
                    self.p_thaicomathan = imgProcess.findImgPoint(self.thaicomathan, screen, 0.7)
                    thaicoselected = imgProcess.findImgPoint(self.thaicoselected, screen, 0.7)
                    if self.p_thaicomathan != (0, 0) or thaicoselected != (0, 0):
                        if self.p_thaicomathan != (0, 0):
                            autoUtils.click(hwnd, self.p_thaicomathan)
                        if thaicoselected != (0, 0):
                            autoUtils.click(hwnd, thaicoselected)
                        time.sleep(0.5)
                        self.boQ(hwnd)
                        res = True

        return res

    def boQ(self,hwnd):
        screen = imgProcess.captureWindow(hwnd)
        thaicoselected = imgProcess.findImgPoint(self.thaicoselected, screen, 0.7)
        while thaicoselected != (0, 0):
            autoUtils.click(hwnd, thaicoselected)
            time.sleep(0.5)
            self.p_bo = imgProcess.findImgPoint(self.bo, screen)
            if self.p_bo != (0, 0):
                autoUtils.click(hwnd, self.p_bo)
                time.sleep(0.5)
            screen = imgProcess.captureWindow(hwnd)
            self.p_co = imgProcess.findImgPoint(self.co, screen)
            if self.p_co != (0, 0):
                autoUtils.click(hwnd, self.p_co)
                time.sleep(0.5)
            screen = imgProcess.captureWindow(hwnd)
            thaicoselected = imgProcess.findImgPoint(self.thaicoselected, screen, 0.7)
            time.sleep(0.5)
        screen = imgProcess.captureWindow(hwnd)
        if self.nhiemvuclose is not None:
            p_close = imgProcess.findImgPoint(self.nhiemvuclose, screen, 0.85)
            if p_close != (0, 0):
                autoUtils.click(hwnd, p_close)
                return

        p = imgProcess.findImgPoint(self.nhiemvuopen,screen)
        if p != (0, 0):
            autoUtils.click(hwnd, (982, 649))

    def clickThaiCo(self,hwnd):
        autoUtils.click(hwnd,(161,605))

    def checkFight(self, hwnd):
        screen = imgProcess.captureWindow(hwnd)
        p = imgProcess.findImgPoint(self.sanxuat, screen)
        if p != (0, 0):
            return False
        else:
            return True

    def checkFight2(self,hwnd):
        screen = imgProcess.captureWindow(hwnd)
        p = imgProcess.findImgPoint(self.thongtin, screen)
        if p != (0, 0):
            return True
        else:
            return False

if __name__ == '__main__':
    app = QApplication(sys.argv)
    q = menu_thai_co()
    q.show()
    sys.exit(app.exec_())
