"""
Tele NPC panel — dùng chung trong tab Tele của Windy VPT App.
"""
from __future__ import annotations

from typing import List, Optional

from PyQt5.QtCore import QObject, QThread, QTimer, pyqtSignal, Qt
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import autoUtils
import win32gui
import win32process
from npc_data import NpcRow, load_npc_data
from tele_npc_fast import (
    _norm,
    close_handle,
    load_map_clicks,
    open_process_rw,
    read_map_id,
    tele_npc,
)
from tele_vpt import bmx_xy


class TeleWorker(QObject):
    finished = pyqtSignal(dict)
    failed = pyqtSignal(str)

    def __init__(self, title: str, npc: str, map_name: str, force_leave: bool):
        super().__init__()
        self.title = title
        self.npc = npc
        self.map_name = map_name
        self.force_leave = force_leave

    def run(self):
        try:
            hwnd = autoUtils.getHandle(self.title)
            if not hwnd:
                # fuzzy title
                def _cb(h, acc):
                    if win32gui.IsWindowVisible(h):
                        t = win32gui.GetWindowText(h) or ""
                        if self.title.lower() in t.lower():
                            acc.append(h)

                found: list = []
                win32gui.EnumWindows(_cb, found)
                hwnd = found[0] if found else None
            if not hwnd:
                self.failed.emit(f"Không thấy cửa sổ: {self.title}")
                return
            info = tele_npc(
                hwnd,
                self.npc,
                map_name=self.map_name,
                force_leave=self.force_leave,
            )
            self.finished.emit(info)
        except SystemExit as e:
            self.failed.emit(str(e))
        except Exception as e:
            self.failed.emit(str(e))


class TelePanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: List[NpcRow] = []
        self._maps: List[str] = []
        self._clicks = {}
        self._thread: Optional[QThread] = None
        self._worker: Optional[TeleWorker] = None
        self._build()
        self.reload_data()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh_live)
        self._timer.start(2500)
        QTimer.singleShot(200, self.refresh_windows)
        QTimer.singleShot(400, self.refresh_live)

    def _build(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        # Left: search + list
        left = QFrame()
        left.setObjectName("teleCard")
        left_l = QVBoxLayout(left)
        left_l.setContentsMargins(16, 14, 16, 14)
        left_l.setSpacing(10)

        head = QLabel("Teleport NPC")
        head.setObjectName("teleSectionTitle")
        left_l.addWidget(head)
        sub = QLabel("Tìm trong 1.txt → tele memory sticky (page 2 tự chuyển)")
        sub.setObjectName("teleMuted")
        sub.setWordWrap(True)
        left_l.addWidget(sub)

        row = QHBoxLayout()
        self.searchEdit = QLineEdit()
        self.searchEdit.setPlaceholderText("Edward, Cammy, Vân Đài…")
        self.searchEdit.textChanged.connect(self.apply_filter)
        row.addWidget(self.searchEdit, 2)
        self.mapCombo = QComboBox()
        self.mapCombo.addItem("Tất cả map", "")
        self.mapCombo.currentIndexChanged.connect(self.apply_filter)
        row.addWidget(self.mapCombo, 1)
        left_l.addLayout(row)

        self.npcList = QListWidget()
        self.npcList.setObjectName("teleNpcList")
        self.npcList.itemSelectionChanged.connect(self._on_select)
        left_l.addWidget(self.npcList, 1)

        root.addWidget(left, 3)

        # Right: dest + live + tele
        right = QVBoxLayout()
        right.setSpacing(12)

        dest = QFrame()
        dest.setObjectName("teleCard")
        dest_l = QVBoxLayout(dest)
        dest_l.setContentsMargins(16, 14, 16, 14)
        dest_l.setSpacing(8)
        dest_l.addWidget(self._label("Điểm đến", "teleSectionTitle"))
        self.destNpc = QLabel("Chọn NPC bên trái")
        self.destNpc.setObjectName("teleDestName")
        self.destNpc.setWordWrap(True)
        dest_l.addWidget(self.destNpc)
        self.destMap = QLabel("")
        self.destMap.setObjectName("teleMuted")
        dest_l.addWidget(self.destMap)
        self.destCoords = QLabel("—, —")
        self.destCoords.setObjectName("teleCoords")
        dest_l.addWidget(self.destCoords)

        dest_l.addWidget(self._label("Cửa sổ game", "teleMuted"))
        self.titleCombo = QComboBox()
        self.titleCombo.setEditable(True)
        self.titleCombo.setInsertPolicy(QComboBox.NoInsert)
        self.titleCombo.addItem("windy")
        dest_l.addWidget(self.titleCombo)

        self.forceLeave = QCheckBox("Force leave nếu đang cùng map")
        self.forceLeave.setChecked(True)
        dest_l.addWidget(self.forceLeave)

        self.teleBtn = QPushButton("Tele ngay")
        self.teleBtn.setObjectName("telePrimaryBtn")
        self.teleBtn.setMinimumHeight(48)
        self.teleBtn.setCursor(Qt.PointingHandCursor)
        self.teleBtn.clicked.connect(self.do_tele)
        self.teleBtn.setEnabled(False)
        dest_l.addWidget(self.teleBtn)

        self.statusLabel = QLabel("Sẵn sàng")
        self.statusLabel.setObjectName("teleMuted")
        self.statusLabel.setWordWrap(True)
        dest_l.addWidget(self.statusLabel)
        right.addWidget(dest)

        live = QFrame()
        live.setObjectName("teleCard")
        live_l = QVBoxLayout(live)
        live_l.setContentsMargins(16, 14, 16, 14)
        live_l.setSpacing(6)
        live_l.addWidget(self._label("Live", "teleSectionTitle"))
        self.liveTitle = QLabel("—")
        self.liveTitle.setObjectName("teleMuted")
        self.liveTitle.setWordWrap(True)
        live_l.addWidget(self.liveTitle)
        self.liveCoords = QLabel("map_id — · —, —")
        self.liveCoords.setObjectName("teleCoordsSmall")
        live_l.addWidget(self.liveCoords)
        refreshRow = QHBoxLayout()
        refreshBtn = QPushButton("Làm mới cửa sổ")
        refreshBtn.clicked.connect(self.refresh_windows)
        refreshRow.addWidget(refreshBtn)
        refreshRow.addStretch(1)
        live_l.addLayout(refreshRow)
        right.addWidget(live)
        right.addStretch(1)

        wrap = QWidget()
        wrap.setLayout(right)
        wrap.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        root.addWidget(wrap, 2)

    def _label(self, text: str, obj: str) -> QLabel:
        lb = QLabel(text)
        lb.setObjectName(obj)
        return lb

    def reload_data(self):
        self._rows, src = load_npc_data()
        self._clicks = load_map_clicks()
        maps = sorted({r.map_name for r in self._rows}, key=lambda s: _norm(s))
        self._maps = maps
        cur = self.mapCombo.currentData()
        self.mapCombo.blockSignals(True)
        self.mapCombo.clear()
        self.mapCombo.addItem("Tất cả map", "")
        for m in maps:
            self.mapCombo.addItem(m, m)
        # restore
        idx = max(0, self.mapCombo.findData(cur))
        self.mapCombo.setCurrentIndex(idx)
        self.mapCombo.blockSignals(False)
        self.apply_filter()
        self.statusLabel.setText(f"NPC data: {len(self._rows)} · {src or 'bundled'}")

    def apply_filter(self):
        q = _norm(self.searchEdit.text())
        mfilter = self.mapCombo.currentData() or ""
        mn = _norm(mfilter)
        self.npcList.clear()
        n = 0
        for r in self._rows:
            if mn and mn not in _norm(r.map_name):
                continue
            if q and q not in _norm(r.npc_name) and q not in _norm(r.map_name):
                continue
            has = _norm(r.map_name) in self._clicks
            item = QListWidgetItem(
                f"{r.npc_name}\n{r.map_name}  ·  {r.x},{r.y}"
                + ("" if has else "  (no click)")
            )
            item.setData(Qt.UserRole, r)
            if not has:
                item.setForeground(Qt.gray)
            self.npcList.addItem(item)
            n += 1
            if n >= 200:
                break

    def _on_select(self):
        items = self.npcList.selectedItems()
        if not items:
            self.teleBtn.setEnabled(False)
            self.destNpc.setText("Chọn NPC bên trái")
            self.destMap.setText("")
            self.destCoords.setText("—, —")
            return
        r: NpcRow = items[0].data(Qt.UserRole)
        self.destNpc.setText(r.npc_name)
        self.destMap.setText(r.map_name)
        self.destCoords.setText(f"{r.x}, {r.y}")
        self.teleBtn.setEnabled(_norm(r.map_name) in self._clicks)

    def refresh_windows(self):
        titles = []

        def _cb(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return
            t = (win32gui.GetWindowText(hwnd) or "").strip()
            if not t:
                return
            low = t.lower()
            if any(k in low for k in ("windy", "flash", "vua", "pháp", "gom", "s12")) or len(t) > 2:
                titles.append(t)

        win32gui.EnumWindows(_cb, None)
        titles = sorted(set(titles), key=lambda s: (0 if "windy" in s.lower() else 1, s.lower()))
        cur = self.titleCombo.currentText().strip() or "windy"
        self.titleCombo.blockSignals(True)
        self.titleCombo.clear()
        self.titleCombo.addItem("windy")
        for t in titles[:40]:
            if t.lower() != "windy":
                self.titleCombo.addItem(t)
        # keep selection
        i = self.titleCombo.findText(cur)
        if i >= 0:
            self.titleCombo.setCurrentIndex(i)
        else:
            self.titleCombo.setEditText(cur)
        self.titleCombo.blockSignals(False)

    def refresh_live(self):
        title = self.titleCombo.currentText().strip() or "windy"
        hwnd = autoUtils.getHandle(title)
        if not hwnd:
            self.liveTitle.setText("Chưa bắt cửa sổ")
            self.liveCoords.setText("map_id — · —, —")
            return
        try:
            name = win32gui.GetWindowText(hwnd)
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            handle = open_process_rw(pid)
            try:
                mid = read_map_id(handle)
                bx, by = bmx_xy(handle)[:2]
            finally:
                close_handle(handle)
            self.liveTitle.setText(name or title)
            self.liveCoords.setText(f"map_id {mid} · {bx:.0f}, {by:.0f}")
        except Exception as e:
            self.liveTitle.setText(title)
            self.liveCoords.setText(f"lỗi: {e}")

    def do_tele(self):
        items = self.npcList.selectedItems()
        if not items:
            return
        if self._thread is not None and self._thread.isRunning():
            QMessageBox.information(self, "Tele", "Đang tele — đợi xong.")
            return
        r: NpcRow = items[0].data(Qt.UserRole)
        title = self.titleCombo.currentText().strip() or "windy"
        self.teleBtn.setEnabled(False)
        self.statusLabel.setText(f"Đang tele → {r.npc_name}…")

        self._thread = QThread(self)
        self._worker = TeleWorker(
            title, r.npc_name, r.map_name, self.forceLeave.isChecked()
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self._on_tele_ok)
        self._worker.failed.connect(self._on_tele_fail)
        self._worker.finished.connect(self._thread.quit)
        self._worker.failed.connect(self._thread.quit)
        self._thread.finished.connect(self._cleanup_thread)
        self._thread.start()

    def _on_tele_ok(self, info: dict):
        ms = info.get("ms", "?")
        self.statusLabel.setText(
            f"OK · {info.get('map')} · {info.get('target')} · {ms} ms"
        )
        self.refresh_live()
        self.teleBtn.setEnabled(True)

    def _on_tele_fail(self, msg: str):
        self.statusLabel.setText(f"Lỗi: {msg}")
        QMessageBox.warning(self, "Tele thất bại", msg)
        self.teleBtn.setEnabled(bool(self.npcList.selectedItems()))

    def _cleanup_thread(self):
        if self._worker:
            self._worker.deleteLater()
            self._worker = None
        if self._thread:
            self._thread.deleteLater()
            self._thread = None
