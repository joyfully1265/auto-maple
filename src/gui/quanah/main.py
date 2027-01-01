"""Settings and actions that only matter in Quanah world."""

import threading
import tkinter as tk
from src.common import config
from src.common.interfaces import Configurable
from src.gui.interfaces import Frame, Info, LabelFrame, Tab


class Quanah(Tab):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Quanah', **kwargs)

        self.columnconfigure(0, weight=1)
        self.columnconfigure(2, weight=1)

        column = Frame(self)
        column.grid(row=0, column=1, sticky=tk.N, padx=5, pady=5)
        self.world = World(column)
        self.world.pack(side=tk.TOP, fill='x', expand=True)
        self.map = Map(column)
        self.map.pack(side=tk.TOP, fill='x', expand=True, pady=(5, 0))
        self.extract = Extract(column)
        self.extract.pack(side=tk.TOP, fill='x', expand=True, pady=(5, 0))


class WorldSettings(Configurable):
    DEFAULT_CONFIG = {
        'Quanah world': False
    }


class World(LabelFrame):
    """Lets the user turn Quanah world on or off."""

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'World', **kwargs)

        self.settings = WorldSettings('world')
        config.quanah_world = self.settings.config['Quanah world']
        self.quanah = tk.BooleanVar(value=config.quanah_world)
        tk.Checkbutton(self, text='Quanah world', variable=self.quanah, command=self.save,
                       takefocus=False).pack(side=tk.LEFT, padx=(5, 0), pady=5)
        Info(self, 'Reads dungeon timer and re-enters after being kicked out.\n'
                   'Rest routine exits dungeon and waits for specified duration.').pack(
            side=tk.LEFT, padx=(0, 5), pady=5)

    def save(self):
        config.quanah_world = self.quanah.get()
        self.settings.config['Quanah world'] = config.quanah_world
        self.settings.save_config()
        print(f"[~] Turned Quanah world {'on' if config.quanah_world else 'off'}")


class MapSettings(Configurable):
    DEFAULT_CONFIG = {
        'Map': config.quanah_map
    }


class Map(LabelFrame):
    """Lets the user choose the map that the bot goes to, out of the known ones with monsters."""

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Map', **kwargs)

        self.names = {m.id: m.name.removeprefix('Quanah: ')
                      for m in config.bot.hunter.maps if m.spawns}
        self.settings = MapSettings('quanah_map')
        if self.settings.config['Map'] in self.names:
            config.quanah_map = self.settings.config['Map']
        self.chosen = tk.IntVar(value=config.quanah_map)
        for map_id, name in self.names.items():
            tk.Radiobutton(self, text=name, variable=self.chosen, value=map_id, command=self.save,
                           takefocus=False).pack(side=tk.TOP, anchor=tk.W, padx=5, pady=2)

    def save(self):
        config.quanah_map = self.chosen.get()
        self.settings.config['Map'] = config.quanah_map
        self.settings.save_config()
        print(f"[~] The bot goes to '{self.names[config.quanah_map]}'")


class ExtractSettings(Configurable):
    DEFAULT_CONFIG = {
        'Extract': True,
        'Dry run': False
    }


class Extract(LabelFrame):
    """
    Lets the user turn extracting on or off, or extract once without waiting for the timer. Grayed
    out without the qwinventory package.
    """

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Extract', **kwargs)

        # A file that was saved before this option existed has '' here, which counts as on
        self.settings = ExtractSettings('extract')
        chosen = self.settings.config['Extract'] is not False
        self.settings.config['Extract'] = chosen
        config.extract = chosen and config.can_extract
        self.enabled = tk.BooleanVar(value=config.extract)
        row = Frame(self)
        row.pack(side=tk.TOP, anchor=tk.W, padx=5, pady=2)
        extract = tk.Checkbutton(row, text='Extract', variable=self.enabled,
                                 command=self._save_enabled, takefocus=False)
        extract.pack(side=tk.LEFT)
        Info(row, 'Depends on qwinventory module.\n'
                  "After dungeon timer expires, navigates to Libae's Laboratory\n"
                  'and extracts any items not contributing to the set.\n'
                  'Navigates back to the appropriate map.').pack(side=tk.LEFT)

        # Also counts for the extraction that starts when the map's timer is over
        config.extract_dry_run = bool(self.settings.config['Dry run'])
        self.dry_run = tk.BooleanVar(value=config.extract_dry_run)
        row = Frame(self)
        row.pack(side=tk.TOP, anchor=tk.W, padx=5, pady=2)
        dry_run = tk.Checkbutton(row, text='Dry run', variable=self.dry_run,
                                 command=self._save_dry_run, takefocus=False)
        dry_run.pack(side=tk.LEFT)
        Info(row, 'Skips the actual extraction').pack(side=tk.LEFT)
        self.checkboxes = (extract, dry_run)

        self.button = tk.Button(self, text='Extract now', command=self._extract, takefocus=False)
        self.button.pack(side=tk.TOP, padx=5, pady=5)
        self._follow_state()

    def _save_enabled(self):
        config.extract = self.enabled.get()
        self.settings.config['Extract'] = config.extract
        self.settings.save_config()
        print(f"[~] Turned extract {'on' if config.extract else 'off'}")

    def _save_dry_run(self):
        config.extract_dry_run = self.dry_run.get()
        self.settings.config['Dry run'] = config.extract_dry_run
        self.settings.save_config()
        print(f"[~] Turned the dry run of extract {'on' if config.extract_dry_run else 'off'}")

    @staticmethod
    def _can_extract():
        return config.can_extract and config.quanah_world and not (
            config.extracting or config.gui.view.status.toggling or config.enabled
            or config.routine_paused)

    def _extract(self):
        """Runs one extraction off the GUI thread. The start/stop key and button stop it."""

        listener = config.listener
        if not self._can_extract() or listener is None or not listener.enabled:
            return
        config.extracting = True
        self.button.config(state=tk.DISABLED)

        def run():
            try:
                config.bot.hunter.extract_once()
            finally:
                config.extracting = False
        threading.Thread(target=run, daemon=True).start()

    def _follow_state(self):
        usable = config.can_extract and config.quanah_world
        for checkbox in self.checkboxes:
            checkbox.config(state=tk.NORMAL if usable else tk.DISABLED)
        self.button.config(state=tk.NORMAL if self._can_extract() else tk.DISABLED)
        self.after(200, self._follow_state)
