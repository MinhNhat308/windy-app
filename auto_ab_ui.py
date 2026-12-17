import json
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

import cv2
import numpy as np
import win32api
import win32con
import win32gui
from PIL import ImageGrab

import _no_mouse as _shared_no_mouse


pyautogui = _shared_no_mouse.pyautogui

from imgProcess import captureWindow, findImgPoint, findImgPointMultiScale

try:
    import pytesseract
except Exception:
    pytesseract = None


BASE_DIR = Path(__file__).resolve().parent
PLANT_POINTS_FILE = BASE_DIR / "backup" / "ab_click_points_ui.json"
HARVEST_POINTS_FILE = BASE_DIR / "backup" / "ab_click_points_harvest.json"
PLANT_MACRO_FILE = BASE_DIR / "backup" / "ab_click_macro.json"
HARVEST_MACRO_FILE = BASE_DIR / "backup" / "ab_click_macro_harvest.json"
PLANT_MACRO_RUN_REPORT_FILE = BASE_DIR / "backup" / "ab_macro_last_run_report.json"
HARVEST_MACRO_RUN_REPORT_FILE = BASE_DIR / "backup" / "ab_macro_last_run_report_harvest.json"
IMG_DIR = BASE_DIR / "img" / "ab"
SEED_RUNTIME_TEMPLATE = "seed_runtime.png"
SEED_RUNTIME_CAPTURE_DELAY_SECONDS = 1.2
SEED_RUNTIME_MAX_OFFSET_PX = 90
SEED_TEMPLATE_MIN_STDDEV = 12.0
STEP_DELAY_SECONDS = 2.0
ODAT_CLICK_DELAY_SECONDS = 3.2
ODAT_SUCCESS_TIMEOUT_SECONDS = 2.5
ODAT_RETRY_PER_CELL = 2
OPEN_BAG_TIMEOUT_SECONDS = 1.4
BAG_OPEN_IMAGE_CANDIDATES = ("motuidothanhcong.png", "motuidoithanhcong.png")
BAG_OPEN_TOLERANCE_PRIMARY = 0.50
BAG_OPEN_TOLERANCE_RETRY = 0.46
SINGLE_PLOT_SUCCESS_CANDIDATES = ("trongthanhcong1o.png", "datrongthanhcong.png")
SINGLE_PLOT_TOLERANCE = 0.48
SINGLE_PLOT_TOLERANCE_RETRY = 0.42
STEP_IMAGE_TOLERANCE = 0.50
MACRO_SAME_TOLERANCE_PX = 4
PROBE_XY_DELAY_SECONDS = 1.5
UNPLANTED_BROWN_MIN_RATIO = 0.15


class AutoABUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Auto AB Tool UI")
        self.root.geometry("760x560")

        self.points = {}
        self.running = False
        self.stop_event = threading.Event()
        self.recording = False
        self.recorded_events = []
        self.record_append_mode = False
        self.shift_latched = False
        self.use_macro_var = tk.BooleanVar(value=False)

        self.window_title_var = tk.StringVar(value="Albion Online Client")
        self.pick_delay_var = tk.StringVar(value="3")
        self.loop_delay_var = tk.StringVar(value="1.2")
        self.grid_step_var = tk.StringVar(value="30")
        self.macro_step_delay_var = tk.StringVar(value="0.30")
        self.macro_start_step_var = tk.StringVar(value="1")
        self.edit_step_x_var = tk.StringVar(value="")
        self.edit_step_y_var = tk.StringVar(value="")
        self.edit_step_t_var = tk.StringVar(value="")
        self.edit_step_shift_var = tk.StringVar(value="SHIFT: OFF")
        self.probe_xy_var = tk.StringVar(value="x=?, y=?")
        self.only_brown_var = tk.BooleanVar(value=True)
        self.no_mouse_var = tk.BooleanVar(value=False)

        self._build_ui()
        self._bind_hotkeys()
        self._load_points()

    def _active_profile(self):
        tab_text = self.notebook.tab(self.notebook.select(), "text")
        return "harvest" if tab_text == "Thu hoach" else "plant"

    def _current_points_file(self):
        return HARVEST_POINTS_FILE if self._active_profile() == "harvest" else PLANT_POINTS_FILE

    def _current_macro_file(self):
        return HARVEST_MACRO_FILE if self._active_profile() == "harvest" else PLANT_MACRO_FILE

    def _current_report_file(self):
        return HARVEST_MACRO_RUN_REPORT_FILE if self._active_profile() == "harvest" else PLANT_MACRO_RUN_REPORT_FILE

    def _build_ui(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=8)

        self.tab_plant = ttk.Frame(self.notebook)
        self.tab_harvest = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_plant, text="Trong")
        self.notebook.add(self.tab_harvest, text="Thu hoach")
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        frame_top = ttk.LabelFrame(self.tab_plant, text="Cai dat")
        frame_top.pack(fill="x", padx=10, pady=8)

        ttk.Label(frame_top, text="Window title:").grid(row=0, column=0, padx=6, pady=6, sticky="w")
        ttk.Entry(frame_top, textvariable=self.window_title_var, width=34).grid(
            row=0, column=1, padx=6, pady=6, sticky="w"
        )

        ttk.Label(frame_top, text="Delay lay vi tri (s):").grid(row=0, column=2, padx=6, pady=6, sticky="w")
        ttk.Entry(frame_top, textvariable=self.pick_delay_var, width=10).grid(row=0, column=3, padx=6, pady=6)

        ttk.Label(frame_top, text="Delay vong lap (s):").grid(row=0, column=4, padx=6, pady=6, sticky="w")
        ttk.Entry(frame_top, textvariable=self.loop_delay_var, width=10).grid(row=0, column=5, padx=6, pady=6)
        ttk.Label(frame_top, text="Grid step odat:").grid(row=0, column=6, padx=6, pady=6, sticky="w")
        ttk.Entry(frame_top, textvariable=self.grid_step_var, width=8).grid(row=0, column=7, padx=6, pady=6)
        ttk.Checkbutton(frame_top, text="Chi trong o nau", variable=self.only_brown_var).grid(
            row=1, column=0, columnspan=3, padx=6, pady=4, sticky="w"
        )
        ttk.Checkbutton(frame_top, text="Khong chiem chuot (thu)", variable=self.no_mouse_var).grid(
            row=1, column=3, columnspan=3, padx=6, pady=4, sticky="w"
        )

        frame_pick = ttk.LabelFrame(self.tab_plant, text="Lay vi tri")
        frame_pick.pack(fill="x", padx=10, pady=8)

        ttk.Button(frame_pick, text="Lay vi tri Tui do", command=lambda: self.capture_point("tuido")).grid(
            row=0, column=0, padx=8, pady=8
        )
        ttk.Button(frame_pick, text="Lay vi tri Hat giong", command=lambda: self.capture_point("seed")).grid(
            row=0, column=1, padx=8, pady=8
        )
        ttk.Button(frame_pick, text="Lay vi tri Nut dat", command=lambda: self.capture_point("nutdat")).grid(
            row=0, column=2, padx=8, pady=8
        )
        ttk.Button(frame_pick, text="Lay vi tri O dat giua", command=lambda: self.capture_point("odat_center")).grid(
            row=0, column=3, padx=8, pady=8
        )
        ttk.Button(frame_pick, text="Lay vi tri 9 o dat mau", command=self.capture_odat_9_samples).grid(
            row=0, column=4, padx=8, pady=8
        )
        ttk.Button(frame_pick, text="Lay 1 vi tri neo O dat", command=lambda: self.capture_point("odat_anchor")).grid(
            row=0, column=5, padx=8, pady=8
        )

        frame_action = ttk.LabelFrame(self.tab_plant, text="Dieu khien")
        frame_action.pack(fill="x", padx=10, pady=8)

        ttk.Button(frame_action, text="Save points", command=self._save_points).grid(row=0, column=0, padx=8, pady=8)
        ttk.Button(frame_action, text="Reload points", command=self._load_points).grid(
            row=0, column=1, padx=8, pady=8
        )
        ttk.Button(frame_action, text="Run 1 lan", command=self.run_once).grid(row=0, column=2, padx=8, pady=8)
        ttk.Button(frame_action, text="Start loop", command=self.start_loop).grid(row=0, column=3, padx=8, pady=8)
        ttk.Button(frame_action, text="Tiep tuc", command=self.resume_loop).grid(row=0, column=4, padx=8, pady=8)
        ttk.Button(frame_action, text="Stop", command=self.stop_loop).grid(row=0, column=5, padx=8, pady=8)
        ttk.Button(frame_action, text="Record Moi", command=self.start_macro_record).grid(
            row=1, column=0, padx=8, pady=8
        )
        ttk.Button(frame_action, text="Record Tiep", command=self.start_macro_record_append).grid(
            row=1, column=1, padx=8, pady=8
        )
        ttk.Button(frame_action, text="Stop Record", command=self.stop_macro_record).grid(
            row=1, column=2, padx=8, pady=8
        )
        ttk.Button(frame_action, text="Run Macro 1 lan", command=self.run_macro_once).grid(
            row=1, column=3, padx=8, pady=8
        )
        ttk.Checkbutton(frame_action, text="Dung macro cho O dat", variable=self.use_macro_var).grid(
            row=1, column=4, columnspan=2, padx=8, pady=8, sticky="w"
        )
        ttk.Label(frame_action, text="Step bat dau:").grid(row=2, column=0, padx=8, pady=6, sticky="w")
        ttk.Entry(frame_action, textvariable=self.macro_start_step_var, width=8).grid(
            row=2, column=1, padx=8, pady=6, sticky="w"
        )
        ttk.Button(frame_action, text="Tiep tuc tu step", command=self.run_macro_from_input_step).grid(
            row=2, column=2, padx=8, pady=6, sticky="w"
        )

        frame_macro = ttk.LabelFrame(self.tab_plant, text="Macro Steps (sua tung buoc)")
        frame_macro.pack(fill="both", expand=False, padx=10, pady=8)

        self.plant_macro_listbox = tk.Listbox(frame_macro, height=8)
        self.plant_macro_listbox.grid(row=0, column=0, rowspan=4, padx=(8, 0), pady=8, sticky="nsew")
        self.plant_macro_listbox.bind("<<ListboxSelect>>", self.on_macro_step_select)
        macro_scroll = ttk.Scrollbar(frame_macro, orient="vertical", command=self.plant_macro_listbox.yview)
        macro_scroll.grid(row=0, column=1, rowspan=4, padx=(0, 8), pady=8, sticky="ns")
        self.plant_macro_listbox.configure(yscrollcommand=macro_scroll.set)

        ttk.Label(frame_macro, text="Delay step moi (s):").grid(row=0, column=2, padx=8, pady=6, sticky="w")
        ttk.Entry(frame_macro, textvariable=self.macro_step_delay_var, width=10).grid(
            row=0, column=3, padx=8, pady=6, sticky="w"
        )
        ttk.Button(frame_macro, text="Load Steps", command=self.refresh_macro_steps_ui).grid(
            row=1, column=2, padx=8, pady=6, sticky="w"
        )
        ttk.Button(frame_macro, text="Delete Step", command=self.delete_selected_macro_step).grid(
            row=1, column=3, padx=8, pady=6, sticky="w"
        )
        ttk.Button(frame_macro, text="Replace Step (chuot)", command=self.replace_selected_macro_step).grid(
            row=2, column=2, padx=8, pady=6, sticky="w"
        )
        ttk.Button(frame_macro, text="Add Step After (chuot)", command=self.add_macro_step_after_selected).grid(
            row=2, column=3, padx=8, pady=6, sticky="w"
        )
        ttk.Label(frame_macro, text="Edit X:").grid(row=3, column=2, padx=8, pady=4, sticky="w")
        ttk.Entry(frame_macro, textvariable=self.edit_step_x_var, width=8).grid(
            row=3, column=2, padx=(58, 8), pady=4, sticky="w"
        )
        ttk.Label(frame_macro, text="Y:").grid(row=3, column=3, padx=8, pady=4, sticky="w")
        ttk.Entry(frame_macro, textvariable=self.edit_step_y_var, width=8).grid(
            row=3, column=3, padx=(24, 8), pady=4, sticky="w"
        )
        ttk.Label(frame_macro, text="T(s):").grid(row=4, column=2, padx=8, pady=4, sticky="w")
        ttk.Entry(frame_macro, textvariable=self.edit_step_t_var, width=8).grid(
            row=4, column=2, padx=(58, 8), pady=4, sticky="w"
        )
        ttk.Button(frame_macro, text="Apply Edit", command=self.apply_edit_selected_macro_step).grid(
            row=4, column=3, padx=8, pady=4, sticky="w"
        )
        ttk.Button(frame_macro, text="Them Step (next)", command=self.insert_next_step_from_inputs).grid(
            row=4, column=4, padx=8, pady=4, sticky="w"
        )
        ttk.Button(frame_macro, text="+2.5s", command=self.bump_edit_time_plus_2_5).grid(
            row=4, column=5, padx=8, pady=4, sticky="w"
        )
        ttk.Button(frame_macro, text="+1s", command=self.bump_edit_time_plus_1_0).grid(
            row=4, column=8, padx=8, pady=4, sticky="w"
        )
        ttk.Button(frame_macro, text="Toggle SHIFT step", command=self.toggle_shift_selected_macro_step).grid(
            row=4, column=6, padx=8, pady=4, sticky="w"
        )
        ttk.Entry(frame_macro, textvariable=self.edit_step_shift_var, width=12, state="readonly").grid(
            row=4, column=7, padx=8, pady=4, sticky="w"
        )
        ttk.Button(frame_macro, text="Test Click Step", command=self.test_click_selected_macro_step).grid(
            row=5, column=2, padx=8, pady=4, sticky="w"
        )
        ttk.Button(frame_macro, text="Lay X,Y (chuot hien tai)", command=self.probe_current_mouse_xy).grid(
            row=5, column=3, padx=8, pady=4, sticky="w"
        )
        ttk.Entry(frame_macro, textvariable=self.probe_xy_var, width=24, state="readonly").grid(
            row=5, column=4, padx=8, pady=4, sticky="w"
        )
        frame_macro.grid_columnconfigure(0, weight=1)

        frame_log = ttk.LabelFrame(self.tab_plant, text="Log")
        frame_log.pack(fill="both", expand=True, padx=10, pady=8)

        self.plant_log_text = tk.Text(frame_log, height=18, wrap="word")
        self.plant_log_text.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)

        scrollbar = ttk.Scrollbar(frame_log, orient="vertical", command=self.plant_log_text.yview)
        scrollbar.pack(side="right", fill="y", padx=(0, 8), pady=8)
        self.plant_log_text.configure(yscrollcommand=scrollbar.set)
        self.refresh_macro_steps_ui()

        # ----- Harvest tab (same controls as plant) -----
        harvest_top = ttk.LabelFrame(self.tab_harvest, text="Cai dat")
        harvest_top.pack(fill="x", padx=10, pady=8)
        ttk.Label(harvest_top, text="Window title:").grid(row=0, column=0, padx=6, pady=6, sticky="w")
        ttk.Entry(harvest_top, textvariable=self.window_title_var, width=34).grid(
            row=0, column=1, padx=6, pady=6, sticky="w"
        )
        ttk.Label(harvest_top, text="Delay lay vi tri (s):").grid(row=0, column=2, padx=6, pady=6, sticky="w")
        ttk.Entry(harvest_top, textvariable=self.pick_delay_var, width=10).grid(row=0, column=3, padx=6, pady=6)
        ttk.Label(harvest_top, text="Delay vong lap (s):").grid(row=0, column=4, padx=6, pady=6, sticky="w")
        ttk.Entry(harvest_top, textvariable=self.loop_delay_var, width=10).grid(row=0, column=5, padx=6, pady=6)
        ttk.Label(harvest_top, text="Grid step odat:").grid(row=0, column=6, padx=6, pady=6, sticky="w")
        ttk.Entry(harvest_top, textvariable=self.grid_step_var, width=8).grid(row=0, column=7, padx=6, pady=6)
        ttk.Checkbutton(harvest_top, text="Chi trong o nau", variable=self.only_brown_var).grid(
            row=1, column=0, columnspan=3, padx=6, pady=4, sticky="w"
        )
        ttk.Checkbutton(harvest_top, text="Khong chiem chuot (thu)", variable=self.no_mouse_var).grid(
            row=1, column=3, columnspan=3, padx=6, pady=4, sticky="w"
        )

        harvest_pick = ttk.LabelFrame(self.tab_harvest, text="Lay vi tri")
        harvest_pick.pack(fill="x", padx=10, pady=8)
        ttk.Button(harvest_pick, text="Lay vi tri Tui do", command=lambda: self.capture_point("tuido")).grid(
            row=0, column=0, padx=8, pady=8
        )
        ttk.Button(harvest_pick, text="Lay vi tri Hat giong", command=lambda: self.capture_point("seed")).grid(
            row=0, column=1, padx=8, pady=8
        )
        ttk.Button(harvest_pick, text="Lay vi tri Nut dat", command=lambda: self.capture_point("nutdat")).grid(
            row=0, column=2, padx=8, pady=8
        )
        ttk.Button(harvest_pick, text="Lay vi tri O dat giua", command=lambda: self.capture_point("odat_center")).grid(
            row=0, column=3, padx=8, pady=8
        )
        ttk.Button(harvest_pick, text="Lay vi tri 9 o dat mau", command=self.capture_odat_9_samples).grid(
            row=0, column=4, padx=8, pady=8
        )
        ttk.Button(harvest_pick, text="Lay 1 vi tri neo O dat", command=lambda: self.capture_point("odat_anchor")).grid(
            row=0, column=5, padx=8, pady=8
        )

        harvest_action = ttk.LabelFrame(self.tab_harvest, text="Dieu khien")
        harvest_action.pack(fill="x", padx=10, pady=8)
        ttk.Button(harvest_action, text="Save points", command=self._save_points).grid(row=0, column=0, padx=8, pady=8)
        ttk.Button(harvest_action, text="Reload points", command=self._load_points).grid(row=0, column=1, padx=8, pady=8)
        ttk.Button(harvest_action, text="Run 1 lan", command=self.run_once).grid(row=0, column=2, padx=8, pady=8)
        ttk.Button(harvest_action, text="Start loop", command=self.start_loop).grid(row=0, column=3, padx=8, pady=8)
        ttk.Button(harvest_action, text="Tiep tuc", command=self.resume_loop).grid(row=0, column=4, padx=8, pady=8)
        ttk.Button(harvest_action, text="Stop", command=self.stop_loop).grid(row=0, column=5, padx=8, pady=8)
        ttk.Button(harvest_action, text="Record Moi", command=self.start_macro_record).grid(row=1, column=0, padx=8, pady=8)
        ttk.Button(harvest_action, text="Record Tiep", command=self.start_macro_record_append).grid(
            row=1, column=1, padx=8, pady=8
        )
        ttk.Button(harvest_action, text="Stop Record", command=self.stop_macro_record).grid(row=1, column=2, padx=8, pady=8)
        ttk.Button(harvest_action, text="Run Macro 1 lan", command=self.run_macro_once).grid(
            row=1, column=3, padx=8, pady=8
        )
        ttk.Checkbutton(harvest_action, text="Dung macro cho O dat", variable=self.use_macro_var).grid(
            row=1, column=4, columnspan=2, padx=8, pady=8, sticky="w"
        )
        ttk.Label(harvest_action, text="Step bat dau:").grid(row=2, column=0, padx=8, pady=6, sticky="w")
        ttk.Entry(harvest_action, textvariable=self.macro_start_step_var, width=8).grid(
            row=2, column=1, padx=8, pady=6, sticky="w"
        )
        ttk.Button(harvest_action, text="Tiep tuc tu step", command=self.run_macro_from_input_step).grid(
            row=2, column=2, padx=8, pady=6, sticky="w"
        )

        harvest_macro = ttk.LabelFrame(self.tab_harvest, text="Macro Steps (sua tung buoc)")
        harvest_macro.pack(fill="both", expand=False, padx=10, pady=8)
        self.harvest_macro_listbox = tk.Listbox(harvest_macro, height=8)
        self.harvest_macro_listbox.grid(row=0, column=0, rowspan=4, padx=(8, 0), pady=8, sticky="nsew")
        self.harvest_macro_listbox.bind("<<ListboxSelect>>", self.on_macro_step_select)
        harvest_macro_scroll = ttk.Scrollbar(harvest_macro, orient="vertical", command=self.harvest_macro_listbox.yview)
        harvest_macro_scroll.grid(row=0, column=1, rowspan=4, padx=(0, 8), pady=8, sticky="ns")
        self.harvest_macro_listbox.configure(yscrollcommand=harvest_macro_scroll.set)

        ttk.Label(harvest_macro, text="Delay step moi (s):").grid(row=0, column=2, padx=8, pady=6, sticky="w")
        ttk.Entry(harvest_macro, textvariable=self.macro_step_delay_var, width=10).grid(
            row=0, column=3, padx=8, pady=6, sticky="w"
        )
        ttk.Button(harvest_macro, text="Load Steps", command=self.refresh_macro_steps_ui).grid(
            row=1, column=2, padx=8, pady=6, sticky="w"
        )
        ttk.Button(harvest_macro, text="Delete Step", command=self.delete_selected_macro_step).grid(
            row=1, column=3, padx=8, pady=6, sticky="w"
        )
        ttk.Button(harvest_macro, text="Replace Step (chuot)", command=self.replace_selected_macro_step).grid(
            row=2, column=2, padx=8, pady=6, sticky="w"
        )
        ttk.Button(harvest_macro, text="Add Step After (chuot)", command=self.add_macro_step_after_selected).grid(
            row=2, column=3, padx=8, pady=6, sticky="w"
        )
        ttk.Label(harvest_macro, text="Edit X:").grid(row=3, column=2, padx=8, pady=4, sticky="w")
        ttk.Entry(harvest_macro, textvariable=self.edit_step_x_var, width=8).grid(
            row=3, column=2, padx=(58, 8), pady=4, sticky="w"
        )
        ttk.Label(harvest_macro, text="Y:").grid(row=3, column=3, padx=8, pady=4, sticky="w")
        ttk.Entry(harvest_macro, textvariable=self.edit_step_y_var, width=8).grid(
            row=3, column=3, padx=(24, 8), pady=4, sticky="w"
        )
        ttk.Label(harvest_macro, text="T(s):").grid(row=4, column=2, padx=8, pady=4, sticky="w")
        ttk.Entry(harvest_macro, textvariable=self.edit_step_t_var, width=8).grid(
            row=4, column=2, padx=(58, 8), pady=4, sticky="w"
        )
        ttk.Button(harvest_macro, text="Apply Edit", command=self.apply_edit_selected_macro_step).grid(
            row=4, column=3, padx=8, pady=4, sticky="w"
        )
        ttk.Button(harvest_macro, text="Them Step (next)", command=self.insert_next_step_from_inputs).grid(
            row=4, column=4, padx=8, pady=4, sticky="w"
        )
        ttk.Button(harvest_macro, text="+2.5s", command=self.bump_edit_time_plus_2_5).grid(
            row=4, column=5, padx=8, pady=4, sticky="w"
        )
        ttk.Button(harvest_macro, text="+1s", command=self.bump_edit_time_plus_1_0).grid(
            row=4, column=8, padx=8, pady=4, sticky="w"
        )
        ttk.Button(harvest_macro, text="Toggle SHIFT step", command=self.toggle_shift_selected_macro_step).grid(
            row=4, column=6, padx=8, pady=4, sticky="w"
        )
        ttk.Entry(harvest_macro, textvariable=self.edit_step_shift_var, width=12, state="readonly").grid(
            row=4, column=7, padx=8, pady=4, sticky="w"
        )
        ttk.Button(harvest_macro, text="Test Click Step", command=self.test_click_selected_macro_step).grid(
            row=5, column=2, padx=8, pady=4, sticky="w"
        )
        ttk.Button(harvest_macro, text="Lay X,Y (chuot hien tai)", command=self.probe_current_mouse_xy).grid(
            row=5, column=3, padx=8, pady=4, sticky="w"
        )
        ttk.Entry(harvest_macro, textvariable=self.probe_xy_var, width=24, state="readonly").grid(
            row=5, column=4, padx=8, pady=4, sticky="w"
        )
        harvest_macro.grid_columnconfigure(0, weight=1)

        harvest_log_frame = ttk.LabelFrame(self.tab_harvest, text="Log")
        harvest_log_frame.pack(fill="both", expand=True, padx=10, pady=8)
        self.harvest_log_text = tk.Text(harvest_log_frame, height=16, wrap="word")
        self.harvest_log_text.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        harvest_scroll = ttk.Scrollbar(harvest_log_frame, orient="vertical", command=self.harvest_log_text.yview)
        harvest_scroll.pack(side="right", fill="y", padx=(0, 8), pady=8)
        self.harvest_log_text.configure(yscrollcommand=harvest_scroll.set)
        self.harvest_log("San sang tab Thu hoach.")

        # active widget refs (switch theo tab)
        self.macro_listbox = self.plant_macro_listbox
        self.log_text = self.plant_log_text

    def harvest_log(self, msg):
        t = time.strftime("%H:%M:%S")
        if hasattr(self, "harvest_log_text"):
            self.harvest_log_text.insert("end", f"[{t}] {msg}\n")
            self.harvest_log_text.see("end")
            self.root.update_idletasks()

    def _on_tab_changed(self, _event=None):
        tab_text = self.notebook.tab(self.notebook.select(), "text")
        if tab_text == "Thu hoach":
            self.macro_listbox = self.harvest_macro_listbox
            self.log_text = self.harvest_log_text
        else:
            self.macro_listbox = self.plant_macro_listbox
            self.log_text = self.plant_log_text
        self._load_points()
        self.refresh_macro_steps_ui()

    def _bind_hotkeys(self):
        # Ctrl + ` => chay Run 1 lan
        self.root.bind_all("<Control-grave>", self._on_hotkey_run_once)
        # Mot so layout ban phim phat sinh key nay.
        self.root.bind_all("<Control-asciitilde>", self._on_hotkey_run_once)
        # Macro hotkeys
        self.root.bind_all("<Control-Key-1>", self._on_hotkey_record_new)
        self.root.bind_all("<Control-Key-2>", self._on_hotkey_record_append)
        self.root.bind_all("<Control-Key-3>", self._on_hotkey_run_macro)

    def _on_hotkey_run_once(self, _event=None):
        self.log("Hotkey Ctrl+` => Run 1 lan")
        self.run_once()

    def _on_hotkey_record_new(self, _event=None):
        self.log("Hotkey Ctrl+1 => Record Moi")
        self.start_macro_record()

    def _on_hotkey_record_append(self, _event=None):
        self.log("Hotkey Ctrl+2 => Record Tiep")
        self.start_macro_record_append()

    def _on_hotkey_run_macro(self, _event=None):
        self.log("Hotkey Ctrl+3 => Run Macro 1 lan")
        self.run_macro_once()

    def log(self, msg):
        t = time.strftime("%H:%M:%S")
        self.log_text.insert("end", f"[{t}] {msg}\n")
        self.log_text.see("end")
        self.root.update_idletasks()

    def _find_hwnd(self):
        title_sub = self.window_title_var.get().strip().lower()
        if not title_sub:
            return None

        found = []

        def cb(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = (win32gui.GetWindowText(hwnd) or "").lower()
            if title_sub in title:
                found.append(hwnd)
            return True

        win32gui.EnumWindows(cb, None)
        return found[0] if found else None

    def _activate_game_window(self, hwnd):
        """Never steal focus: input goes through PostMessage only."""
        return True

    def _sleep_interruptible(self, seconds: float):
        end_time = time.time() + max(0.0, seconds)
        while time.time() < end_time:
            if self.stop_event.is_set():
                return False
            time.sleep(0.05)
        return True

    @staticmethod
    def _screen_to_client(hwnd, point):
        left, top, _, _ = win32gui.GetWindowRect(hwnd)
        return (point[0] - left - 8, point[1] - top - 30)

    @staticmethod
    def _client_to_screen(hwnd, point):
        left, top, _, _ = win32gui.GetWindowRect(hwnd)
        return (left + 8 + point[0], top + 30 + point[1])

    def _capture_game_frame(self, hwnd):
        """
        Capture khung game theo screen-grab (giong snipping tool), cat bo border/title,
        tra ve anh BGR theo he toa do client.
        """
        try:
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            x1 = left + 8
            y1 = top + 30
            x2 = right - 8
            y2 = bottom - 8
            if x2 <= x1 or y2 <= y1:
                return None
            pil_img = ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True)
            return cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
        except Exception:
            return None

    def capture_point(self, key):
        def worker():
            hwnd = self._find_hwnd()
            if hwnd is None:
                self.log("Khong tim thay window game.")
                return
            try:
                delay = float(self.pick_delay_var.get().strip())
            except ValueError:
                delay = 3.0
            self.log(f"Chuan bi lay '{key}' sau {delay:.1f}s. Dua chuot vao dung vi tri...")
            time.sleep(delay)
            pos = pyautogui.position()
            p_client = self._screen_to_client(hwnd, (pos.x, pos.y))
            self.points[key] = [int(p_client[0]), int(p_client[1])]
            self.log(f"Da lay '{key}': client={tuple(self.points[key])}, screen=({pos.x}, {pos.y})")
            self._save_points(show_msg=False)

            # Sau khi lay vi tri hat giong, in chan doan scan lua/lua2 de tune tolerance.
            if key == "seed":
                self.log(
                    f"[Seed Runtime] Cho {SEED_RUNTIME_CAPTURE_DELAY_SECONDS:.1f}s de ban dua chuot ra khoi icon hat giong..."
                )
                time.sleep(SEED_RUNTIME_CAPTURE_DELAY_SECONDS)
                self._capture_runtime_seed_template(hwnd, tuple(self.points[key]))
                self._diagnose_seed_templates(hwnd)

        threading.Thread(target=worker, daemon=True).start()

    def _capture_runtime_seed_template(self, hwnd, point_client, half_size=40):
        """
        Cat template seed tu vi tri vua pick de tang kha nang match dung UI hien tai.
        """
        try:
            seed_screen = self._client_to_screen(hwnd, point_client)
            x1 = max(0, int(seed_screen[0] - half_size))
            y1 = max(0, int(seed_screen[1] - half_size))
            w = int(half_size * 2)
            h = int(half_size * 2)
            crop = self._capture_screen_region_bgr(x1, y1, w, h)
        except Exception as ex:
            self.log(f"[Seed Runtime] Khong chup duoc screen region de tao template: {ex}")
            return

        if crop is None or crop.size == 0 or crop.shape[0] < 20 or crop.shape[1] < 20:
            self.log("[Seed Runtime] Vung cat qua nho/rong, bo qua tao template.")
            return
        out_path = IMG_DIR / SEED_RUNTIME_TEMPLATE
        try:
            cv2.imwrite(str(out_path), crop)
            self.log(f"[Seed Runtime] Da tao template runtime: {out_path.name} ({crop.shape[1]}x{crop.shape[0]})")
            std = self._get_template_stddev(SEED_RUNTIME_TEMPLATE)
            mn, mx = float(crop.min()), float(crop.max())
            self.log(f"[Seed Runtime] Do bien thien mau (stddev)={std:.2f}, min={mn:.1f}, max={mx:.1f}")
            self._ocr_runtime_seed_template()
            if std < SEED_TEMPLATE_MIN_STDDEV:
                self.log(
                    "[Seed Runtime] Template qua phang/de nhieu nen de match ao. Se uu tien click theo toa do seed."
                )
        except Exception as ex:
            self.log(f"[Seed Runtime] Loi khi luu template runtime: {ex}")

    def _capture_screen_region_bgr(self, x, y, w, h):
        """
        Thu nhieu backend chup man hinh de tranh game overlay tra anh mot mau.
        """
        # Backend 1: pyautogui
        try:
            pil_img = pyautogui.screenshot(region=(x, y, w, h))
            img = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
            if img is not None and img.size > 0 and float(img.std()) > 1.0:
                return img
        except Exception:
            pass

        # Backend 2: PIL ImageGrab (co all_screens)
        try:
            pil_img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
            img = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
            if img is not None and img.size > 0:
                return img
        except Exception:
            pass

        return None

    def _ocr_runtime_seed_template(self):
        if pytesseract is None:
            self.log("[Seed Runtime OCR] pytesseract chua san sang, bo qua OCR.")
            return
        img_path = IMG_DIR / SEED_RUNTIME_TEMPLATE
        img = cv2.imread(str(img_path))
        if img is None:
            return
        try:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            text = pytesseract.image_to_string(gray, config="--psm 7").strip()
            self.log(f"[Seed Runtime OCR] '{text}'")
        except Exception as ex:
            self.log(f"[Seed Runtime OCR] Loi OCR: {ex}")

    def _get_template_stddev(self, image_name: str):
        img_path = IMG_DIR / image_name
        img = cv2.imread(str(img_path))
        if img is None:
            return 0.0
        try:
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            return float(gray.std())
        except Exception:
            return 0.0

    def _save_points(self, show_msg=True):
        points_file = self._current_points_file()
        points_file.parent.mkdir(parents=True, exist_ok=True)
        with points_file.open("w", encoding="utf-8") as f:
            json.dump(self.points, f, ensure_ascii=True, indent=2)
        self.log(f"Da save points -> {points_file}")
        if show_msg:
            messagebox.showinfo("Save", "Da luu vi tri click.")

    def _save_macro(self):
        macro_file = self._current_macro_file()
        macro_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {"events": self.recorded_events}
        with macro_file.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=True, indent=2)
        self.log(f"Da save macro -> {macro_file}")
        self.refresh_macro_steps_ui()

    def _load_macro(self):
        macro_file = self._current_macro_file()
        if not macro_file.exists():
            return []
        try:
            with macro_file.open("r", encoding="utf-8") as f:
                data = json.load(f)
            events = data.get("events", [])
            norm = []
            for e in events:
                norm.append(
                    {
                        "t": float(e.get("t", 0.0)),
                        "x": int(e.get("x", 0)),
                        "y": int(e.get("y", 0)),
                        "shift": bool(e.get("shift", False)),
                    }
                )
            return norm
        except Exception:
            return []

    def _normalize_macro_events(self, events):
        if not events:
            return []
        norm = []
        current_t = 0.0
        last_src_t = float(events[0].get("t", 0.0))
        for idx, e in enumerate(events):
            src_t = float(e.get("t", 0.0))
            if idx == 0:
                current_t = 0.0
            else:
                dt = max(0.05, src_t - last_src_t)
                current_t += dt
            norm.append(
                {
                    "t": round(current_t, 3),
                    "x": int(e.get("x", 0)),
                    "y": int(e.get("y", 0)),
                    "shift": bool(e.get("shift", False)),
                }
            )
            last_src_t = src_t
        return norm

    def refresh_macro_steps_ui(self, selected_idx=None):
        if not hasattr(self, "macro_listbox"):
            return
        if selected_idx is None:
            current_sel = self.macro_listbox.curselection()
            if current_sel:
                selected_idx = int(current_sel[0])
        events = self._load_macro()
        self.macro_listbox.delete(0, tk.END)
        for idx, e in enumerate(events, start=1):
            shift_tag = " [SHIFT]" if bool(e.get("shift", False)) else ""
            self.macro_listbox.insert(
                tk.END, f"{idx:02d}. t={e['t']:.3f}s | x={e['x']} y={e['y']}{shift_tag}"
            )
        if events:
            if selected_idx is None:
                selected_idx = 0
            selected_idx = max(0, min(int(selected_idx), len(events) - 1))
            self.macro_listbox.selection_clear(0, tk.END)
            self.macro_listbox.selection_set(selected_idx)
            self.macro_listbox.activate(selected_idx)
            self.on_macro_step_select()

    def _selected_macro_index(self):
        if not hasattr(self, "macro_listbox"):
            return None
        sel = self.macro_listbox.curselection()
        if not sel:
            return None
        return int(sel[0])

    def on_macro_step_select(self, _event=None):
        idx = self._selected_macro_index()
        events = self._load_macro()
        if idx is None or idx >= len(events):
            return
        e = events[idx]
        self.edit_step_x_var.set(str(int(e["x"])))
        self.edit_step_y_var.set(str(int(e["y"])))
        self.edit_step_t_var.set(f"{float(e['t']):.3f}")
        self.edit_step_shift_var.set("SHIFT: ON" if bool(e.get("shift", False)) else "SHIFT: OFF")

    def _capture_current_mouse_client(self):
        hwnd = self._find_hwnd()
        if hwnd is None:
            self.log("Khong tim thay window game.")
            return None
        pos = pyautogui.position()
        p_client = self._screen_to_client(hwnd, (pos.x, pos.y))
        return {"x": int(p_client[0]), "y": int(p_client[1])}

    def delete_selected_macro_step(self):
        events = self._load_macro()
        idx = self._selected_macro_index()
        if idx is None or idx >= len(events):
            self.log("Chon 1 step truoc khi xoa.")
            return
        removed = events.pop(idx)
        events = self._normalize_macro_events(events)
        self.recorded_events = events
        self._save_macro()
        self.log(f"Da xoa step #{idx + 1}: x={removed['x']} y={removed['y']}")

    def replace_selected_macro_step(self):
        events = self._load_macro()
        idx = self._selected_macro_index()
        if idx is None or idx >= len(events):
            self.log("Chon 1 step truoc khi replace.")
            return
        try:
            delay = float(self.pick_delay_var.get().strip())
        except ValueError:
            delay = 2.0
        delay = max(0.3, delay)
        self.log(
            f"Replace step #{idx + 1}: ban co {delay:.1f}s de re chuot den vi tri moi..."
        )

        def worker():
            time.sleep(delay)
            p = self._capture_current_mouse_client()
            if p is None:
                return
            latest = self._load_macro()
            if idx >= len(latest):
                self.log("Step da thay doi, vui long Load Steps va thu lai.")
                return
            latest[idx]["x"] = p["x"]
            latest[idx]["y"] = p["y"]
            latest[idx]["shift"] = bool(latest[idx].get("shift", False))
            self.recorded_events = latest
            self._save_macro()
            self.log(f"Da replace step #{idx + 1} -> x={p['x']} y={p['y']}")

        threading.Thread(target=worker, daemon=True).start()

    def add_macro_step_after_selected(self):
        events = self._load_macro()
        try:
            dt = float(self.macro_step_delay_var.get().strip())
        except ValueError:
            dt = 0.30
        dt = max(0.05, dt)
        try:
            delay = float(self.pick_delay_var.get().strip())
        except ValueError:
            delay = 2.0
        delay = max(0.3, delay)

        idx = self._selected_macro_index()
        label_idx = (idx + 2) if (idx is not None and idx < len(events)) else (len(events) + 1)
        self.log(f"Add step #{label_idx}: ban co {delay:.1f}s de re chuot den vi tri moi...")

        def worker():
            time.sleep(delay)
            p = self._capture_current_mouse_client()
            if p is None:
                return
            latest = self._load_macro()
            if idx is None or idx >= len(latest):
                t_new = (latest[-1]["t"] + dt) if latest else 0.0
                latest.append({"t": round(t_new, 3), "x": p["x"], "y": p["y"], "shift": False})
                insert_idx = len(latest)
            else:
                t_new = latest[idx]["t"] + dt
                latest.insert(idx + 1, {"t": round(t_new, 3), "x": p["x"], "y": p["y"], "shift": False})
                insert_idx = idx + 2
            latest = self._normalize_macro_events(latest)
            self.recorded_events = latest
            self._save_macro()
            self.log(f"Da them step sau vi tri chon -> step #{insert_idx}, x={p['x']} y={p['y']}")

        threading.Thread(target=worker, daemon=True).start()

    def apply_edit_selected_macro_step(self):
        events = self._load_macro()
        idx = self._selected_macro_index()
        if idx is None or idx >= len(events):
            self.log("Chon 1 step truoc khi edit.")
            return
        try:
            x = int(float(self.edit_step_x_var.get().strip()))
            y = int(float(self.edit_step_y_var.get().strip()))
            t = float(self.edit_step_t_var.get().strip())
        except ValueError:
            self.log("Gia tri edit khong hop le (x/y/t).")
            return
        events[idx]["x"] = x
        events[idx]["y"] = y
        events[idx]["t"] = round(max(0.0, t), 3)
        events[idx]["shift"] = bool(events[idx].get("shift", False))
        events = self._normalize_macro_events(events)
        self.recorded_events = events
        self._save_macro()
        self.log(f"Da sua step #{idx + 1} -> t={events[idx]['t']:.3f}, x={x}, y={y}")
        if hasattr(self, "macro_listbox"):
            self.macro_listbox.selection_clear(0, tk.END)
            self.macro_listbox.selection_set(idx)
        self.on_macro_step_select()

    def insert_next_step_from_inputs(self):
        events = self._load_macro()
        idx = self._selected_macro_index()
        if idx is None or idx >= len(events):
            self.log("Chon 1 step truoc khi them step tiep theo.")
            return
        try:
            x = int(float(self.edit_step_x_var.get().strip()))
            y = int(float(self.edit_step_y_var.get().strip()))
            t = float(self.edit_step_t_var.get().strip())
        except ValueError:
            self.log("Gia tri edit khong hop le (x/y/t).")
            return

        insert_at = idx + 1
        events.insert(insert_at, {"t": round(max(0.0, t), 3), "x": x, "y": y, "shift": False})
        events = self._normalize_macro_events(events)
        self.recorded_events = events
        self._save_macro()
        self.log(f"Da them step #{insert_at + 1} -> t={events[insert_at]['t']:.3f}, x={x}, y={y}")
        self.refresh_macro_steps_ui(selected_idx=insert_at)

    def bump_edit_time_plus_2_5(self):
        idx = self._selected_macro_index()
        events = self._load_macro()
        if idx is None or idx >= len(events):
            self.log("Chon 1 step truoc khi +2.5s.")
            return
        base_t = float(events[idx]["t"])
        new_t = base_t + 2.5
        self.edit_step_t_var.set(f"{new_t:.3f}")
        self.log(f"T(s) da duoc +2.5s: {base_t:.3f} -> {new_t:.3f}")

    def bump_edit_time_plus_1_0(self):
        idx = self._selected_macro_index()
        events = self._load_macro()
        if idx is None or idx >= len(events):
            self.log("Chon 1 step truoc khi +1s.")
            return
        base_t = float(events[idx]["t"])
        new_t = base_t + 1.0
        self.edit_step_t_var.set(f"{new_t:.3f}")
        self.log(f"T(s) da duoc +1s: {base_t:.3f} -> {new_t:.3f}")

    def toggle_shift_selected_macro_step(self):
        events = self._load_macro()
        idx = self._selected_macro_index()
        if idx is None or idx >= len(events):
            self.log("Chon 1 step truoc khi toggle SHIFT.")
            return
        cur = bool(events[idx].get("shift", False))
        events[idx]["shift"] = not cur
        self.recorded_events = events
        self._save_macro()
        state = "ON" if events[idx]["shift"] else "OFF"
        self.log(f"Step #{idx + 1}: SHIFT -> {state}")
        self.refresh_macro_steps_ui(selected_idx=idx)

    def test_click_selected_macro_step(self):
        idx = self._selected_macro_index()
        events = self._load_macro()
        if idx is None or idx >= len(events):
            self.log("Chon 1 step truoc khi test click.")
            return

        def worker():
            hwnd = self._find_hwnd()
            if hwnd is None:
                self.log("Khong tim thay window game.")
                return
            self._activate_game_window(hwnd)
            e = events[idx]
            screen_p = self._client_to_screen(hwnd, (int(e["x"]), int(e["y"])))
            self._click_client_point(hwnd, (int(e["x"]), int(e["y"])), do_move=False)
            self.log(f"[Test Step] #{idx + 1} -> screen={screen_p}, client=({e['x']},{e['y']})")

        threading.Thread(target=worker, daemon=True).start()

    def probe_current_mouse_xy(self):
        self.log(f"[Probe XY] Cho {PROBE_XY_DELAY_SECONDS:.1f}s de ban re chuot den vi tri can lay...")

        def worker():
            time.sleep(PROBE_XY_DELAY_SECONDS)
            hwnd = self._find_hwnd()
            if hwnd is None:
                self.log("Khong tim thay window game.")
                return
            pos = pyautogui.position()
            p_client = self._screen_to_client(hwnd, (pos.x, pos.y))
            self.probe_xy_var.set(f"x={int(p_client[0])}, y={int(p_client[1])}")
            self.log(f"[Probe XY] client=({int(p_client[0])},{int(p_client[1])}) screen=({pos.x},{pos.y})")

        threading.Thread(target=worker, daemon=True).start()

    def start_macro_record(self):
        if self.recording:
            self.log("Dang record macro roi.")
            return
        hwnd = self._find_hwnd()
        if hwnd is None:
            self.log("Khong tim thay window game de record.")
            return
        self.recording = True
        self.recorded_events = []
        self.record_append_mode = False
        self.log("Bat dau record macro. Click trong cua so game, bam 'Stop Record' khi xong.")

        def worker():
            start = time.time()
            prev_down = False
            while self.recording:
                down = (win32api.GetAsyncKeyState(win32con.VK_LBUTTON) & 0x8000) != 0
                if down and not prev_down:
                    pos = pyautogui.position()
                    p_client = self._screen_to_client(hwnd, (pos.x, pos.y))
                    shift_now = (win32api.GetAsyncKeyState(win32con.VK_SHIFT) & 0x8000) != 0
                    self.recorded_events.append(
                        {
                            "t": round(time.time() - start, 3),
                            "x": int(p_client[0]),
                            "y": int(p_client[1]),
                            "shift": shift_now,
                        }
                    )
                    self.log(
                        f"[Record] #{len(self.recorded_events)} t={self.recorded_events[-1]['t']:.3f}s client={p_client} shift={shift_now}"
                    )
                prev_down = down
                time.sleep(0.01)

        threading.Thread(target=worker, daemon=True).start()

    def start_macro_record_append(self):
        if self.recording:
            self.log("Dang record macro roi.")
            return
        hwnd = self._find_hwnd()
        if hwnd is None:
            self.log("Khong tim thay window game de record.")
            return
        old_events = self._load_macro()
        self.recording = True
        self.recorded_events = []
        self.record_append_mode = True
        self.log(
            f"Bat dau record tiep macro (dang co {len(old_events)} click). Bam 'Stop Record' khi xong."
        )

        def worker():
            start = time.time()
            prev_down = False
            while self.recording:
                down = (win32api.GetAsyncKeyState(win32con.VK_LBUTTON) & 0x8000) != 0
                if down and not prev_down:
                    pos = pyautogui.position()
                    p_client = self._screen_to_client(hwnd, (pos.x, pos.y))
                    shift_now = (win32api.GetAsyncKeyState(win32con.VK_SHIFT) & 0x8000) != 0
                    self.recorded_events.append(
                        {
                            "t": round(time.time() - start, 3),
                            "x": int(p_client[0]),
                            "y": int(p_client[1]),
                            "shift": shift_now,
                        }
                    )
                    self.log(
                        f"[Record+Append] #{len(self.recorded_events)} t={self.recorded_events[-1]['t']:.3f}s client={p_client} shift={shift_now}"
                    )
                prev_down = down
                time.sleep(0.01)

        threading.Thread(target=worker, daemon=True).start()

    def stop_macro_record(self):
        if not self.recording:
            self.log("Chua dang record.")
            return
        self.recording = False
        if self.record_append_mode:
            old_events = self._load_macro()
            base_t = old_events[-1]["t"] + 0.15 if old_events else 0.0
            merged = list(old_events)
            for e in self.recorded_events:
                merged.append(
                    {
                        "t": round(base_t + e["t"], 3),
                        "x": e["x"],
                        "y": e["y"],
                        "shift": bool(e.get("shift", False)),
                    }
                )
            self.recorded_events = merged
            self.record_append_mode = False
            self._save_macro()
            self.log(f"Dung record tiep. Tong so click macro: {len(self.recorded_events)}")
        else:
            self._save_macro()
            self.log(f"Dung record moi. Tong so click: {len(self.recorded_events)}")

    def _play_macro(self, hwnd, start_step=1):
        events = self._load_macro()
        if not events:
            self.log("Chua co macro. Bam Record Macro truoc.")
            return False
        start_idx = max(1, int(start_step)) - 1
        if start_idx >= len(events):
            self.log(f"Step bat dau {start_step} vuot qua tong step {len(events)}.")
            return False

        sub_events = events[start_idx:]
        base_t = sub_events[0]["t"]
        normalized = [{"t": round(e["t"] - base_t, 3), "x": e["x"], "y": e["y"]} for e in sub_events]
        self.log(f"Play macro tu step {start_idx + 1}/{len(events)} ({len(normalized)} click)...")
        t0 = time.time()
        report_rows = []
        try:
            for local_idx, e in enumerate(normalized, start=1):
                real_idx = start_idx + local_idx
                if self.stop_event.is_set():
                    self.log("Da nhan Stop khi dang play macro.")
                    return False
                wait_s = e["t"] - (time.time() - t0)
                if wait_s > 0 and not self._sleep_interruptible(wait_s):
                    return False
                screen_p = self._client_to_screen(hwnd, (e["x"], e["y"]))
                actual = screen_p
                dx = 0
                dy = 0
                same = True
                self._macro_shift_active = bool(e.get("shift", False))
                self._click_client_point(hwnd, (int(e["x"]), int(e["y"])), do_move=False)
                self._macro_shift_active = False
                tag = "GIONG" if same else "LECH"
                shift_tag = " +SHIFT" if bool(e.get("shift", False)) else ""
                self.log(
                    f"[Macro] Click {real_idx}/{len(events)}{shift_tag} -> target={screen_p} (PostMessage, cursor untouched) [{tag}]"
                )
                report_rows.append(
                    {
                        "step": real_idx,
                        "target_screen": [int(screen_p[0]), int(screen_p[1])],
                        "actual_screen": [int(actual[0]), int(actual[1])],
                        "delta": [dx, dy],
                        "shift": bool(e.get("shift", False)),
                        "status": tag,
                    }
                )
            self._save_macro_run_report(report_rows)
            return True
        finally:
            self._release_shift_if_latched()

    def _save_macro_run_report(self, rows):
        report_file = self._current_report_file()
        report_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "same_tolerance_px": MACRO_SAME_TOLERANCE_PX,
            "rows": rows,
        }
        with report_file.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=True, indent=2)
        same_count = sum(1 for r in rows if r["status"] == "GIONG")
        self.log(
            f"[Macro Report] GIONG={same_count}/{len(rows)} | file={report_file}"
        )

    def run_macro_once(self):
        def worker():
            hwnd = self._find_hwnd()
            if hwnd is None:
                self.log("Khong tim thay window game.")
                return
            self.stop_event.clear()
            self._activate_game_window(hwnd)
            self._play_macro(hwnd, start_step=1)

        threading.Thread(target=worker, daemon=True).start()

    def run_macro_from_input_step(self):
        try:
            start_step = int(float(self.macro_start_step_var.get().strip()))
        except ValueError:
            self.log("Step bat dau khong hop le.")
            return
        start_step = max(1, start_step)

        def worker():
            hwnd = self._find_hwnd()
            if hwnd is None:
                self.log("Khong tim thay window game.")
                return
            self.stop_event.clear()
            self._activate_game_window(hwnd)
            self._play_macro(hwnd, start_step=start_step)

        threading.Thread(target=worker, daemon=True).start()

    def _load_points(self):
        points_file = self._current_points_file()
        if points_file.exists():
            with points_file.open("r", encoding="utf-8") as f:
                self.points = json.load(f)
            # Tuong thich du lieu cu: "odat" -> "odat_center"
            if "odat_center" not in self.points and "odat" in self.points:
                self.points["odat_center"] = self.points["odat"]
            self.log(f"Da load points ({len(self.points)} keys) <- {points_file.name}")
        else:
            self.points = {}
            self.log("Chua co file points, hay bam cac nut 'Lay vi tri'.")

    def _post_key(self, hwnd, key):
        """Send a keystroke via PostMessage so the physical keyboard is untouched."""
        vk = ord(key.upper()) if isinstance(key, str) else int(key)
        scan = win32api.MapVirtualKey(vk, 0)
        down = 1 | (scan << 16)
        win32gui.PostMessage(hwnd, win32con.WM_KEYDOWN, vk, down)
        time.sleep(0.03)
        win32gui.PostMessage(hwnd, win32con.WM_KEYUP, vk, down | (1 << 30) | (1 << 31))

    def _click_key(self, hwnd, key, label):
        p = self.points.get(key)
        if not p:
            self.log(f"Thieu vi tri '{key}'")
            return False
        screen_p = self._client_to_screen(hwnd, (int(p[0]), int(p[1])))
        try:
            if not self._click_client_point(hwnd, (int(p[0]), int(p[1])), do_move=True):
                return False
            self.log(f"Click {label} -> {screen_p} (PostMessage)")
        except Exception as ex:
            self.log(f"Click {label} loi: {ex}")
            return False
        return True

    def _click_client_point(self, hwnd, point_client, do_move=False):
        x, y = int(point_client[0]), int(point_client[1])
        # PostMessage only. The physical cursor and keyboard focus are never
        # touched, so the user can keep using the machine while this runs.
        lparam = win32api.MAKELONG(x, y)
        win32gui.PostMessage(hwnd, win32con.WM_MOUSEMOVE, 0, lparam)
        time.sleep(0.02)
        win32gui.PostMessage(hwnd, win32con.WM_LBUTTONDOWN, win32con.MK_LBUTTON, lparam)
        time.sleep(0.02)
        win32gui.PostMessage(hwnd, win32con.WM_LBUTTONUP, 0, lparam)
        return True

    def _release_shift_if_latched(self):
        # SHIFT is delivered through PostMessage only, so nothing is latched
        # on the real keyboard. Kept for call-site compatibility.
        self.shift_latched = False

    def _is_unplanted_brown(self, hwnd, point_client, patch=26):
        """
        Kiem tra mau nau quanh 1 o dat.
        True = o co xu huong la dat nau/chua trong.
        """
        frame = self._capture_game_frame(hwnd)
        if frame is None:
            frame = captureWindow(hwnd)
        if frame is None:
            return False, 0.0

        h, w = frame.shape[:2]
        x, y = int(point_client[0]), int(point_client[1])
        x1, x2 = max(0, x - patch), min(w, x + patch)
        y1, y2 = max(0, y - patch), min(h, y + patch)
        if x2 - x1 < 10 or y2 - y1 < 10:
            return False, 0.0

        roi = frame[y1:y2, x1:x2]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        # Nguong mau dat nau (co the tune theo game)
        lower = np.array([6, 25, 20], dtype=np.uint8)
        upper = np.array([42, 255, 225], dtype=np.uint8)
        mask = cv2.inRange(hsv, lower, upper)
        ratio = float(np.count_nonzero(mask)) / float(mask.size)
        return ratio >= UNPLANTED_BROWN_MIN_RATIO, ratio

    def _build_odat_grid(self):
        center = self.points.get("odat_center")
        if not center:
            return None
        try:
            step = int(float(self.grid_step_var.get().strip()))
        except ValueError:
            step = 30
        cx, cy = int(center[0]), int(center[1])

        # Click o giua truoc, sau do 8 o xung quanh.
        return [
            (cx, cy),
            (cx - step, cy - step),
            (cx, cy - step),
            (cx + step, cy - step),
            (cx - step, cy),
            (cx + step, cy),
            (cx - step, cy + step),
            (cx, cy + step),
            (cx + step, cy + step),
        ]

    def _get_odat_center_from_9(self, points_9):
        if not isinstance(points_9, list) or len(points_9) != 9:
            return None
        xs = [int(p[0]) for p in points_9]
        ys = [int(p[1]) for p in points_9]
        return (int(round(sum(xs) / 9.0)), int(round(sum(ys) / 9.0)))

    def _find_template(self, hwnd, image_name: str, tolerance: float = 0.76):
        img_path = IMG_DIR / image_name
        needle = cv2.imread(str(img_path))
        if needle is None:
            return (0, 0)
        screenshot = self._capture_game_frame(hwnd)
        if screenshot is None:
            screenshot = captureWindow(hwnd)
        if screenshot is None:
            return (0, 0)
        p = findImgPoint(needle, screenshot, tolerance=tolerance)
        if p != (0, 0):
            return p
        p = findImgPointMultiScale(
            needle,
            screenshot,
            scales=[0.75, 0.85, 1.0, 1.15, 1.3],
            tolerance=max(0.58, tolerance - 0.12),
        )
        return p

    def _template_best_score(self, screenshot, image_name: str):
        img_path = IMG_DIR / image_name
        needle = cv2.imread(str(img_path))
        if needle is None or screenshot is None:
            return 0.0
        try:
            g_need = cv2.cvtColor(needle, cv2.COLOR_BGR2GRAY)
            g_shot = cv2.cvtColor(screenshot, cv2.COLOR_BGR2GRAY)
            if g_need.shape[0] > g_shot.shape[0] or g_need.shape[1] > g_shot.shape[1]:
                return 0.0
            res = cv2.matchTemplate(g_shot, g_need, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, _ = cv2.minMaxLoc(res)
            return float(max_val)
        except Exception:
            return 0.0

    def _wait_for_any_template(self, hwnd, image_names, timeout: float, tolerance: float):
        start = time.time()
        best_scores = {name: 0.0 for name in image_names}
        while time.time() - start <= timeout:
            if self.stop_event.is_set():
                return None
            screenshot = self._capture_game_frame(hwnd)
            if screenshot is None:
                screenshot = captureWindow(hwnd)
            if screenshot is None:
                if not self._sleep_interruptible(0.12):
                    return None
                continue
            for name in image_names:
                best_scores[name] = max(best_scores[name], self._template_best_score(screenshot, name))
                p = self._find_template(hwnd, name, tolerance=tolerance)
                if p != (0, 0):
                    return name
            if not self._sleep_interruptible(0.12):
                return None
        score_text = ", ".join(f"{k}:{v:.3f}" for k, v in best_scores.items())
        self.log(f"Fail any-template [{score_text}] tol={tolerance:.2f}")
        return None

    def _find_template_on_screenshot(self, screenshot, image_name: str, tolerance: float):
        """
        Match nhanh tren 1 screenshot da chup (khong capture lai), de chan doan realtime.
        """
        img_path = IMG_DIR / image_name
        needle = cv2.imread(str(img_path))
        if needle is None or screenshot is None:
            return (0, 0), 0.0
        try:
            g_need = cv2.cvtColor(needle, cv2.COLOR_BGR2GRAY)
            g_shot = cv2.cvtColor(screenshot, cv2.COLOR_BGR2GRAY)
            h, w = g_need.shape[:2]
            if h > g_shot.shape[0] or w > g_shot.shape[1]:
                return (0, 0), 0.0
            res = cv2.matchTemplate(g_shot, g_need, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if max_val >= tolerance:
                center = (int(max_loc[0] + w / 2), int(max_loc[1] + h / 2))
                return center, float(max_val)
            return (0, 0), float(max_val)
        except Exception:
            return (0, 0), 0.0

    def _find_seed_runtime_near_seed(self, screenshot, tolerance: float, margin: int = 220):
        """
        Tranh match ao tren toan man hinh: seed_runtime chi tim quanh vi tri seed da luu.
        """
        seed_point = self.points.get("seed")
        if screenshot is None or not seed_point:
            return (0, 0), 0.0
        if self._get_template_stddev(SEED_RUNTIME_TEMPLATE) < SEED_TEMPLATE_MIN_STDDEV:
            return (0, 0), 0.0

        h, w = screenshot.shape[:2]
        sx, sy = int(seed_point[0]), int(seed_point[1])
        x1, x2 = max(0, sx - margin), min(w, sx + margin)
        y1, y2 = max(0, sy - margin), min(h, sy + margin)
        if x2 - x1 < 30 or y2 - y1 < 30:
            return (0, 0), 0.0

        roi = screenshot[y1:y2, x1:x2]
        point_roi, score = self._find_template_on_screenshot(roi, SEED_RUNTIME_TEMPLATE, tolerance=tolerance)
        if point_roi == (0, 0):
            return (0, 0), score
        point_global = (point_roi[0] + x1, point_roi[1] + y1)
        dx = point_global[0] - sx
        dy = point_global[1] - sy
        if abs(dx) > SEED_RUNTIME_MAX_OFFSET_PX or abs(dy) > SEED_RUNTIME_MAX_OFFSET_PX:
            # Match ao (thuong nhay ve goc ROI), bo qua de tranh click sai.
            return (0, 0), score
        return point_global, score

    def _find_any_template(self, hwnd, image_names, tolerance: float):
        for name in image_names:
            if self._find_template(hwnd, name, tolerance=tolerance) != (0, 0):
                return name
        return None

    def _find_any_template_point(self, hwnd, image_names, tolerance: float):
        for name in image_names:
            point = self._find_template(hwnd, name, tolerance=tolerance)
            if point != (0, 0):
                return name, point
        return None, (0, 0)

    def _log_template_scores(self, hwnd, image_names, prefix):
        screenshot = self._capture_game_frame(hwnd)
        if screenshot is None:
            screenshot = captureWindow(hwnd)
        if screenshot is None:
            self.log(f"{prefix} - khong chup duoc man hinh game.")
            return
        scores = []
        for name in image_names:
            score = self._template_best_score(screenshot, name)
            scores.append(f"{name}:{score:.3f}")
        self.log(f"{prefix} scores => " + ", ".join(scores))

    def _diagnose_seed_templates(self, hwnd):
        candidates = (SEED_RUNTIME_TEMPLATE, "lua.png", "lua2.png")
        self.log("[Seed Diagnose] Bat dau chan doan scan lua/lua2...")
        screenshot = self._capture_game_frame(hwnd)
        if screenshot is None:
            screenshot = captureWindow(hwnd)
        if screenshot is None:
            self.log("[Seed Diagnose] Khong chup duoc screenshot game.")
            return

        baseline_scores = {}
        for name in candidates:
            if name == SEED_RUNTIME_TEMPLATE:
                _, score = self._find_seed_runtime_near_seed(screenshot, tolerance=0.0)
            else:
                _, score = self._find_template_on_screenshot(screenshot, name, tolerance=0.0)
            baseline_scores[name] = score
        self.log("[Seed Diagnose] Max score: " + ", ".join(f"{k}:{v:.3f}" for k, v in baseline_scores.items()))
        if "seed" in self.points:
            self.log(
                f"[Seed Diagnose] Seed anchor={tuple(self.points['seed'])}, max_offset={SEED_RUNTIME_MAX_OFFSET_PX}px"
            )

        tolerances = [0.75, 0.70, 0.65, 0.60, 0.55, 0.50, 0.45, 0.40]
        for tol in tolerances:
            for name in candidates:
                if name == SEED_RUNTIME_TEMPLATE:
                    point, score = self._find_seed_runtime_near_seed(screenshot, tolerance=tol)
                else:
                    point, score = self._find_template_on_screenshot(screenshot, name, tolerance=tol)
                if point != (0, 0):
                    screen_p = self._client_to_screen(hwnd, point)
                    self.log(
                        f"[Seed Diagnose] MATCH tol={tol:.2f} -> {name}, score={score:.3f}, client={point}, screen={screen_p}"
                    )
                    return
                if name == SEED_RUNTIME_TEMPLATE and score >= tol:
                    self.log(
                        f"[Seed Diagnose] {name} score={score:.3f} dat tol={tol:.2f} nhung bi reject vi lech xa seed."
                    )
        self.log("[Seed Diagnose] Khong match duoc seed_runtime/lua/lua2 den tol=0.40")

    def _wait_for_template(self, hwnd, image_name: str, timeout: float, tolerance: float):
        start = time.time()
        best_score = 0.0
        while time.time() - start <= timeout:
            if self.stop_event.is_set():
                return False
            screenshot = self._capture_game_frame(hwnd)
            if screenshot is None:
                screenshot = captureWindow(hwnd)
            if screenshot is None:
                if not self._sleep_interruptible(0.12):
                    return False
                continue
            best_score = max(best_score, self._template_best_score(screenshot, image_name))
            p = self._find_template(hwnd, image_name, tolerance=tolerance)
            if p != (0, 0):
                return True
            if not self._sleep_interruptible(0.12):
                return False
        self.log(
            f"Fail template '{image_name}', max_score={best_score:.3f}, tolerance={tolerance:.2f}"
        )
        return False

    def _open_bag_by_hotkey(self, hwnd):
        self._activate_game_window(hwnd)
        # Fast mode: khong doi scan anh tai buoc mo tui do de tranh dung lau.
        # Neu co toa do "tuido" thi click icon truoc; neu khong co thi bam phim I.
        if "tuido" in self.points:
            ok = self._click_key(hwnd, "tuido", "Tui do")
            if ok:
                self.log("Mo tui do bang click toa do (khong cho scan).")
            else:
                self._post_key(hwnd, "I")
                self.log("Fallback bam phim I de mo tui do (khong cho scan).")
        else:
            self._post_key(hwnd, "I")
            self.log("Da bam phim I de mo tui do (khong cho scan).")

        # Cho nhe de UI game cap nhat roi di tiep luon buoc 2.
        self._sleep_interruptible(0.25)
        return True

    def _click_step_image_or_point(self, hwnd, image_candidates, fallback_key, label):
        if fallback_key == "seed":
            std = self._get_template_stddev(SEED_RUNTIME_TEMPLATE)
            if std < SEED_TEMPLATE_MIN_STDDEV:
                self.log(
                    f"[{label}] seed_runtime stddev={std:.2f} < {SEED_TEMPLATE_MIN_STDDEV:.2f}, bo scan seed va click toa do."
                )
                return self._click_key(hwnd, fallback_key, label)

        self.log(f"[{label}] Bat dau tim anh, tolerance={STEP_IMAGE_TOLERANCE:.2f}")
        self._log_template_scores(hwnd, image_candidates, f"[{label}]")
        matched_name, point = self._find_any_template_point(hwnd, image_candidates, tolerance=STEP_IMAGE_TOLERANCE)
        if point == (0, 0) and fallback_key == "seed" and SEED_RUNTIME_TEMPLATE in image_candidates:
            screenshot = captureWindow(hwnd)
            point, score = self._find_seed_runtime_near_seed(screenshot, tolerance=STEP_IMAGE_TOLERANCE)
            if point != (0, 0):
                matched_name = SEED_RUNTIME_TEMPLATE
                self.log(f"[{label}] Match ROI quanh seed ({matched_name}) score={score:.3f}")
        if point != (0, 0):
            screen_p = self._client_to_screen(hwnd, point)
            try:
                mouse_now = pyautogui.position()
                self.log(
                    f"[{label}] Match anh '{matched_name}': client={point} screen={screen_p}, mouse_now=({mouse_now.x}, {mouse_now.y})"
                )
                self._click_client_point(hwnd, point, do_move=True)
                self.log(f"Click {label} theo anh ({matched_name}) -> {screen_p}")
            except Exception as ex:
                self.log(f"Click {label} theo anh loi: {ex}")
                return False
            return True
        self.log(f"Khong thay anh {label} voi tolerance={STEP_IMAGE_TOLERANCE:.2f}, fallback toa do...")
        return self._click_key(hwnd, fallback_key, label)

    def _click_odat_grid(self, hwnd):
        if self.use_macro_var.get():
            self.log("Dang dung macro cho O dat...")
            return self._play_macro(hwnd)

        def click_and_confirm(point_client, label):
            """
            Moi o dat: click -> cho 3s -> check thanh cong.
            Neu chua thanh cong thi click lai cung o (retry) roi moi qua o tiep theo.
            """
            # Danh gia mau nau 1 lan duy nhat moi o; retry thi giu quyet dinh cu.
            if self.only_brown_var.get():
                is_brown, ratio = self._is_unplanted_brown(hwnd, point_client)
                if not is_brown:
                    self.log(
                        f"{label}: bo qua vi khong phai o nau (brown_ratio={ratio:.3f} < {UNPLANTED_BROWN_MIN_RATIO:.2f})"
                    )
                    return True
                self.log(f"{label}: xac nhan o nau (brown_ratio={ratio:.3f}), se trong.")

            for attempt in range(1, ODAT_RETRY_PER_CELL + 2):  # lan dau + retries
                if self.stop_event.is_set():
                    self.log("Da nhan Stop, dung click o dat ngay.")
                    return False

                screen_p = self._client_to_screen(hwnd, (int(point_client[0]), int(point_client[1])))
                self._click_client_point(hwnd, point_client, do_move=False)
                self.log(f"{label} (lan {attempt}) -> {screen_p}")

                # Bat buoc cho game xu ly trong truoc khi check.
                self.log(f"Cho {ODAT_CLICK_DELAY_SECONDS:.1f}s truoc khi check...")
                if not self._sleep_interruptible(ODAT_CLICK_DELAY_SECONDS):
                    self.log("Da nhan Stop trong luc cho delay o dat.")
                    return False

                if self._wait_single_plot_success(hwnd):
                    return True

                if attempt <= ODAT_RETRY_PER_CELL:
                    self.log(f"{label}: chua thay thanh cong, se click lai cung o.")

            self.log(f"{label}: het so lan thu, bo qua o nay de tiep tuc.")
            return True

        odat9 = self.points.get("odat_9")
        if isinstance(odat9, list) and len(odat9) == 9:
            click_points = [(int(p[0]), int(p[1])) for p in odat9]
            # Neu co 1 diem neo moi, dich toan bo 9 diem mau theo neo do
            anchor = self.points.get("odat_anchor")
            base_center = self._get_odat_center_from_9(odat9)
            if anchor and base_center:
                ax, ay = int(anchor[0]), int(anchor[1])
                dx, dy = ax - base_center[0], ay - base_center[1]
                click_points = [(x + dx, y + dy) for (x, y) in click_points]
                self.log(f"Dung che do 1 diem neo, dich bo 9 diem: dx={dx}, dy={dy}")
            else:
                self.log("Dung bo 9 diem mau goc (khong ep vuong).")

            for idx, point_client in enumerate(click_points, start=1):
                if not click_and_confirm(point_client, f"Click O dat mau[{idx}/9]"):
                    return False
            return True

        grid = self._build_odat_grid()
        if not grid:
            self.log("Thieu vi tri 'odat_center' de suy ra luoi 3x3.")
            return False
        for idx, point_client in enumerate(grid, start=1):
            if not click_and_confirm(point_client, f"Click O dat[{idx}/9]"):
                return False
        return True

    def capture_odat_9_samples(self):
        def worker():
            hwnd = self._find_hwnd()
            if hwnd is None:
                self.log("Khong tim thay window game.")
                return
            try:
                delay = float(self.pick_delay_var.get().strip())
            except ValueError:
                delay = 3.0

            self.log("Bat dau lay 9 o dat mau.")
            self.log("Moi lan doi het giay, dua chuot vao O tiep theo theo thu tu ban muon.")
            samples = []
            for i in range(1, 10):
                self.log(f"[{i}/9] Chuan bi lay toa do sau {delay:.1f}s...")
                time.sleep(delay)
                pos = pyautogui.position()
                p_client = self._screen_to_client(hwnd, (pos.x, pos.y))
                samples.append([int(p_client[0]), int(p_client[1])])
                self.log(f"[{i}/9] Da lay: client={tuple(samples[-1])}, screen=({pos.x}, {pos.y})")

            self.points["odat_9"] = samples
            center = self._get_odat_center_from_9(samples)
            if center:
                self.points["odat_9_center"] = [center[0], center[1]]
            self.log("Da luu bo 9 o dat mau.")
            self._save_points(show_msg=False)

        threading.Thread(target=worker, daemon=True).start()

    def _check_success_image(self, hwnd):
        p = self._find_template(hwnd, "datrongthanhcong.png", tolerance=0.72)
        ok = p != (0, 0)
        self.log("Kiem tra datrongthanhcong: " + ("OK" if ok else "Chua thay"))
        return ok

    def _wait_single_plot_success(self, hwnd, timeout=ODAT_SUCCESS_TIMEOUT_SECONDS + 1.0):
        if self.stop_event.is_set():
            return False
        found = self._wait_for_any_template(
            hwnd, SINGLE_PLOT_SUCCESS_CANDIDATES, timeout=timeout, tolerance=SINGLE_PLOT_TOLERANCE
        )
        if found:
            self.log(f"Xac nhan trong thanh cong: {found}")
            return True

        found = self._wait_for_any_template(
            hwnd,
            SINGLE_PLOT_SUCCESS_CANDIDATES,
            timeout=max(1.2, timeout - 0.6),
            tolerance=SINGLE_PLOT_TOLERANCE_RETRY,
        )
        if found:
            self.log(f"Xac nhan trong thanh cong (nguong nhe): {found}")
            return True

        self.log("Khong thay anh xac nhan tung o trong timeout, tiep tuc...")
        return False

    def _run_one_cycle(self):
        if self.stop_event.is_set():
            return False
        hwnd = self._find_hwnd()
        if hwnd is None:
            self.log("Khong tim thay cua so game.")
            return False
        if not self._activate_game_window(hwnd):
            self.log("Khong the dua cua so game len foreground.")

        self.log("Buoc 1: Mo tui do (phim I)")
        if not self._open_bag_by_hotkey(hwnd):
            self.log("Buoc 1 fail.")
            return False
        if not self._sleep_interruptible(STEP_DELAY_SECONDS):
            return False
        self.log("Buoc 2: Chon hat giong")
        if not self._click_step_image_or_point(
            hwnd, (SEED_RUNTIME_TEMPLATE, "lua.png", "lua2.png"), "seed", "Hat giong"
        ):
            self.log("Buoc 2 fail: khong click duoc hat giong.")
            return False
        if not self._sleep_interruptible(STEP_DELAY_SECONDS):
            return False
        self.log("Buoc 3: Bam nut dat")
        if not self._click_step_image_or_point(hwnd, ("nutdat.png",), "nutdat", "Nut dat"):
            self.log("Buoc 3 fail: khong click duoc nut dat.")
            return False
        if not self._sleep_interruptible(STEP_DELAY_SECONDS):
            return False

        if "odat_center" in self.points or "odat" in self.points:
            if not self._click_odat_grid(hwnd):
                return False
            if not self._sleep_interruptible(STEP_DELAY_SECONDS):
                return False
            self._check_success_image(hwnd)
        else:
            self.log("Chua co vi tri 'odat_center' (vi tri o giua cua luoi 3x3).")
        return True

    def run_once(self):
        # Neu dang loop/chu trinh khac thi reset roi chay lai tu dau.
        if self.running or not self.stop_event.is_set():
            self.log("Run 1 lan: reset trang thai dang chay...")
        self.running = False
        self.stop_event.set()
        time.sleep(0.25)
        self.stop_event.clear()
        threading.Thread(target=self._run_one_cycle, daemon=True).start()

    def start_loop(self):
        if self.running:
            self.log("Loop dang chay.")
            return
        self.stop_event.clear()
        self.running = True
        self.log("Bat dau loop...")

        def worker():
            while self.running:
                self._run_one_cycle()
                try:
                    d = float(self.loop_delay_var.get().strip())
                except ValueError:
                    d = 1.2
                if not self._sleep_interruptible(max(0.2, d)):
                    break
            self.log("Da dung loop.")

        threading.Thread(target=worker, daemon=True).start()

    def stop_loop(self):
        self.running = False
        self.stop_event.set()
        self._release_shift_if_latched()
        self.log("Da gui lenh Stop.")

    def resume_loop(self):
        if self.running:
            self.log("Loop dang chay, khong can tiep tuc.")
            return
        self.log("Tiep tuc loop...")
        self.start_loop()


def main():
    pyautogui.FAILSAFE = True
    root = tk.Tk()
    app = AutoABUI(root)
    app.log("San sang. Bam cac nut 'Lay vi tri' de hoc click.")
    root.mainloop()


if __name__ == "__main__":
    main()
