"""User friendly GUI to interact with Auto Maple."""

import time
import threading
import tkinter as tk
from tkinter import ttk
from src.common import config, log, settings
from src.gui import View, Settings, Quanah, Log


class GUI:
    DISPLAY_FRAME_RATE = 30
    MIN_WIDTH = 300     # Of a tab, so that the names of all tabs fit next to each other

    def __init__(self):
        config.gui = self

        self.root = tk.Tk()
        self.root.title("Random Title")
        icon = tk.PhotoImage(file="assets/icon.png")
        self.root.iconphoto(False, icon)
        self.root.resizable(False, False)

        # Build the GUI
        self.navigation = ttk.Notebook(self.root)

        self.view = View(self.navigation)
        self.settings = Settings(self.navigation)
        self.quanah = Quanah(self.navigation)
        if log.on:
            self.log = Log(self.navigation)

        self.navigation.pack(expand=True, fill="both")
        self.navigation.bind("<<NotebookTabChanged>>", self._change_tab)
        self.root.focus()

    def _change_tab(self, _):
        """Callback to focus a Tab and resize the window every time a new one is selected."""

        self.navigation.nametowidget(self.navigation.select()).focus()
        self.fit_window()

    def fit_window(self):
        """
        Makes the window as large as the current Tab needs. Should be called when the contents of
        a Tab change their size.
        """

        self.root.update_idletasks()
        tab = self.navigation.nametowidget(self.navigation.select())
        self.navigation.config(width=max(tab.winfo_reqwidth(), GUI.MIN_WIDTH),
                               height=tab.winfo_reqheight())

    def start(self):
        """Starts the GUI as well as any scheduled functions."""

        display_thread = threading.Thread(target=self._display_minimap)
        display_thread.daemon = True
        display_thread.start()

        layout_thread = threading.Thread(target=self._save_layout)
        layout_thread.daemon = True
        layout_thread.start()

        self.root.mainloop()

    def _display_minimap(self):
        delay = 1 / GUI.DISPLAY_FRAME_RATE
        while True:
            self.view.minimap.display_minimap()
            time.sleep(delay)

    def _save_layout(self):
        """Periodically saves the current Layout object."""

        while True:
            if config.layout is not None and settings.record_layout:
                config.layout.save()
            if config.layout is not None:
                config.layout.save_changes()
            time.sleep(5)


if __name__ == "__main__":
    gui = GUI()
    gui.start()
