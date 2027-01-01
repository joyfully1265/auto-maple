"""A module for finding the monsters in the game window."""

import threading
import time
import traceback
from collections import namedtuple
from src.common import config, log, vision
from src.routine.platforms import PIXEL

# What one picture of the game shows. TIME is when it was taken, MONSTERS are their boxes, as in
# config.monsters, and PLAYER is where the character's feet are in the window, or None if that is
# not known. POSITION is where they are on the map, in game pixels, as in platforms.py
Sighting = namedtuple("Sighting", ("time", "monsters", "player", "position"))


def _load_detector():
    """
    Loads the mob_detector package and its model.
    :return:    The MonsterDetector, or None if it could not be loaded.
    """

    try:
        from mob_detector import MonsterDetector

        return MonsterDetector()
    except Exception as e:
        print(f"[!] Could not load mob_detector ({e}), monster detection disabled")
        return None


class Monsters:
    """
    Keeps config.monsters and config.sighting up to date while the bot is enabled, except where there
    cannot be any monsters, or if the user turned that off in the Settings tab.
    """

    INTERVAL = 0.100  # Seconds between two detections
    MAX_AGE = 1  # Seconds after which a frame is too old, as the capture has stopped
    # Attacks often cover the nametag for a moment. The game scrolls with the character, so for this
    # many seconds they are assumed to still be at the same place in the window
    NAMETAG_AGE = 0.4

    def __init__(self):
        """Loads the model and initializes this Monsters object's main thread."""

        self.detector = _load_detector()
        config.can_detect_monsters = self.detector is not None
        self.last_seen = (
            None  # Where the nametag was last found, as (time, player, position)
        )
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

    def start(self):
        """Starts this Monsters object's thread."""

        if self.detector is not None:
            print("[~] Started monster detection")
            self.thread.start()

    def _main(self):
        last = 0
        while True:
            time.sleep(self.INTERVAL)
            frame, taken = config.capture.frame, config.capture.frame_time
            if (
                not config.enabled
                or not config.detect_and_attack
                or config.bot.hunter.no_monsters_here()
                or frame is None
                or time.time() - taken > self.MAX_AGE
            ):
                config.monsters = config.sighting = self.last_seen = None
            elif taken != last:
                last = taken
                try:
                    start = time.perf_counter()
                    config.monsters = self.detector.detect(frame)
                    detected = time.perf_counter()
                    player, position = self._find_player(frame, taken)
                    found = time.perf_counter()
                    config.sighting = Sighting(taken, config.monsters, player, position)
                    if log.on:
                        log.mobs(config.bot.attacker.describe(config.sighting))
                        log.add(
                            log.MOBS,
                            "MOB",
                            "detect {:.1f} ms, find player {:.1f} ms",
                            1000 * (detected - start),
                            1000 * (found - detected),
                        )
                except Exception:
                    config.monsters = config.sighting = None
                    traceback.print_exc()
                    time.sleep(1)

    def _find_player(self, frame, taken):
        """
        Returns where the character is in FRAME, which was TAKEN at that time, in the window and on
        the map, as in Sighting.
        """

        if config.capture.minimap_rect is None:  # Started on a map without a minimap
            return None, config.player_pos
        minimap = vision.crop(frame, config.capture.minimap_rect)
        marker = vision.find_player(minimap)
        x, y = vision.to_relative(marker, minimap) if marker else config.player_pos
        unit = PIXEL * minimap.shape[1]
        position = x * unit, y * unit

        last = self.last_seen
        player = vision.find_nametag(frame, config.capture.nametag, last and last[1])
        if player is not None:
            self.last_seen = taken, player, position
        elif last and (taken - last[0] < self.NAMETAG_AGE or position == last[2]):
            player = last[1]
        return player, position
