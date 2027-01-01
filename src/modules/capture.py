"""A module for tracking useful in-game information."""

import time
import threading
import ctypes
import traceback
from collections import namedtuple
import numpy as np
from src.common import config, log, vision

user32 = ctypes.windll.user32
user32.SetProcessDPIAware()


# Kept for code that imported these from here
MINIMAP_TOP_BORDER = vision.MINIMAP_TOP_BORDER
MINIMAP_BOTTOM_BORDER = vision.MINIMAP_BOTTOM_BORDER
MMT_HEIGHT, MMT_WIDTH = vision.MMT_HEIGHT, vision.MMT_WIDTH
PLAYER_TEMPLATE = vision.PLAYER_TEMPLATE
PT_HEIGHT, PT_WIDTH = vision.PT_HEIGHT, vision.PT_WIDTH


Snapshot = namedtuple("Snapshot", ("number", "time", "position", "found"))


class Capture:
    """
    A class that tracks player position and various in-game events. It constantly updates
    the config module with information regarding these events. It also annotates and
    displays the minimap in a pop-up window.
    """

    def __init__(self):
        """Initializes this Capture object's main thread."""

        config.capture = self

        self.frame = None
        self.frame_time = 0  # time.time() when self.frame was taken
        self.minimap = {}
        self.snapshot = Snapshot(0, 0, config.player_pos, False)
        self.snapshot_published = threading.Condition()
        self.lost_at = None  # When the player's marker went missing, or None if it is there
        self.moved_at = 0  # When the player was last seen to have moved, as in time.time()
        self.minimap_ratio = 1
        self.minimap_sample = None
        self.minimap_rect = None  # ((left, top), (right, bottom)) inside the window
        self.sct = None
        self.window = {"left": 0, "top": 0, "width": 1366, "height": 768}

        self.ready = False
        self.calibrated = False
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

    def start(self):
        """Starts this Capture's thread."""

        print('[~] Started video capture')
        self.thread.start()

    def _update_window(self):
        """Finds the game window and points the capture at it. Returns False if not found."""

        rect = vision.find_window()
        if rect is None:
            return False
        self.window["left"] = rect[0]
        self.window["top"] = rect[1]
        self.window["width"] = rect[2] - rect[0]
        self.window["height"] = rect[3] - rect[1]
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
        """Adds to the log when the player's marker goes missing from the minimap, and when it is back."""

        if not found and self.lost_at is None:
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

        import mss
        import mss.windows

        mss.windows.CAPTUREBLT = 0
        self.sct = mss.mss()

        warned = False
        while True:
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
            self.frame = self.screenshot()
            if self.frame is None:
                continue
            minimap_rect = self._find_minimap()
            if minimap_rect is None:
                print("[!] Minimap not found, retrying")
                time.sleep(1)
                continue
            mm_tl, mm_br = minimap_rect
            self.minimap_rect = minimap_rect
            self.minimap_ratio = (mm_br[0] - mm_tl[0]) / (mm_br[1] - mm_tl[1])
            self.minimap_sample = self.frame[mm_tl[1] : mm_br[1], mm_tl[0] : mm_br[0]]
            self.calibrated = True

            while self.calibrated:
                # Take screenshot
                frame = self.screenshot()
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

    def _find_minimap(self):
        """Returns ((left, top), (right, bottom)) of the minimap in the newest frame, or None."""

        mm_tl, mm_br = vision.find_minimap(self.frame)
        if (
            mm_br[0] - mm_tl[0] <= vision.PT_WIDTH
            or mm_br[1] - mm_tl[1] <= vision.PT_HEIGHT
        ):
            return None  # The corners were matched out of order: it is hidden or covered
        return mm_tl, mm_br

    def screenshot(self, delay=1):
        """
        Returns the latest frame of the game window in BGR, or None.
        :param delay:   Seconds to back off after a capture error.
        """

        try:
            return np.array(self.sct.grab(self.window))
        except Exception:
            print(
                f"[!] Error while taking screenshot, retrying in {delay} second"
                + ("s" if delay != 1 else "")
            )
            traceback.print_exc()
            time.sleep(delay)
            return None
