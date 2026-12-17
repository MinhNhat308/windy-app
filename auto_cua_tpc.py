"""Auto Cua - Thanh Pho Chim (map 525).

One cycle:
    Gia Toc Me Muoi  ->  accept quest (Xem nhiem vu -> Nhan -> Nhan)
    tele  ->  Sinh Vat Hai Duong (48,168)   [transit via map 9]
    land, engage the crab, let Auto fight until the objective completes
    open quest log  ->  Bo  ->  Co
    tele back  ->  Gia Toc Me Muoi (47,87)  [transit via map 9]

Every click and key press goes through postinput (PostMessage): the events are
posted straight to the Flash client's message queue, so the machine stays usable
and the physical cursor is never captured.
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time
import unicodedata

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.chdir(ROOT)
sys.stdout.reconfigure(encoding="utf-8")

import cv2
import numpy as np
import win32gui
import win32process

import imgProcess as im
import postinput as ri
import postinput_patch as rp
import tele_npc_fast as tele
import tele_verify_core as core
from tele_bmx_exact import open_process_rw, close_handle

TITLE = ("ShockwaveFlash", "windy")

TPL_DIR = os.path.join(ROOT, "img", "cua_yeu")
WORK = os.path.join(os.environ.get("TEMP", "."), "opencode")

MAP_TPC = 525
MAP_TRANSIT = 9
GIA_TOC = (47, 87)
ACCEPT_POS = (44, 100)
CRAB_MAP = (48, 168)          # the crab's own map coordinate
# Stand-off point. Teleporting here lands with the crab nameplate already
# readable (0.81) and the first body click starts the fight, so the bot never
# has to walk.  Walking is dangerous on this map: every ground click sends the
# character through open water and can aggro random level-150 elites.
# Measured from a clean landing at each spot (nameplate / battle without walk):
#   (33,168) 0.809 yes | (40,161) 0.918 no | (35,162) 1.000 no
#   (40,168) 0.623 no  | (36,168) 0.623 no | (40,175) none
CRAB = (33, 168)

NPC_NHAN = (283, 424)
CLOSE_DIALOG = (688, 107)
QUEST_LOG = (966, 652)
AUTO_TOGGLE = (1029, 610)
AUTO_PANEL = (1013, 281)
QUEST_BO = (298, 447)
QUEST_CO = (487, 367)
BATTLE_AUTO = (958, 357)      # battle command panel: Auto
BATTLE_ATTACK = (958, 150)    # battle command panel: Tan cong

# Inert UI point used to take keyboard focus away from a chat field without
# walking. Measured live: clicking (12,10) never changes the map position.
UI_INERT = (12, 10)

TRACKER_BOX = (795, 186, 1015, 216)


def log(msg, t0=None):
    base = t0 if t0 is not None else _T0
    line = f"[{time.time() - base:6.2f}s] {msg}"
    print(line, flush=True)
    return line


_T0 = time.time()


def _norm(s):
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return s.replace("đ", "d").replace("Đ", "D").lower()


class AutoCuaTPC:
    def __init__(self, hwnd, handle, clicks, save=False, max_cycles=0,
                 target_cycle_s=90.0, dry=False, on_log=None):
        self.hwnd = hwnd
        self.h = handle
        self.clicks = clicks
        self.save = save
        self.max_cycles = max_cycles
        self.target_cycle_s = target_cycle_s
        self.dry = dry
        self.nameplate = self._load_nameplate()
        self.npc_tag = self._load_npy("npc_tag.npy")
        self.t0 = time.time()
        self.stats = []
        self._stop = threading.Event()
        self._on_log = on_log

    def stop(self):
        """Ask the loop to stop after the current step."""
        self._stop.set()

    def stopped(self):
        return self._stop.is_set()

    def _load_npy(self, name):
        p = os.path.join(WORK, name)
        if os.path.exists(p):
            return np.load(p)
        self.mark(f"  WARNING: missing {name}")
        return None

    # ------------------------------------------------------------------ utils
    def mark(self, msg):
        line = log(msg)
        if self._on_log is not None:
            try:
                self._on_log(line)
            except Exception:
                pass

    def snap(self, tag=None):
        f = im.captureWindow(self.hwnd)
        if tag and self.save:
            os.makedirs(WORK, exist_ok=True)
            cv2.imwrite(os.path.join(WORK, tag + ".png"), f)
        return f

    def find(self, name, f, th=0.78):
        t = cv2.imread(os.path.join(TPL_DIR, name))
        if t is None or t.shape[0] > f.shape[0] or t.shape[1] > f.shape[1]:
            return None
        r = cv2.matchTemplate(f, t, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        if mx < th:
            return None
        th_, tw = t.shape[:2]
        return (loc[0] + tw // 2, loc[1] + th_ // 2, round(mx, 3))

    def click(self, pt, after=0.12):
        if self.dry:
            self.mark(f"  [dry] click {pt}")
            return
        ri.click(self.hwnd, pt, after=after)

    def double_click(self, pt, after=0.12):
        if self.dry:
            self.mark(f"  [dry] dblclick {pt}")
            return
        ri.double_click(self.hwnd, pt, after=after)

    def press(self, key):
        if self.dry:
            self.mark(f"  [dry] key {key}")
            return
        ri.press(self.hwnd, key)

    # --------------------------------------------------------------- detection
    def _load_nameplate(self):
        p = os.path.join(WORK, "m_name_z.npy")
        if os.path.exists(p):
            return np.load(p)
        return None

    def tracker_state(self, f=None):
        """Read the on-screen quest tracker: 'active', 'done' or 'none'.

        The box sits over the world, so the backdrop shows through. A dark red
        door behind it produced thousands of "red" pixels under a loose HSV
        mask and made an *empty* tracker read as 'active'. They key is that the
        objective text is drawn in a bright, heavily saturated red
        (roughly BGR 40,40,230) while the door is dark brick (red < 150).
        Requiring a near-pure red isolates the glyphs.

        Measured over real frames:
          * objective text present : 248-285 pure-red px
          * tracker empty (door)   : 0 pure-red px
        """
        f = f if f is not None else self.snap()
        x0, y0, x1, y1 = TRACKER_BOX
        roi = f[y0:y1, x0:x1]
        b = roi[..., 0].astype(np.int16)
        g = roi[..., 1].astype(np.int16)
        r = roi[..., 2].astype(np.int16)
        pure_red = int(((r > 180) & (g < 70) & (b < 70)).sum())
        if pure_red >= 120:
            return "active"
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        gold = cv2.inRange(hsv, (16, 130, 150), (38, 255, 255))
        if int((gold > 0).sum()) >= 120 and pure_red < 60:
            return "done"
        return "none"

    def find_monster(self, f, th=0.60):
        """Locate the crab via its nameplate template.

        At the stand-off point (40,168) the crab sprite is partly overlapped
        and the plate scores ~0.62-0.70 (1.0 when the player is right on top of
        it); unrelated background peaks sit around 0.27-0.29, so 0.60 separates
        them cleanly.
        """
        if self.nameplate is None:
            return None
        r = cv2.matchTemplate(f, self.nameplate, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        if mx < th:
            return None
        thh, tw = self.nameplate.shape[:2]
        return (loc[0] + tw // 2, loc[1] + thh // 2, round(float(mx), 3))

    def auto_is_on(self, f):
        """'Auto bật' pill: a cyan X is drawn over it while it is OFF."""
        b = f[590:632, 1008:1048].astype(np.int16)
        B, G, R = b[..., 0], b[..., 1], b[..., 2]
        cyan = int(((B > 150) & (G > 150) & (R < 120)).sum())
        return cyan < 180

    def dialog_open(self, f):
        """Dialog is open when the 'Xem nhiem vu' button is on screen."""
        return self.find("xemNV2.png", f, 0.82) is not None or \
               self.find("xemNV.png", f, 0.82) is not None

    # ------------------------------------------------------------- transports
    def pos(self):
        from tele_vpt import bmx_xy
        return tuple(round(v, 1) for v in bmx_xy(self.h)[:2])

    def map_id(self):
        return tele.read_map_id(self.h)

    def at(self, xy, tol=3.5):
        p = self.pos()
        return abs(p[0] - xy[0]) <= tol and abs(p[1] - xy[1]) <= tol

    def settle(self, timeout=3.0):
        """Stop walking and make sure the flight toggle can take effect."""
        from tele_vpt import wait_idle
        try:
            wait_idle(self.h, timeout)
        except Exception:
            pass
        time.sleep(0.15)

    def refocus_world(self):
        """Make the world, not a chat box, own the keyboard.

        After a quest dialog or a chat line the Flash client can leave focus in
        a text field, and then every WM_KEYDOWN (ESC, M) is swallowed -- the
        world map would never open and the hop silently fails.

        This used to click open ground at (500,400), which walked the character
        and could aggro monsters. It now clicks the top-left HUD corner, which
        is inert UI: measured on the live client, clicking (12,10) leaves the
        map position unchanged while still moving keyboard focus out of the
        chat field.
        """
        for _ in range(2):
            self.press("ESC")
            time.sleep(0.08)
        self.click(UI_INERT, after=0.12)
        time.sleep(0.12)

    # NOTE: there used to be an ensure_flying() helper here that pressed F and
    # clicked the ground to nudge into flight. The bot never takes off any more
    # (flight-gear durability runs out), and the ground click would walk the
    # character into random monsters, so it has been removed.

    def _hop_to(self, x, y, map_id, page, label):
        """Real cross-map hop. click a node of the map you are already on does
        not reload it, so core.hop's ok flag is meaningless there: verify by
        re-reading the map id afterwards."""
        if self.map_id() == map_id:
            self.mark(f"  {label}: already on map {map_id}, node click cannot reload")
            return False
        ok, ms, att = core.hop(self.hwnd, self.h, x, y,
                               node=self._node_for(map_id),
                               map_id=map_id, page=page, tries=3)
        landed = self.map_id()
        good = ok and landed == map_id
        self.mark(f"  {label} ok={ok} {ms}ms att={att} map={landed}")
        return good

    def _node_for(self, map_id):
        if map_id == MAP_TRANSIT:
            return self.clicks["đonghuyenthanh"][:2]
        return self.clicks["thanhphochim"][:2]

    def _hop_raw(self, x, y, map_id, page, label):
        """Cross-map hop that does not touch the flight state.

        core.hop() insists on ensure_flying() first, which cannot succeed on
        map 9 (town, merged flight toggle). This variant mirrors core.hop but
        skips the flight step: open map -> ensure page -> pin target -> click
        node -> verify map id. Verified 9->525 in 0.18 s.
        """
        if self.map_id() == map_id:
            self.mark(f"  {label}: already on map {map_id}")
            return False
        t0 = time.time()
        for attempt in range(1, 4):
            self.refocus_world()
            if not core.open_map(self.hwnd):
                core.close_map(self.hwnd)
                continue
            if not core.ensure_page(self.hwnd, page):
                core.close_map(self.hwnd)
                continue
            xa, ya = core.resolve_xy_addrs(self.h)
            stop = threading.Event()
            worker = threading.Thread(
                target=core._hold_target, args=(self.h, xa, ya, x, y, stop),
                daemon=True)
            worker.start()
            try:
                time.sleep(0.12)
                self.click(self._node_for(map_id), after=0.0)
                ok = False
                end = time.time() + 2.5
                while time.time() < end:
                    if self.map_id() == map_id:
                        ok = True
                        break
                    time.sleep(0.012)
                time.sleep(0.10)
            finally:
                stop.set()
                worker.join(timeout=1.0)
            core.close_map(self.hwnd)
            if ok:
                self.mark(f"  {label} ok {int((time.time()-t0)*1000)}ms att={attempt}")
                return True
        self.mark(f"  {label} FAILED map={self.map_id()}")
        return False

    def transit_to(self, xy, label):
        """Teleport to (x, y) on map 525.

        IMPORTANT: writing the coordinate address does NOT move the character.
        It was tried (write x*10 / y*10 to the live coordinate pair) and it
        looks successful -- the position read back from memory becomes exactly
        the target, error 0.0 -- but the rendered frame is unchanged: a pixel
        diff of the village view before/after such a "teleport" was 0.004,
        versus 0.592 when the character genuinely travels between the two
        spots. The game keeps its own authoritative position and only the
        mirrored value is overwritten.

        The only route that really commits is leaving the map and coming back,
        because clicking a node for the map you are already on does not reload
        it. So: 525 -> map 9 -> 525(target).

        Flight is NOT involved: hopping 525 -> 9 -> 525 works while standing on
        the ground in both directions (verified). Trying to take off first only
        fails once the flight gear's durability runs out ('Do ben trang bi phi
        hanh da het, khong the bay'), so the bot never takes off.
        """
        self.mark(f"tele -> {label} {xy}")
        self.settle()
        for attempt in range(1, 5):
            if self.at(xy, 6) and self.map_id() == MAP_TPC:
                self.mark(f"  reached {self.pos()} (attempt {attempt})")
                return True
            if self.map_id() == MAP_TPC:
                if not self._hop_raw(513, 286, MAP_TRANSIT, 1, "525->9"):
                    self.settle()
                    continue
            if not self._hop_raw(xy[0], xy[1], MAP_TPC, 2, f"9->525{xy}"):
                self.settle()
                continue
            time.sleep(0.2)
            if self.at(xy, 10):
                self.mark(f"  reached {self.pos()} (attempt {attempt})")
                return True
            self.mark(f"  landed off target at {self.pos()}, retrying")
            self.settle()
        self.mark(f"  FAILED to reach {xy}, at {self.pos()} map={self.map_id()}")
        return False

    # ---------------------------------------------------------------- actions
    def find_npc_button(self, f, th=0.78):
        """Floating 'Nhan N.Vu' plate above the quest NPC (template match)."""
        if self.npc_tag is None:
            return None
        r = cv2.matchTemplate(f, self.npc_tag, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        if mx < th:
            return None
        thh, tw = self.npc_tag.shape[:2]
        return (round(float(mx), 3), loc[0] + tw // 2, loc[1] + thh // 2)

    def autofight_stuck(self, f):
        """Detect a leftover auto-fight target panel over the top-right HUD.

        The permanent HUD (Xep hang / PK / Ban do / Shop) occupies the same
        region, so look for the panel's wide flat teal title bar instead of raw
        teal pixels.
        """
        b = f[20:62, 880:1040]
        hsv = cv2.cvtColor(b, cv2.COLOR_BGR2HSV)
        m = cv2.inRange(hsv, (80, 60, 90), (100, 255, 220))
        row = m.mean(axis=1)
        return int((row > 150).sum()) >= 6

    def stand_off(self, hold=0.9):
        """Make the floating 'Nhan N.Vu' plate clickable — walking is a last resort.

        Walking is dangerous on this map: each ground click sends the character
        through open water and can aggro random elites. Measured after landing
        directly on the NPC at (47,87): the plate already scores 0.995, so no
        movement is usually needed. Ground clicks are only made if the plate is
        genuinely hidden, and then one step is tried before any further ones.
        """
        from tele_vpt import wait_idle
        f = self.snap()
        if self.find_npc_button(f):
            return True
        if self.autofight_stuck(f):
            self.click(CLOSE_DIALOG, after=0.35)
            time.sleep(0.25)
            f = self.snap()
            if self.find_npc_button(f):
                return True
        # Give the sprite/camera a moment to finish settling before moving.
        for _ in range(3):
            time.sleep(0.3)
            f = self.snap()
            if self.find_npc_button(f):
                return True
        # Near-player nudges only (1-2 units); far ground clicks walked 15+
        # units and dragged in monsters. Same guard as open_npc_dialog: never
        # nudge unless already at the NPC, and stop on the first overshoot.
        if not self.at(GIA_TOC, 6):
            self.mark(f"  stand_off: not at NPC ({self.pos()}), no walking")
            return self.find_npc_button(self.snap()) is not None
        for ground in ((473, 330), (488, 330)):
            before = self.pos()
            self.click(ground, after=0.22)
            time.sleep(0.4)
            wait_idle(self.h, 1.2)
            f = self.snap()
            if self.find_npc_button(f):
                return True
            after = self.pos()
            dist = ((after[0]-before[0])**2 + (after[1]-before[1])**2) ** 0.5
            self.mark(f"  stand_off nudge {before}->{after} ({dist:.1f}u)")
            if dist > 5.0 or not self.at(GIA_TOC, 8):
                self.mark(f"  stand_off overshot ({dist:.1f}u) -> stop walking")
                break
        return self.find_npc_button(self.snap()) is not None

    def open_npc_dialog(self):
        """Open the NPC dialog with the shortest possible nudge.

        The click-to-distance relation was measured on the live client. A
        ground click's walk length scales with how far it lands from the
        character; this matters because walking on this map drags in random
        level-150 monsters:

            screen point        map distance moved
            (473,330) left       1.2 units   <-- used
            (508,365) down       4.4 units
            (568,330) far right  9.9 units
            (350,470) old step  15+ units

        A 1-2 unit nudge is enough: on 5/5 trials the plate became clickable
        and the dialog opened. Note the plate *template score* says nothing
        about clickability (it reads 0.88-1.00 either way), so the only real
        test is to try it and look for the dialog.
        """
        t0 = time.time()
        from tele_vpt import wait_idle

        for _ in range(3):
            self.press("ESC")
            time.sleep(0.12)

        def attempt():
            f = self.snap()
            if self.dialog_open(f):
                return True
            btn = self.find_npc_button(f)
            if btn is None:
                return False
            self.double_click((btn[1], btn[2]), after=0.55)
            time.sleep(0.28)
            return self.dialog_open(self.snap())

        if attempt():
            self.mark(f"  dialog open ({time.time() - t0:.2f}s, no move)")
            return True

        # Tiniest nudge that works: ~1-2 map units. Re-test after each, but
        # never take more than two nudges.
        #
        # Safety check: the same click moved the character 1.2 units from the
        # NPC (5/5 measured) but 18.3 units when the character was actually
        # still at the crab spot -- i.e. an earlier teleport had silently
        # failed. Walking 18 units on this map drags in random level-150
        # elites, so refuse to nudge unless we are already at the NPC, and
        # abort the moment a single nudge overshoots.
        if not self.at(GIA_TOC, 6):
            self.mark(f"  not at NPC ({self.pos()}), refusing to nudge")
            return False
        for nudge in ((473, 330), (488, 330)):
            pos_before = self.pos()
            self.click(nudge, after=0.18)
            time.sleep(0.35)
            try:
                wait_idle(self.h, 1.2)
            except Exception:
                pass
            pos_after = self.pos()
            dist = ((pos_after[0]-pos_before[0])**2 + (pos_after[1]-pos_before[1])**2) ** 0.5
            moved = pos_after != pos_before
            self.mark(f"  nudge {pos_before}->{pos_after} ({dist:.1f}u)"
                      f"{'' if moved else ' (no movement)'}")
            if attempt():
                self.mark(f"  dialog open ({time.time() - t0:.2f}s)")
                return True
            if dist > 5.0 or not self.at(GIA_TOC, 8):
                self.mark(f"  nudge overshot ({dist:.1f}u) -> stop walking")
                break
        return self.dialog_open(self.snap())

    def accept_quest(self, deadline=20.0):
        """NPC dialog -> Xem nhiem vu -> quest row -> Nhan.

        Verified click points (PostMessage, background):
            Xem nhiem vu   (282, 336)
            quest row      (348, 343)
            Nhan           (283, 424)
        """
        t0 = time.time()
        f = self.snap("c0_npc")
        if not self.dialog_open(f) and not self.open_npc_dialog():
            return False
        f = self.snap("c1_dlg")
        hit = self.find("xemNV2.png", f, 0.85) or self.find("xemNV.png", f, 0.85)
        if not hit:
            self.mark("  xemNV not found")
            return False
        self.click((hit[0], hit[1]), after=0.55)
        self.click((348, 343), after=0.55)      # quest row in the "Doi thoai" list
        self.click(NPC_NHAN, after=0.9)         # "Nhan"
        f = self.snap("c4_accepted")
        ok = self.find("nhanQthanhcong.png", f, 0.72) is not None
        if not ok:
            ok = self.tracker_state(f) in ("active", "done")
        if not ok:
            self.mark(f"  accept not confirmed ({time.time() - t0:.2f}s)")
            return False
        self.click(CLOSE_DIALOG, after=0.25)
        self.mark(f"  accept ok ({time.time() - t0:.2f}s)")
        return True

    def ensure_auto_on(self):
        f = self.snap()
        if self.auto_is_on(f):
            return True
        self.click(AUTO_TOGGLE, after=0.4)
        time.sleep(0.35)
        return self.auto_is_on(self.snap())

    def ensure_grounded(self, tries=6):
        """Land before fighting: the crab can only be hit on the ground.

        The UI button reads 'Bay' while standing and 'Xuong' while airborne, so
        tele._fly_ui_points() reporting a 'xuong' match means we are still in
        the air. land by pressing F (and clicking the 'Xuong' pill).

        Right after a node hop the fly widget has not rendered yet and both
        points come back (0,0) for a moment; that is *unknown*, not 'airborne'.
        Returning False there used to burn a whole fight attempt ("could not
        land"). Instead, wait for the widget to render, and if it stays
        unknown assume grounded so the battle detector can still play out --
        if we really are airborne the fight simply will not start and the
        cycle retries.
        """
        unknown = 0
        for _ in range(tries):
            p_bay, p_xuong = tele._fly_ui_points(self.hwnd)
            if p_bay != (0, 0) and p_xuong == (0, 0):
                return True                     # grounded
            if p_xuong != (0, 0):
                self.click(p_xuong, after=0.35)  # airborne -> tap 'Xuong'
                time.sleep(0.35)
                continue
            # both unknown: wait for the widget to settle, then press F once
            unknown += 1
            time.sleep(0.35)
            if unknown >= 2:
                self.press("F")
                time.sleep(0.45)
        p_bay, p_xuong = tele._fly_ui_points(self.hwnd)
        if p_bay != (0, 0) and p_xuong == (0, 0):
            return True
        if p_xuong != (0, 0):
            return False
        self.mark("  flight state unknown -> assuming grounded")
        return True

    def in_battle(self, f):
        """Battle screen detector.

        The round gold 'Shop' button in the top-right HUD is present on every
        world frame (gold>300) and absent in every battle frame (0), including
        the intro banner, the turn counter and the auto-fight. So 'no Shop
        button' means we are inside a battle.
        """
        roi = f[45:120, 965:1050].astype(np.int16)
        B, G, R = roi[..., 0], roi[..., 1], roi[..., 2]
        gold = int(((R > 200) & (G > 140) & (G < 230) & (B < 110)).sum())
        return gold < 300

    def battle_redbars(self, f):
        """Count enemy HP bars (pure red, upper-left) — used only for logging."""
        roi = f[60:260, 150:620].astype(np.int16)
        B, G, R = roi[..., 0], roi[..., 1], roi[..., 2]
        m = ((R > 180) & (G < 70) & (B < 70)).astype(np.uint8)
        n, _, stats, _ = cv2.connectedComponentsWithStats(m)
        bars = 0
        for i in range(1, n):
            x, y, w, h, area = stats[i]
            if 40 <= w <= 200 and 3 <= h <= 14 and area > 120:
                bars += 1
        return bars

    def crab_body(self, f, nameplate):
        """Red blob around the nameplate, falling back to nameplate - 30 px."""
        ncx, ncy, score = nameplate
        x0, x1 = max(0, ncx - 90), min(f.shape[1], ncx + 90)
        y0, y1 = max(0, ncy - 140), min(f.shape[0], ncy + 5)
        roi = f[y0:y1, x0:x1]
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        red = cv2.inRange(hsv, (0, 130, 70), (12, 255, 255)) | \
              cv2.inRange(hsv, (168, 130, 70), (180, 255, 255))
        n, _, stats, _ = cv2.connectedComponentsWithStats(red)
        best = None
        for i in range(1, n):
            x, y, w, h, area = stats[i]
            if area >= 200 and (best is None or area > best[4]):
                best = (int(x + x0), int(y + y0), int(w), int(h), int(area))
        if best:
            return (best[0] + best[2] // 2, best[1] + best[3] // 2)
        return (ncx, ncy - 30)

    def death_dialog(self, f=None):
        """Detect the 'Ban da tu vong' (you have died) notice.

        It is a modal box centred low on screen with two side-by-side teal
        buttons: 'OK' (use a Hinh Nhan puppet to revive) at ~(488,421) and
        'Ve' (return to a safe zone) at ~(561,421). While it is up every other
        click is swallowed, so the quest log can never be opened.

        Confirmed present in every lost fight and absent in every win, so it
        also doubles as the 'did the fight go badly' signal.

        The signature is a *pair* of equal, unclipped buttons on the same row.
        A lone wide blob is the chat bar or another panel and must not count:
        measured on real frames, the genuine dialog yields exactly two blobs of
        w=63 h=20 at x=17 and x=90, while a quest-log frame yielded one blob of
        w=82 sitting flush against x=0.
        """
        f = f if f is not None else self.snap()
        hsv = cv2.cvtColor(f[405:440, 440:610], cv2.COLOR_BGR2HSV)
        m = cv2.inRange(hsv, (75, 90, 120), (105, 255, 255))
        n, _, stats, _ = cv2.connectedComponentsWithStats(m)
        btns = []
        for i in range(1, n):
            x, y, w, h, area = stats[i]
            if not (52 <= w <= 78 and 15 <= h <= 28 and area > 700):
                continue
            if x <= 5 or x + w >= 169:
                continue            # clipped at the ROI edge -> not a dialog button
            btns.append((int(x), int(y), int(w), int(h),
                         int(x + 440 + w // 2), int(y + 405 + h // 2)))
        btns.sort(key=lambda b: b[4])
        if len(btns) != 2:
            return []
        # The two buttons must be the same size and share a row.
        a, b = btns
        if abs(a[2] - b[2]) > 8 or abs(a[3] - b[3]) > 6 or abs(a[1] - b[1]) > 4:
            return []
        if b[4] - a[4] < 50:
            return []
        return [(a[4], a[5]), (b[4], b[5])]

    def dismiss_death(self, tries=3):
        """Clear the death notice by returning to the safe zone ('Ve')."""
        if not self.death_dialog(self.snap()):
            return True
        for attempt in range(1, tries + 1):
            btns = self.death_dialog(self.snap())
            if not btns:
                return True
            target = btns[-1]          # right button = 'Ve' (safe zone)
            self.mark(f"  dismissing death notice, click {target} ({attempt})")
            self.click(target, after=0.9)
            time.sleep(0.8)
        ok = not self.death_dialog(self.snap())
        self.mark(f"  death notice cleared={ok}")
        return ok

    def engage_and_fight(self, timeout=90.0):
        """Land, click the crab, drive the fight, wait for the world to return.

        This routine does NOT walk. On this map every ground click makes the
        character swim through open water, which pulls in random level-150
        elites; a single stray step is enough to lose the fight or die. The
        teleport target CRAB=(33,168) already lands with the crab nameplate
        readable (~0.81) and the body clickable, so fighting starts from the
        landing spot with 2-3 clicks and zero movement.

        Verified end-to-end:
          * the crab renders near (48,168); from (33,168) its nameplate reads
            0.81 and a click on the body blob enters the fight;
          * a fight is running while the gold 'Shop' HUD button is absent
            (in_battle()); it ends when that button comes back;
          * clicking the battle panel's 'Auto' button (958,357) makes the
            engine resolve the turn-based fight hands-free (~11 s observed).
        """
        t0 = time.time()
        if not self.ensure_grounded():
            self.mark("  could not land (still airborne)")
            return False

        entered = False
        for it in range(60):
            if time.time() - t0 > timeout:
                break
            f = self.snap()
            if self.in_battle(f):
                entered = True
                self.mark(f"  battle entered ({time.time() - t0:.1f}s, it{it})")
                break
            nm = self.find_monster(f)
            if nm is None:
                # No walking: wait for the crab to render. It normally appears
                # ~1.2 s after the teleport (5/5 measured), but right after a
                # kill the spawn has a respawn delay, so keep waiting instead of
                # giving up. A stray walk here would aggro other monsters.
                time.sleep(0.3)
                continue
            pt = self.crab_body(f, nm)
            # Re-send on the same spot cheaply: the first click often only
            # targets the crab, and the second one starts the turn.
            self.click(pt, after=0.08)
            time.sleep(0.45)

        if not entered:
            self.mark("  battle never started")
            return False

        # Kick the fight into auto mode, then force turns if it stalls.
        time.sleep(0.7)
        self.click(BATTLE_AUTO, after=0.3)
        last_bars = None
        stalled = 0.0
        end = time.time() + timeout
        while time.time() < end:
            time.sleep(1.0)
            if self._stop.is_set():
                self.mark("  stop requested during fight")
                return False
            f = self.snap()
            if not self.in_battle(f):
                time.sleep(0.6)
                f = self.snap()
                if not self.in_battle(f):
                    # A lost fight leaves the death notice up; it must be
                    # cleared before the quest log will open.
                    if self.death_dialog(f):
                        self.mark(f"  player died in battle ({time.time() - t0:.1f}s)")
                        self.dismiss_death()
                        time.sleep(0.6)
                        return False
                    st = self.tracker_state(f)
                    self.mark(f"  battle finished ({time.time() - t0:.1f}s), tracker={st}")
                    return st in ("done", "active")
                continue
            bars = self.battle_redbars(f)
            if last_bars is not None and bars >= last_bars:
                stalled += 1.0
            else:
                stalled = 0.0
            last_bars = bars
            if stalled >= 3.0:
                # Auto did not advance: force a turn with 'Tan cong'.
                self.click(BATTLE_ATTACK, after=0.3)
                self.click(BATTLE_AUTO, after=0.3)
                stalled = 0.0
        self.mark("  battle did not finish in time")
        return False

    def abandon_quest(self):
        """Quest log -> Bo -> Co (confirm) -> close notification.

        Each step is retried and the outcome is read from the tracker after the
        confirmation, not from the dialog stock image: right after a fight the
        HUD is still settling and a single fixed delay can read the tracker too
        early. Verified standalone: boNV 0.999, confirm "Co" 0.987, tracker ->
        'none'.
        """
        t0 = time.time()
        for attempt in range(1, 4):
            for _ in range(2):
                self.press("ESC")
                time.sleep(0.1)
            self.click(QUEST_LOG, after=0.9)
            f = self.snap()
            hit = self.find("boNV.png", f, 0.82)
            bo = (hit[0], hit[1]) if hit else QUEST_BO
            self.click(bo, after=0.6)
            time.sleep(0.15)
            f = self.snap()
            cf = self.find("xacnhanboQ.png", f, 0.72)
            co = (cf[0], cf[1]) if cf else QUEST_CO
            self.click(co, after=0.9)
            time.sleep(0.3)
            f = self.snap()
            hit = self.find("tatCS.png", f, 0.82)
            if hit:
                self.click((hit[0], hit[1]), after=0.3)
            else:
                self.click(CLOSE_DIALOG, after=0.3)
            time.sleep(0.25)
            st = self.tracker_state(self.snap())
            if st == "none":
                self.mark(f"  abandoned ok ({time.time() - t0:.2f}s, attempt {attempt})")
                return True
            self.mark(f"  abandon attempt {attempt}: tracker still '{st}'")
        self.mark(f"  abandoned FAILED ({time.time() - t0:.2f}s)")
        return False

    # ------------------------------------------------------------------ cycle
    def run_cycle(self, idx):
        t = time.time()
        marks = []
        def stage(name, ok=None):
            ms = time.time() - t
            marks.append((name, ms, ok))
            self.mark(f"  [{name}] {ms:5.2f}s{f'' if ok is None else (' ok' if ok else ' FAIL')}")

        def aborted(name):
            marks.append((name, time.time() - t, False))
            self.mark(f"  [{name}] stopped")
            return marks

        self.mark(f"cycle {idx}: pos={self.pos()} map={self.map_id()} state={self.tracker_state()}")
        # A previous lost fight can leave the death notice up; clear it first or
        # every later click is swallowed.
        if self.death_dialog(self.snap()):
            self.dismiss_death()
            self.mark(f"  after revive: map={self.map_id()} pos={self.pos()}")
        if self.map_id() != MAP_TPC:
            if not self.transit_to(GIA_TOC, "GiaToc"):
                self.mark("  cannot return to TPC, aborting cycle")
                return marks
        if not self.at(GIA_TOC, 4):
            if not self.transit_to(GIA_TOC, "GiaToc"):
                self.mark("  cannot reach Gia Toc, aborting cycle")
                return marks
        stage("goto_gia")
        if self._stop.is_set():
            return aborted("goto_gia")

        st = self.tracker_state()
        if st == "done":
            self.mark("  quest already complete -> abandon first")
            self.abandon_quest()
            stage("abandon_stale")
            st = self.tracker_state()

        accepted = st == "active" or self.accept_quest()
        stage("accept", accepted)
        if not accepted:
            return marks
        if self._stop.is_set():
            return aborted("accept")

        # The crab is a high-level elite and the player can lose; each loss
        # leaves the quest active, so just revive, re-teleport and try again.
        for fight_try in range(1, 4):
            if self._stop.is_set():
                return aborted(f"fight{fight_try}")
            if not self.transit_to(CRAB, "Crab"):
                stage("tele_crab", False)
                return marks
            if fight_try == 1:
                stage("tele_crab", True)

            killed = self.engage_and_fight()
            stage("fight" if fight_try == 1 else f"fight{fight_try}", killed)
            if killed and self.tracker_state() == "done":
                break
            self.mark(f"  fight {fight_try}: objective not complete, retrying")
            if self.map_id() != MAP_TPC:
                # Died and was sent back: return, and the accept step is still
                # satisfied because the quest stays in the log.
                self.transit_to(CRAB, "Crab-retry")
            time.sleep(0.4)

        # Stop here if asked: the quest being 'done' is harmless, the next
        # Start will abandon it as a stale quest.
        if self._stop.is_set():
            return aborted("fight")

        if self.tracker_state() == "done":
            self.abandon_quest()
            stage("abandon")
            if self._stop.is_set():
                return aborted("abandon")
        if not self.transit_to(GIA_TOC, "GiaToc"):
            stage("return", False)
            return marks
        stage("return")
        return marks

    def run(self):
        rp.install(self.hwnd)
        ri.guard_input_apis()
        cycles = 0
        while not self._stop.is_set():
            cycles += 1
            marks = self.run_cycle(cycles)
            total = marks[-1][1] if marks else 0.0
            self.stats.append(total)
            line = " ".join(f"{n}={v:.1f}" for n, v, _ in marks)
            ok = f"{total:.1f}s"
            flag = "OK" if total <= self.target_cycle_s * 1.5 else "SLOW"
            self.mark(f"cycle {cycles} total={ok} [{flag}] {line}")
            if self.max_cycles and cycles >= self.max_cycles:
                break
        if self._stop.is_set():
            self.mark("stopped by request")
        if self.stats:
            self.mark(f"avg={sum(self.stats)/len(self.stats):.1f}s over {len(self.stats)} cycles")


def main():
    ap = argparse.ArgumentParser(description="Auto Cua - Thanh Pho Chim")
    ap.add_argument("--cycles", type=int, default=1)
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--target", type=float, default=90.0)
    args = ap.parse_args()

    hwnd = win32gui.FindWindow(*TITLE)
    if not hwnd:
        raise SystemExit("windy window not found")
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    h = open_process_rw(pid)
    clicks = tele.load_map_clicks()

    bot = AutoCuaTPC(hwnd, h, clicks, save=args.save,
                     max_cycles=0 if args.loop else max(1, args.cycles),
                     target_cycle_s=args.target, dry=args.dry)
    try:
        bot.run()
    finally:
        close_handle(h)


if __name__ == "__main__":
    main()
