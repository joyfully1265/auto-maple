"""A module for tracking useful in-game information."""

import time
import threading
import ctypes
import traceback
from collections import namedtuple
import numpy as np
from src.common import config, log, vision
from src.common.interfaces import Configurable

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()


# Kept for code that imported these from here
MINIMAP_TOP_BORDER = vision.MINIMAP_TOP_BORDER
MINIMAP_BOTTOM_BORDER = vision.MINIMAP_BOTTOM_BORDER
MMT_HEIGHT, MMT_WIDTH = vision.MMT_HEIGHT, vision.MMT_WIDTH
PLAYER_TEMPLATE = vision.PLAYER_TEMPLATE
PT_HEIGHT, PT_WIDTH = vision.PT_HEIGHT, vision.PT_WIDTH


Snapshot = namedtuple("Snapshot", ("number", "time", "position", "found"))


class Capture(Configurable):
    """
    A class that tracks player position and various in-game events. It constantly updates
    the config module with information regarding these events. It also annotates and
    displays the minimap in a pop-up window.
    """

    DEFAULT_CONFIG = {
        'Character name': ''
    }

    MAX_FPS = 200
    IDLE_FPS = 30       # With d3dshot, while the bot is off
    IDLE_DELAY = 5      # Seconds the bot has to be off for that, as it is briefly between maps
    NO_MINIMAP_INTERVAL = 0.3  # Seconds between two checks if a map still has no minimap

    def __init__(self, use_d3dshot=False, fps=None):
        """Initializes this Capture object's main thread.

        :param use_d3dshot:     Capture with d3dshot instead of mss.
        :param fps:             With d3dshot, capture at this rate except while
                                rune_capture() or follow_figure_capture() is on
                                (MAX_FPS), or while the bot is off (IDLE_FPS).
                                None: always MAX_FPS.
        """

        super().__init__('character')
        config.capture = self

        self.use_d3dshot = use_d3dshot
        self.use_mss = not use_d3dshot
        self.fps = fps if use_d3dshot else None
        self.frame = None
        self.frame_time = 0  # time.time() when self.frame was taken
        self.minimap = {}
        self.snapshot = Snapshot(0, 0, config.player_pos, False)
        self.snapshot_published = threading.Condition()
        self.lost_at = None  # When the player's marker went missing, or None if it is there
        self.moved_at = 0  # When the player was last seen to have moved, as in time.time()
        self.minimap_ratio = 1
        self.minimap_sample = None
        self.nametag = vision.draw_nametag(self.config['Character name'])
        self.minimap_rect = None  # ((left, top), (right, bottom)) inside the window
        self.grabber = None
        self.fast_reasons = set()  # What needs MAX_FPS now: "rune", "follow_figure"
        self.fast_lock = threading.Lock()
        self.idle = False
        self.active_at = time.time()  # When the capture last had a reason not to be idle
        self.sct = None
        self.window = {"left": 0, "top": 0, "width": 1366, "height": 768}

        self.ready = False
        self.calibrated = False
        self.no_minimap = False  # Whether the character is on a map that has none
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

    def start(self):
        """Starts this Capture's thread."""

        print(
            "[~] Started video capture" + (" (mss)" if self.use_mss else " (d3dshot)")
        )
        self.thread.start()

    def set_character(self, name):
        """Saves NAME as the character's name and looks for its nametag from now on."""

        self.nametag = vision.draw_nametag(name)
        self.config['Character name'] = name
        self.save_config()

    def rune_capture(self, on):
        """
        Switches d3dshot to MAX_FPS while a rune is being solved (spinning arrows need
        it) and back to fps afterwards. Does nothing without --d3dshot --fps.
        """

        self._fast_capture("rune", on)

    def follow_figure_capture(self, on):
        """
        Same as rune_capture(), while a follow figure is on screen.
        """

        self._fast_capture("follow_figure", on)

    def _fast_capture(self, reason, on):
        """
        Captures at MAX_FPS until every REASON that was switched on is off again, since a
        follow figure can show up in the middle of a rune.
        """

        if self.fps is None or self.grabber is None:
            return
        with self.fast_lock:
            if on:
                self.fast_reasons.add(reason)
            else:
                self.fast_reasons.discard(reason)
            self._apply_fps()

    def _apply_fps(self):
        """Switches d3dshot to the rate that is needed now. Call it with fast_lock held."""

        if self.fast_reasons:
            fps = self.MAX_FPS
        elif self.idle:
            fps = min(self.fps, self.IDLE_FPS)
        else:
            fps = self.fps
        self.grabber.set_fps(fps)

    def _update_idle(self):
        """
        Captures at IDLE_FPS once the bot has been off for IDLE_DELAY seconds, and at the full rate
        again as soon as it is on. Recording a layout needs the full rate even if the bot is off.
        """

        if self.fps is None:
            return
        if config.enabled or (config.layout and config.routine.records_layout()):
            self.active_at = time.time()
        idle = time.time() - self.active_at > self.IDLE_DELAY
        if idle != self.idle:
            with self.fast_lock:
                self.idle = idle
                self._apply_fps()

    def _update_window(self):
        """Finds the game window and points the capture at it. Returns False if not found."""

        rect = vision.find_window()
        if rect is None:
            return False
        self.window["left"] = rect[0]
        self.window["top"] = rect[1]
        self.window["width"] = rect[2] - rect[0]
        self.window["height"] = rect[3] - rect[1]
        if not self.use_mss:
            self.grabber.set_region(rect)
        return True

    def publish(self, position, found):
        """Tells the bot where the player is in the newest frame, and wakes it if it waits for that."""

        with self.snapshot_published:
            if position != config.player_pos:
                self.moved_at = self.frame_time
                config.player_pos = position
            self.snapshot = Snapshot(
                self.snapshot.number + 1, self.frame_time, position, found
            )
            self.snapshot_published.notify_all()
        self._log_player(position, found)

    def _log_player(self, position, found):
        """
        Adds to the log when the player's marker goes missing from the minimap, and when it is back.
        Only while the bot is enabled, as it does not matter otherwise.
        """

        if not config.enabled:
            self.lost_at = None
        elif not found and self.lost_at is None:
            self.lost_at = self.frame_time
            log.decision("MINIMAP", "player not found, last at {}", position)
        elif found and self.lost_at is not None:
            log.decision("MINIMAP", "player found at {} after {:.2f} s",
                         position, self.frame_time - self.lost_at)
            self.lost_at = None

    def wait_for_snapshot(self, seen, timeout=0.01):
        """Returns the newest snapshot, as soon as it is newer than SEEN or after TIMEOUT seconds."""

        with self.snapshot_published:
            self.snapshot_published.wait_for(
                lambda: self.snapshot.number > seen.number, timeout
            )
            return self.snapshot

    def _main(self):
        """Constantly monitors the player's position and in-game events."""

        if self.use_mss:
            import mss
            import mss.windows

            mss.windows.CAPTUREBLT = 0
            self.sct = mss.mss()
        else:
            from src.common.screen import D3DGrabber

            self.grabber = D3DGrabber(target_fps=self.fps or self.MAX_FPS)

        warned = False
        while True:
            config.player_screen_pos = None

            # Calibrate screen capture
            if not self._update_window():
                if not warned:
                    print(
                        f"[!] Window '{vision.WINDOW_TITLE}' not found, waiting for it"
                    )
                    warned = True
                time.sleep(1)
                continue
            warned = False

            # Calibrate by finding the top-left and bottom-right corners of the minimap
            self.frame = self.screenshot(wait=True)
            if self.frame is None:
                continue
            minimap_rect = self._find_minimap()
            if minimap_rect is None:
                if vision.has_no_minimap(self.frame):
                    self._watch_without_minimap()
                    continue
                print("[!] Minimap not found, retrying")
                time.sleep(1)
                continue
            mm_tl, mm_br = minimap_rect
            self.minimap_rect = minimap_rect
            self.minimap_ratio = (mm_br[0] - mm_tl[0]) / (mm_br[1] - mm_tl[1])
            self.minimap_sample = self.frame[mm_tl[1] : mm_br[1], mm_tl[0] : mm_br[0]]
            self.calibrated = True

            while self.calibrated:
                self._update_idle()

                # Take screenshot
                # With d3dshot, only frames not yet processed (None until a new one)
                frame = self.screenshot() if self.use_mss else self.grabber.new_frame()
                if frame is None:
                    time.sleep(0.001)
                    continue
                self.frame = frame
                self.frame_time = time.time()

                # Crop the frame to only show the minimap
                minimap = vision.crop(frame, self.minimap_rect)

                # Determine the player's position
                player = vision.find_player(minimap)
                if player:
                    self.publish(vision.to_relative(player, minimap), found=True)
                else:
                    self.publish(config.player_pos, found=False)
                if player and config.layout:
                    width = minimap.shape[1]
                    config.layout.fit(width)
                    if config.enabled:      # Then the player is on the routine's map
                        config.layout.remember_width(width)
                    if config.routine.records_layout():
                        config.layout.watch(config.player_pos, self.frame_time, width)

                # Determine where the player is in the game window
                config.player_screen_pos = self._find_in_window(frame)

                # Package display information to be polled by GUI
                self.minimap = {
                    "minimap": minimap,
                    "rune_active": config.bot.rune_active if config.bot else False,
                    "rune_pos": config.bot.rune_pos if config.bot else (0, 0),
                    "path": config.path,
                    "player_pos": config.player_pos,
                    "player_found": player is not None,
                }

                if not self.ready:
                    self.ready = True
                time.sleep(0.001)

    def _find_in_window(self, frame):
        """
        Returns the player's position in the game window, or None. Only looks for it while the bot
        is enabled, as nothing needs it otherwise and the search is slow if the nametag is hidden.
        """

        if not config.enabled:
            return None
        return vision.find_nametag(frame, self.nametag, config.player_screen_pos)

    def _find_minimap(self):
        """Returns ((left, top), (right, bottom)) of the minimap in the newest frame, or None."""

        mm_tl, mm_br = vision.find_minimap(self.frame)
        if (
            mm_br[0] - mm_tl[0] <= vision.PT_WIDTH
            or mm_br[1] - mm_tl[1] <= vision.PT_HEIGHT
        ):
            return None  # The corners were matched out of order: it is hidden or covered
        return mm_tl, mm_br

    def _watch_without_minimap(self):
        """
        Only keeps the frame and the player's position in the game window up to date, on a map that
        has no minimap. Returns once the game shows that the character is somewhere else.
        """

        print("[~] This map has no minimap")
        self.no_minimap = True
        checked = time.time()
        while True:
            self._update_idle()
            if time.time() - checked > self.NO_MINIMAP_INTERVAL:
                checked = time.time()
                if not vision.has_no_minimap(self.frame) or self._find_minimap():
                    break
            frame = self.screenshot() if self.use_mss else self.grabber.new_frame()
            if frame is not None:
                self.frame = frame
                self.frame_time = time.time()
                config.player_screen_pos = self._find_in_window(frame)
            self.ready = True
            time.sleep(0.001)
        self.no_minimap = False

    def screenshot(self, wait=False, delay=1):
        """
        Returns the latest frame of the game window in BGR, or None.
        :param wait:    Whether to wait for a frame if d3dshot has none yet.
        :param delay:   Seconds to back off after a capture error.
        """

        try:
            if self.use_mss:
                return np.array(self.sct.grab(self.window))
            if wait:
                return self.grabber.wait_frame()
            return self.grabber.latest()
        except Exception:
            print(
                f"[!] Error while taking screenshot, retrying in {delay} second"
                + ("s" if delay != 1 else "")
            )
            traceback.print_exc()
            time.sleep(delay)
            return None
