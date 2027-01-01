"""A module for detecting and notifying the user of dangerous in-game events."""

from src.common import config, log, utils, vision
import time
import os
import cv2
import pygame
import threading
import keyboard as kb
from src.routine.components import Point


# A rune's symbol on the minimap
RUNE_RANGES = (
    ((141, 148, 245), (146, 158, 255)),
)
rune_filtered = utils.filter_color(cv2.imread('assets/rune_template.png'), RUNE_RANGES)
RUNE_TEMPLATE = cv2.cvtColor(rune_filtered, cv2.COLOR_BGR2GRAY)

# Other players' symbols on the minimap
OTHER_RANGES = (
    ((0, 245, 215), (10, 255, 255)),
)
other_filtered = utils.filter_color(cv2.imread('assets/other_template.png'), OTHER_RANGES)
OTHER_TEMPLATE = cv2.cvtColor(other_filtered, cv2.COLOR_BGR2GRAY)

# The Elite Boss's warning sign
ELITE_TEMPLATE = cv2.imread('assets/elite_template.jpg', 0)

# The window that counts down to a follow figure: its title and first message only, since
# pop-ups can cover the lower part
FOLLOW_FIGURE_TEMPLATE = cv2.imread('assets/follow_figure_bg_template.png', 0)[:145]


def find_runes(minimap):
    """Returns the pixel positions of all rune symbols on MINIMAP."""

    filtered = utils.filter_color(minimap, RUNE_RANGES)
    return utils.multi_match(filtered, RUNE_TEMPLATE, threshold=0.9)


def get_alert_path(name):
    return os.path.join(Notifier.ALERTS_DIR, f'{name}.mp3')


class Notifier:
    ALERTS_DIR = os.path.join('assets', 'alerts')
    RUNE_GONE_TIME = 2          # Seconds without its symbol after which a rune is gone
    # Minimap pixels around a rune in which the player's own symbol can cover the rune's
    RUNE_COVERED_DISTANCE = 15

    def __init__(self):
        """Initializes this Notifier object's main thread."""

        pygame.mixer.init()
        self.mixer = pygame.mixer.music

        self.ready = False
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

        self.rune_alert_delay = 270         # 4.5 minutes
        self.rune_seen = 0                  # When the active rune was last known to be there

    def start(self):
        """Starts this Notifier's thread."""

        print('[~] Started notifier')
        self.thread.start()

    def _main(self):
        self.ready = True
        prev_others = 0
        rune_start_time = time.time()
        while True:
            if config.bot.follow_figure_failed:
                # The bot keeps the character alive until the alert is stopped
                self._alert('siren', 'follow figure not solved', volume=1.0, stop_bot=False)
                config.bot.follow_figure_failed = False
            if config.enabled and not config.bot.follow_figure_active:
                frame = config.capture.frame
                height, width, _ = frame.shape
                display = config.capture.minimap
                minimap = display.get('minimap')    # None if started on a map without one

                # Check for a follow figure about to start
                if config.follow_figure and \
                        utils.multi_match(frame, FOLLOW_FIGURE_TEMPLATE, threshold=0.9):
                    print('[!] Follow figure found, stopped the routine')
                    config.bot.follow_figure_found()
                    continue

                # The screen turns black and other players show up when the map changes
                if config.bot.hunter.map_may_change():
                    if vision.is_black(frame):
                        config.bot.hunter.leaving_map()
                    time.sleep(0.05)
                    continue

                # Check for unexpected black screen
                if vision.is_black(frame):
                    self._alert('siren', 'unexpected black screen')

                # Check for elite warning
                elite_frame = frame[height // 4:3 * height // 4, width // 4:3 * width // 4]
                elite = utils.multi_match(elite_frame, ELITE_TEMPLATE, threshold=0.9)
                if len(elite) > 0:
                    self._alert('siren', 'elite monster')

                # Check for other players entering the map
                filtered = utils.filter_color(minimap, OTHER_RANGES)
                others = len(utils.multi_match(filtered, OTHER_TEMPLATE, threshold=0.5))
                if others != prev_others:
                    if others > prev_others:
                        self._ping('ding')
                    prev_others = others

                # Check for rune
                now = time.time()
                if not config.bot.rune_active:
                    matches = find_runes(minimap)
                    rune_start_time = self.rune_seen = now
                    if matches and len(config.routine) > 0:
                        abs_rune_pos = (matches[0][0], matches[0][1])
                        config.bot.rune_pos = utils.convert_to_relative(abs_rune_pos, minimap)
                        closest = min(config.routine.sequence, key=distance_to_rune)
                        config.bot.rune_closest_pos = closest.location
                        config.bot.rune_active = True
                        print('[~] Rune spawned')
                        self._ping('rune_appeared', volume=0.75)
                elif self._rune_gone(display, now):
                    config.bot.rune_active = False
                    print('[~] The rune is gone')
                elif now - rune_start_time > self.rune_alert_delay:     # Alert if rune hasn't been solved
                    config.bot.rune_active = False
                    self._alert('siren', f'rune not solved for {self.rune_alert_delay} s')
            time.sleep(0.05)

    def _rune_gone(self, display, now):
        """
        Returns whether the active rune's symbol has been missing from the minimap for
        RUNE_GONE_TIME seconds. That does not count while the player's symbol may cover it,
        or while the player is not found either, as something may cover the minimap then.
        :param display:     The minimap information from the capture module.
        :param now:         The current time in seconds.
        """

        minimap = display['minimap']
        distance = utils.distance(display['player_pos'], config.bot.rune_pos) * minimap.shape[1]
        if not display['player_found'] or distance <= self.RUNE_COVERED_DISTANCE \
                or find_runes(minimap):
            self.rune_seen = now
        return now - self.rune_seen > self.RUNE_GONE_TIME

    def _alert(self, name, reason, volume=0.75, stop_bot=True):
        """
        Plays an alert to notify user of a dangerous event, REASON in the log. Stops the alert
        once the key bound to 'Start/stop' is pressed. The bot stops right away,
        or together with the alert if STOP_BOT is False. Without the alarm sound (Settings tab),
        there is nothing to stop, so a bot that stopped right away can be started again at once.
        """

        if stop_bot:
            config.enabled = False
            log.stopped(reason)
            if not config.alarm_sound:
                return
        config.listener.enabled = False
        if config.alarm_sound:
            self.mixer.load(get_alert_path(name))
            self.mixer.set_volume(volume)
            self.mixer.play(-1)
        while not kb.is_pressed(config.listener.config['Start/stop']):
            time.sleep(0.1)
        config.enabled = False
        if not stop_bot:
            log.stopped(reason)
        self.mixer.stop()
        time.sleep(2)
        config.listener.enabled = True

    def _ping(self, name, volume=0.5):
        """A quick notification for non-dangerous events."""

        self.mixer.load(get_alert_path(name))
        self.mixer.set_volume(volume)
        self.mixer.play()


#################################
#       Helper Functions        #
#################################
def distance_to_rune(point):
    """
    Calculates the distance from POINT to the rune.
    :param point:   The position to check.
    :return:        The distance from POINT to the rune, infinity if it is not a Point object.
    """

    if isinstance(point, Point):
        return utils.distance(config.bot.rune_pos, point.location)
    return float('inf')
