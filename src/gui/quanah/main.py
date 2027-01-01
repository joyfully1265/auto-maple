"""Settings that only matter in Quanah world."""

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
