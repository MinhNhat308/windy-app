import sys
import os
import glob
import json
import shutil
import tempfile
import zipfile
import urllib.request
from dataclasses import dataclass
import openpyxl
from PyQt5.QtWidgets import *
from gui import mainMenu
from gui.tele_panel import TelePanel
from mapData import *
import startvpt
from openpyxl import Workbook
from PyQt5.QtCore import *
from PyQt5.QtGui import QFontDatabase, QFont, QColor
import subprocess


@dataclass
class account:
    title: str
    link: str
    group: str


class mainMenuUI(QMainWindow, mainMenu.Ui_mainWindow):
    def __init__(self):
        super().__init__()
        self.setupUi(self)
        # Set working directory to script location for relative paths to work
        script_dir = os.path.dirname(os.path.abspath(__file__))
        os.chdir(script_dir)
        self._shadow_effects = {}
        self._hover_animations = {}
        self._offset_animations = {}
        self._fade_animations = []
        self.dailyWin = []
        self.counter = 0
        self.loadLocalFonts()
        self.setupModernUiEffects()
        self.resizeTable()
        self.saveBtn.clicked.connect(self.SaveAccount)
        self.startBtn.clicked.connect(self.startBtnClicked)
        self.addBtn.clicked.connect(self.addRow)
        self.delBtn.clicked.connect(self.removeRow)
        self.accounts = []
        self.groups = []
        self.saveacc = []
        self.listWidget.itemClicked.connect(self.listItemClicked)
        self.tableWidget.setSortingEnabled(False)
        self.populateData()
        self.autoKsBtn.clicked.connect(self.moAutoKs)
        self.autoThaiCoBtn.clicked.connect(self.moAutoThaiCo)
        self.autoTrainBtn.clicked.connect(self.moAutoTrain)
        self.resetAutoBtn.clicked.connect(self.moResetAuto)
        self.updateBtn.clicked.connect(self.checkAndUpdateApp)
        self.tabWidget.setCurrentIndex(0)
        # Embed Tele panel into Tele tab
        self.telePanel = TelePanel(self.teleBody)
        self.teleBodyLayout.addWidget(self.telePanel)
        QTimer.singleShot(120, self.playIntroAnimation)

    def loadLocalFonts(self):
        root_dir = os.path.dirname(os.path.abspath(__file__))
        font_dirs = [
            os.path.join(root_dir, 'fonts'),
            os.path.join(root_dir, 'assets', 'fonts')
        ]

        for font_dir in font_dirs:
            if not os.path.isdir(font_dir):
                continue
            for pattern in ('*.ttf', '*.otf'):
                for font_file in glob.glob(os.path.join(font_dir, pattern)):
                    QFontDatabase.addApplicationFont(font_file)

        available = set(QFontDatabase().families())
        family = None
        for candidate in ('Segoe UI', 'Manrope', 'Montserrat'):
            if candidate in available:
                family = candidate
                break

        if family is None:
            return

        app_font = QFont(family, 10)
        app_font.setWeight(QFont.Medium)
        app_font.setStyleStrategy(QFont.PreferQuality)
        QApplication.instance().setFont(app_font)

        title_font = QFont(family, 17)
        title_font.setWeight(QFont.DemiBold)
        self.titleLabel.setFont(title_font)

        auto_title_font = QFont(family, 16)
        auto_title_font.setWeight(QFont.DemiBold)
        self.autoTitleLabel.setFont(auto_title_font)

        heading_font = QFont(family, 11)
        heading_font.setWeight(QFont.DemiBold)
        if hasattr(self, 'groupTitleLabel'):
            self.groupTitleLabel.setFont(heading_font)
        if hasattr(self, 'accountListLabel'):
            self.accountListLabel.setFont(heading_font)

    def setupModernUiEffects(self):
        self.setupButtonIcons()
        self.setupHoverGlowAnimation()

    def setupButtonIcons(self):
        icon_map = {
            self.startBtn: self.style().standardIcon(QStyle.SP_MediaPlay),
            self.saveBtn: self.style().standardIcon(QStyle.SP_DialogSaveButton),
            self.addBtn: self.style().standardIcon(QStyle.SP_FileDialogNewFolder),
            self.delBtn: self.style().standardIcon(QStyle.SP_TrashIcon),
            self.autoKsBtn: self.style().standardIcon(QStyle.SP_ComputerIcon),
            self.autoThaiCoBtn: self.style().standardIcon(QStyle.SP_DriveCDIcon),
            self.autoTrainBtn: self.style().standardIcon(QStyle.SP_MediaPlay),
            self.resetAutoBtn: self.style().standardIcon(QStyle.SP_BrowserReload),
            self.updateBtn: self.style().standardIcon(QStyle.SP_ArrowDown),
        }
        for btn, icon in icon_map.items():
            btn.setIcon(icon)
            btn.setIconSize(QSize(20, 20))

    def setupHoverGlowAnimation(self):
        self.animatedButtons = [
            self.startBtn,
            self.saveBtn,
            self.addBtn,
            self.delBtn,
            self.autoKsBtn,
            self.autoThaiCoBtn,
            self.autoTrainBtn,
            self.resetAutoBtn,
            self.updateBtn,
        ]

        for btn in self.animatedButtons:
            shadow = QGraphicsDropShadowEffect(btn)
            shadow.setColor(QColor(63, 155, 116, 110))
            shadow.setBlurRadius(18)
            shadow.setOffset(0, 4)
            btn.setGraphicsEffect(shadow)
            btn.installEventFilter(self)
            self._shadow_effects[btn] = shadow

    def playIntroAnimation(self):
        staged_widgets = [
            self.titleLabel,
            self.listWidget,
            self.tableWidget,
            self.autoTitleLabel,
            self.autoDescLabel,
            self.teleTitleLabel,
        ]
        for index, widget in enumerate(staged_widgets):
            effect = QGraphicsOpacityEffect(widget)
            widget.setGraphicsEffect(effect)
            effect.setOpacity(0.0)

            animation = QPropertyAnimation(effect, b'opacity', self)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setDuration(360 + (index * 80))
            animation.setEasingCurve(QEasingCurve.OutCubic)
            animation.start()
            self._fade_animations.append(animation)

    def animateButtonShadow(self, btn, target_blur, target_offset):
        shadow = self._shadow_effects.get(btn)
        if shadow is None:
            return

        blur_anim = QPropertyAnimation(shadow, b'blurRadius', self)
        blur_anim.setDuration(180)
        blur_anim.setStartValue(shadow.blurRadius())
        blur_anim.setEndValue(target_blur)
        blur_anim.setEasingCurve(QEasingCurve.OutCubic)
        blur_anim.start()

        start_offset = shadow.offset()
        offset_anim = QVariantAnimation(self)
        offset_anim.setDuration(180)
        offset_anim.setStartValue(start_offset.y())
        offset_anim.setEndValue(target_offset)
        offset_anim.setEasingCurve(QEasingCurve.OutCubic)
        offset_anim.valueChanged.connect(lambda y, s=shadow, x=start_offset.x(): s.setOffset(x, float(y)))
        offset_anim.start()

        self._hover_animations[btn] = blur_anim
        self._offset_animations[btn] = offset_anim

    def eventFilter(self, watched, event):
        if watched in getattr(self, 'animatedButtons', []):
            if event.type() == QEvent.Enter:
                self.animateButtonShadow(watched, 34, 10)
            elif event.type() == QEvent.Leave:
                self.animateButtonShadow(watched, 18, 4)
        return super().eventFilter(watched, event)

    def moAutoKs(self):
        self.launchAutoTool('autoKs.exe', 'autoKs.py', 'autoKs.bat', 'autoKs')

    def moAutoThaiCo(self):
        self.launchAutoTool('auto_thai_co.exe', 'auto_thai_co.py', 'auto_thai_co.bat', 'auto_thai_co')

    def moAutoTrain(self):
        self.launchAutoTool('autotrain.exe', 'autoTrain.py', 'autotrain.bat', 'autotrain')

    def moResetAuto(self):
        self.launchAutoTool('resetAuto.exe', 'resetAuto.py', 'resetAuto.bat', 'resetAuto')

    def getAppRootDir(self):
        if getattr(sys, 'frozen', False):
            return os.path.dirname(sys.executable)
        return os.path.dirname(os.path.abspath(__file__))

    def loadUpdateConfig(self):
        root_dir = self.getAppRootDir()
        config_path = os.path.join(root_dir, 'update_config.json')
        if not os.path.exists(config_path):
            return {}
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}

    def loadLocalVersion(self):
        root_dir = self.getAppRootDir()
        version_path = os.path.join(root_dir, 'app_version.json')
        if not os.path.exists(version_path):
            return '0.0.0'
        try:
            with open(version_path, 'r', encoding='utf-8') as f:
                return str(json.load(f).get('version', '0.0.0'))
        except Exception:
            return '0.0.0'

    def parseVersion(self, text):
        parts = str(text).strip().split('.')
        out = []
        for part in parts:
            digits = ''.join(ch for ch in part if ch.isdigit())
            out.append(int(digits) if digits != '' else 0)
        while len(out) < 3:
            out.append(0)
        return tuple(out[:3])

    def isRemoteVersionNewer(self, local_version, remote_version):
        return self.parseVersion(remote_version) > self.parseVersion(local_version)

    def fetchUpdateManifest(self, manifest_url):
        req = urllib.request.Request(manifest_url, headers={'User-Agent': 'Windy-VPT-App-Updater/1.0'})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read().decode('utf-8')
        return json.loads(data)

    def checkAndUpdateApp(self):
        config = self.loadUpdateConfig()
        manifest_url = config.get('manifest_url', '').strip()
        if manifest_url == '':
            QMessageBox.information(
                self,
                'Chưa cấu hình update',
                'Thiếu manifest_url trong file update_config.json.\n'
                'Ví dụ: {"manifest_url": "https://.../update_manifest.json"}'
            )
            return

        try:
            self.updateBtn.setEnabled(False)
            self.updateBtn.setText('Đang kiểm tra...')

            local_version = self.loadLocalVersion()
            manifest = self.fetchUpdateManifest(manifest_url)

            remote_version = str(manifest.get('version', '0.0.0'))
            package_url = str(manifest.get('package_url', '')).strip()
            entry_folder = str(manifest.get('entry_folder', 'Windy - VPT App')).strip()
            entry_exe = str(manifest.get('entry_exe', 'Windy - VPT App.exe')).strip()
            notes = str(manifest.get('notes', '')).strip()

            if package_url == '':
                QMessageBox.warning(self, 'Manifest lỗi', 'Manifest thiếu package_url.')
                return

            if not self.isRemoteVersionNewer(local_version, remote_version):
                QMessageBox.information(self, 'Đã mới nhất', f'Phiên bản hiện tại: {local_version}\nKhông có bản mới hơn.')
                return

            msg = f'Phát hiện bản mới: {remote_version}\nHiện tại: {local_version}\n\nBạn có muốn tải và cập nhật ngay không?'
            if notes != '':
                msg += f'\n\nGhi chú:\n{notes}'
            answer = QMessageBox.question(self, 'Cập nhật Windy - VPT App', msg, QMessageBox.Yes | QMessageBox.No)
            if answer != QMessageBox.Yes:
                return

            self.updateBtn.setText('Đang tải...')
            self.downloadAndApplyUpdate(package_url, remote_version, entry_folder, entry_exe)
        except Exception as e:
            QMessageBox.critical(self, 'Lỗi cập nhật', f'Không thể cập nhật:\n{e}')
        finally:
            self.updateBtn.setEnabled(True)
            self.updateBtn.setText('Cập Nhật App')

    def downloadAndApplyUpdate(self, package_url, remote_version, entry_folder, entry_exe):
        root_dir = self.getAppRootDir()
        temp_dir = tempfile.mkdtemp(prefix='windy_update_')
        zip_path = os.path.join(temp_dir, 'update_package.zip')
        extract_dir = os.path.join(temp_dir, 'extracted')

        req = urllib.request.Request(package_url, headers={'User-Agent': 'Windy-VPT-App-Updater/1.0'})
        with urllib.request.urlopen(req, timeout=60) as resp, open(zip_path, 'wb') as out:
            out.write(resp.read())

        with zipfile.ZipFile(zip_path, 'r') as zf:
            zf.extractall(extract_dir)

        source_dir = os.path.join(extract_dir, entry_folder)
        if not os.path.isdir(source_dir):
            source_dir = extract_dir

        if not getattr(sys, 'frozen', False):
            target_preview = os.path.join(root_dir, '_update_preview')
            if os.path.exists(target_preview):
                shutil.rmtree(target_preview, ignore_errors=True)
            shutil.copytree(source_dir, target_preview)
            QMessageBox.information(
                self,
                'Đã tải xong bản mới',
                f'Đã giải nén vào:\n{target_preview}\n\nĐang chạy dạng source nên không tự đè file đang chạy.'
            )
            return

        bat_path = os.path.join(temp_dir, 'apply_update.bat')
        current_exe = sys.executable
        entry_exe_path = os.path.join(root_dir, entry_exe)
        if os.path.exists(entry_exe_path):
            current_exe = entry_exe_path

        with open(bat_path, 'w', encoding='utf-8') as f:
            f.write('@echo off\n')
            f.write('setlocal\n')
            f.write('timeout /t 2 /nobreak >nul\n')
            f.write(f'xcopy /e /i /y /q "{source_dir}" "{root_dir}\\"\n')
            f.write(f'start "" "{current_exe}"\n')

        QMessageBox.information(
            self,
            'Đang áp dụng cập nhật',
            f'Đã tải bản {remote_version}.\nApp sẽ tự đóng để áp dụng cập nhật và mở lại.'
        )
        subprocess.Popen(['cmd', '/c', bat_path], cwd=root_dir, creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0))
        QApplication.instance().quit()

    def launchAutoTool(self, exe_name, py_name, bat_name, folder_name=''):
        root_dir = self.getAppRootDir()

        exe_candidates = [os.path.join(root_dir, exe_name)]
        if folder_name != '':
            exe_candidates.append(os.path.join(root_dir, folder_name, exe_name))

        bat_path = os.path.join(root_dir, bat_name)
        py_path = os.path.join(root_dir, py_name)

        try:
            for exe_path in exe_candidates:
                if not os.path.exists(exe_path):
                    continue
                try:
                    subprocess.Popen(exe_path, shell=False, cwd=root_dir)
                    return
                except Exception as e:
                    print(f'[ERROR exe] {e}')

            if getattr(sys, 'frozen', False):
                error_msg = (
                    'Ban dong goi dang thieu file tool EXE:\n'
                    f'- {exe_name}\n\n'
                    'Hay build lai release de dong goi day du tool phu.'
                )
                QMessageBox.warning(self, 'Khong mo duoc tool', error_msg)
                return

            if os.path.exists(bat_path):
                try:
                    subprocess.Popen(bat_path, shell=True, cwd=root_dir)
                    return
                except Exception as e:
                    print(f'[ERROR bat] {e}')

            if os.path.exists(py_path):
                python_commands = [
                    [sys.executable, py_path],
                    ['py', '-3.11', py_path],
                    ['python', py_path],
                ]
                for command in python_commands:
                    try:
                        subprocess.Popen(command, cwd=root_dir)
                        print(f'[SUCCESS] Launched {py_name}')
                        return
                    except FileNotFoundError:
                        continue
                    except Exception as e:
                        print(f'[ERROR py] {e}')
                        continue

            error_msg = f'Không tìm thấy file để chạy:\n- {exe_name}\n- {bat_name}\n- {py_name}'
            QMessageBox.warning(self, 'Không mở được tool', error_msg)
        except Exception as e:
            print(f'[FATAL] {e}')
            QMessageBox.critical(self, 'Lỗi', f'Lỗi: {str(e)}')

    def populateData(self):
        self.accounts.clear()
        self.groups.clear()
        self.groups = ['All']
        self.tableWidget.clearContents()
        self.tableWidget.setRowCount(0)
        self.listWidget.clear()
        account_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'account', 'link_account.xlsx')
        workbookData = openpyxl.load_workbook(filename=account_file)
        sheet = workbookData.active
        for row in sheet.iter_rows(min_row=2, values_only=True):

            if (row[title] != None):
                t = row[title].strip()
            else:
                t = ''
            if (row[link] != None):
                l = row[link].strip()
            else:
                l = ''
            if (row[group] != None):
                g = row[group].strip()
            else:
                g = ''

            acc = account(title=t.strip(),
                          link=l.strip(),
                          group=g.strip())
            if acc.title!='' or acc.link!='' or acc.group!='':
                self.accounts.append(acc)
            self.groups.append(acc.group)


        self.groups = list(dict.fromkeys(self.groups))
        for item in self.groups:
            if (item != ''):
                self.listWidget.addItem(item)
        self.listWidget.addItem('No Group')
        self.listWidget.setCurrentRow(0)

        self.showData('All')

    def listItemClicked(self):
        x = self.listWidget.selectedItems()
        groupName = x[0].text()
        self.showData(groupName)

    def showData(self, groupName):
        self.tableWidget.clearContents()
        self.tableWidget.setRowCount(0)
        index = 0
        for acc in self.accounts:
            if groupName == 'All':
                self.addAccountToTable(index, acc.title, acc.link, acc.group)
                index = index + 1

            elif groupName == 'No Group':
                if acc.group == '':
                    self.addAccountToTable(index, acc.title, acc.link, acc.group)
                    index = index + 1
            else:
                if acc.group == groupName:
                    self.addAccountToTable(index, acc.title, acc.link, acc.group)
                    index = index + 1

        pass

    def resizeTable(self):
        x = self.tableWidget.horizontalHeader()
        x.setSectionResizeMode(1, QHeaderView.Stretch)

    def addAccountToTable(self, rowPos, title, link, group):
        rowCount = self.tableWidget.rowCount()
        self.tableWidget.insertRow(rowCount)
        self.tableWidget.setItem(rowPos, 0, QTableWidgetItem(title))
        self.tableWidget.setItem(rowPos, 1, QTableWidgetItem(link))
        self.tableWidget.setItem(rowPos, 2, QTableWidgetItem(group))

    def SaveAccount(self):
        self.saveacc.clear()
        for row in range(self.tableWidget.rowCount()):
            t = self.tableWidget.item(row, 0).text()
            l = self.tableWidget.item(row, 1).text()
            g = self.tableWidget.item(row, 2).text()
            acc = account(title=t, link=l, group=g)
            self.saveacc.append(acc)

        for saveacc in self.saveacc:
            exist = False
            for acc in self.accounts:
                if acc.link == saveacc.link:
                    exist = True
                    acc.title = saveacc.title
                    acc.group = saveacc.group
                    break
                if acc.title == saveacc.title:
                    exist = True
                    acc.link = saveacc.link
                    acc.group = saveacc.group
            if exist == False:
                self.accounts.append(saveacc)


        toSave = Workbook()
        sheet = toSave.active
        index = 2
        sheet['A1'] = 'title'
        sheet['B1'] = 'link'
        sheet['C1'] = 'group'
        sheet.column_dimensions['A'].width = 20
        sheet.column_dimensions['B'].width = 170
        sheet.column_dimensions['C'].width = 20
        for data in self.accounts:
            if (data.title != '' or data.link != '' or data.group != ''):
                sheet.cell(row=index, column=1).value = data.title.strip()
                sheet.cell(row=index, column=2).value = data.link.strip()
                sheet.cell(row=index, column=3).value = data.group.strip()
            index = index + 1
        sheet.auto_filter.ref = sheet.dimensions
        account_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'account', 'link_account.xlsx')
        toSave.save(account_file)
        self.populateData()
        pass

    def startBtnClicked(self):
        selected = self.tableWidget.selectionModel().selectedRows()
        if not selected:
            QMessageBox.information(self, "Mở game", "Chọn ít nhất một dòng account.")
            return

        for row in selected:
            title = self.tableWidget.item(row.row(), 0).text().strip()
            link = self.tableWidget.item(row.row(), 1).text().strip()
            try:
                hwnd = startvpt.startGame(title, link)
                QMessageBox.information(
                    self,
                    "Mở game",
                    f"Đã mở Flash20 trong app.\nTitle: {title}\nhwnd={hwnd}",
                )
            except Exception as exc:
                QMessageBox.critical(
                    self,
                    "Mở game",
                    f"{title}\n\n{exc}\n\n"
                    "Nếu chưa có Flash20: chạy setup_bundled_flash.ps1 trong thư mục project.",
                )
        pass

    def addRow(self):
        rowCount = self.tableWidget.rowCount()
        self.addAccountToTable(rowCount, '', '', '')
        self.tableWidget.selectRow(len(self.accounts))
        pass

    def removeRow(self):

        indexes = [QPersistentModelIndex(index) for index in self.tableWidget.selectionModel().selectedRows()]
        for index in indexes:
            t = self.tableWidget.item(index.row(),0).text()
            l = self.tableWidget.item(index.row(),1).text()
            g = self.tableWidget.item(index.row(),2).text()
            acc = account(t,l,g)
            for i in range(len(self.accounts)):
                if self.accounts[i] == acc:
                    self.accounts.pop(i)
                    break
            self.tableWidget.removeRow(index.row())


if __name__ == '__main__':
    app = QApplication(sys.argv)
    mainMenu = mainMenuUI()
    mainMenu.show()
    sys.exit(app.exec_())
