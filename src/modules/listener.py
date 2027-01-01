"""A keyboard listener to track user inputs."""

import time
import threading
import winsound
import keyboard as kb
from src.common.interfaces import Configurable
from src.common import config, log, utils, vision, vkeys


class Listener(Configurable):
    DEFAULT_CONFIG = {
        'Start/stop': 'insert',
        'Reload routine': 'f6'
    }

    def __init__(self):
        """Initializes this Listener object's main thread."""

        super().__init__('controls')
        config.listener = self

        self.enabled = False
        self.ready = False
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

    def start(self):
        """
        Starts listening to user inputs.
        :return:    None
        """

        print('[~] Started keyboard listener')
        self.thread.start()

    def _main(self):
        """
        Constantly listens for user inputs and updates variables in config accordingly.
        :return:    None
        """

        self.ready = True
        while True:
            if self.enabled:
                if kb.is_pressed(self.config['Start/stop']):
                    Listener.toggle_enabled()
                elif kb.is_pressed(self.config['Reload routine']):
                    Listener.reload_routine()
            time.sleep(0.01)

    @staticmethod
    def toggle_enabled(reason='Start/stop was pressed'):
        """
        Resumes or pauses the current routine. Plays a sound to notify the user.
        :param reason:  Why it is paused, for the log.
        """

        config.bot.rune_active = False

        if not config.enabled:
            if config.capture.no_minimap:
                print("[!] Not starting: this map has no minimap. Only 'Extract now' works here")
                time.sleep(0.267)
                return
            Listener.recalibrate_minimap()      # Recalibrate only when being enabled.
            if not Listener.focus_game():
                return
            config.bot.hunter.reset()
            config.started_at = time.time()

        config.enabled = not config.enabled
        if not config.enabled:
            log.stopped(reason)
            vkeys.release_all()     # Never leave keys held down on the game PC
        utils.print_state()

        if config.enabled:
            winsound.Beep(784, 333)     # G5
        else:
            winsound.Beep(523, 333)     # C5
        time.sleep(0.267)

    @staticmethod
    def focus_game(timeout=1.0):
        """
        With --2pc, keys go to whichever window has focus on the game PC, and pressing the
        start key usually leaves it on Auto Maple. So if the game is not focused, clicks the
        middle of its window through usb_loopback and waits for focus. Returns False if it
        never came.
        """

        if not isinstance(vkeys.get_backend(), vkeys.SocketBackend) or vision.game_has_focus():
            return True
        rect = vision.find_window()
        if rect is None:
            print(f"[!] Not starting: window '{vision.WINDOW_TITLE}' not found")
            return False
        left, top, right, bottom = rect
        # The backend directly: vkeys.click only works while the bot is already enabled
        vkeys.get_backend().click(((left + right) // 2, (top + bottom) // 2), 'left')
        end = time.time() + timeout
        while time.time() < end:
            if vision.game_has_focus():
                return True
            time.sleep(0.05)
        print(f"[!] Not starting: clicked '{vision.WINDOW_TITLE}' but it did not get focus")
        return False

    @staticmethod
    def reload_routine():
        Listener.recalibrate_minimap()

        # The routine as it is in the View tab, from the top. Files are read only by loading.
        config.routine.restart()

        winsound.Beep(523, 200)     # C5
        winsound.Beep(659, 200)     # E5
        winsound.Beep(784, 200)     # G5

    @staticmethod
    def recalibrate_minimap():
        config.capture.calibrated = False
        while not config.capture.calibrated:
            time.sleep(0.01)
