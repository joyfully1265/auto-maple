import threading
import time
import tkinter as tk
from src.common import config
from src.gui.interfaces import LabelFrame


class Status(LabelFrame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Status', **kwargs)

        self.grid_columnconfigure((0, 1), weight=1, uniform='half')

        # Does what the start/stop key does; its label follows the bot's state
        self.toggling = False
        self.start_button = tk.Button(self, text='Start', width=8, command=self._toggle)
        self.start_button.grid(row=0, column=0, sticky=tk.E, padx=5, pady=5)

        self.runtime = tk.Label(self, text='00:00:00', font=('Consolas', 10))
        self.runtime.grid(row=0, column=1, sticky=tk.W, padx=5, pady=5)

        self._follow_state()

    def _toggle(self):
        """Toggles the bot like the start/stop key, off the GUI thread so the window stays responsive."""

        listener = config.listener
        if self.toggling or listener is None or not listener.enabled \
                or (config.extracting and not config.enabled):
            return
        self.toggling = True
        self.start_button.config(state=tk.DISABLED)

        def run():
            try:
                listener.toggle_enabled()
            finally:
                self.toggling = False
        threading.Thread(target=run, daemon=True).start()

    def _follow_state(self):
        # A stopped extraction takes a moment to end, and must not be enabled again before that
        ending = config.extracting and not config.enabled
        self.start_button.config(text='Stop' if config.enabled else 'Start',
                                 state=tk.DISABLED if self.toggling or ending else tk.NORMAL)
        # Since the bot was started, also over short breaks. It stays as it is once the bot stops
        if config.enabled and not config.routine_paused and config.started_at is not None:
            seconds = int(time.time() - config.started_at)
            self.runtime.config(
                text=f'{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}')
        self.after(200, self._follow_state)
