"""Displays Auto Maple's current settings and allows the user to edit them."""

import tkinter as tk
from src.gui.interfaces import KeyBindings, KeyEntry
from src.gui.interfaces import Tab, Frame, LabelFrame
from src.common import config, utils
from src.common.interfaces import Configurable
from src.gui import actions


class Settings(Tab):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Settings', **kwargs)

        self.columnconfigure(0, weight=1)
        self.columnconfigure(3, weight=1)

        self.column1 = Frame(self)
        self.column1.grid(row=0, column=1, sticky=tk.N, padx=5, pady=5)
        self.controls = KeyBindings(self.column1, 'Auto Maple Controls', config.listener)
        self.controls.pack(side=tk.TOP, fill='x', expand=True)
        # Above the keys, as these are packed again whenever they are saved or reset
        self.alarm = AlarmSound(self.controls)
        self.alarm.pack(side=tk.TOP, anchor=tk.W, padx=5, pady=(5, 0),
                        before=self.controls.contents)
        self.common_bindings = KeyBindings(self.column1, 'In-game Keybindings', config.bot,
                                           hidden=('Potion',))
        self.common_bindings.pack(side=tk.TOP, fill='x', expand=True, pady=(5, 0))
        self.potion = Potion(self.column1)
        self.potion.pack(side=tk.TOP, fill='x', expand=True, pady=(5, 0))

        self.column2 = Frame(self)
        self.column2.grid(row=0, column=2, sticky=tk.N, padx=5, pady=5)
        tk.Button(self.column2, text='Load command book',
                  command=utils.async_callback(self, actions.load_commands)).pack(
            side=tk.TOP, anchor=tk.W, pady=(0, 5))
        self.class_bindings = KeyBindings(self.column2, f'No Command Book Selected', None)
        self.class_bindings.pack(side=tk.TOP, fill='x', expand=True)

    def update_class_bindings(self):
        self.class_bindings.destroy()
        class_name = config.bot.command_book.name.capitalize()
        self.class_bindings = KeyBindings(self.column2, f'{class_name} Keybindings', config.bot.command_book)
        self.class_bindings.pack(side=tk.TOP, fill='x', expand=True)
        config.gui.fit_window()


class AlarmSettings(Configurable):
    DEFAULT_CONFIG = {
        'Alarm sound': True
    }


class AlarmSound(tk.Checkbutton):
    """Lets the user choose whether the siren plays in dangerous events."""

    def __init__(self, parent, **kwargs):
        self.settings = AlarmSettings('alarm')
        config.alarm_sound = self.settings.config['Alarm sound']
        self.sound = tk.BooleanVar(value=config.alarm_sound)
        super().__init__(parent, text='Alarm sound', variable=self.sound, command=self.save,
                         takefocus=False, **kwargs)

    def save(self):
        config.alarm_sound = self.sound.get()
        self.settings.config['Alarm sound'] = config.alarm_sound
        self.settings.save_config()
        print(f"[~] Turned alarm sound {'on' if config.alarm_sound else 'off'}")


class PotionSettings(Configurable):
    DEFAULT_CONFIG = {
        'Manual potion use': False,
        'HP threshold %': 50
    }


class Potion(LabelFrame):
    """
    Lets the user choose whether the bot uses potions, with which key and at which HP. The key is
    saved with the in-game key bindings.
    """

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Potion', **kwargs)

        self.settings = PotionSettings('potion')
        self.manual = tk.BooleanVar(value=self.settings.config['Manual potion use'])
        self.key = tk.StringVar(value=config.bot.config['Potion'])
        self.threshold = tk.StringVar(value=self.settings.config['HP threshold %'])
        self._apply()

        tk.Checkbutton(self, text='Enable', variable=self.manual, command=self.save,
                       takefocus=False).pack(side=tk.TOP, anchor=tk.W, padx=5, pady=(5, 0))
        row = Frame(self)
        row.pack(side=tk.TOP, fill='x', expand=True, padx=5, pady=5)
        for i, (name, entry) in enumerate((
                ('Potion key', KeyEntry(row, self.key, self.key.set, width=14)),
                ('HP threshold %', tk.Entry(row, textvariable=self.threshold, width=14)))):
            label = tk.Entry(row)
            label.grid(row=i, column=0, sticky=tk.EW)
            label.insert(0, name)
            label.config(state=tk.DISABLED)
            entry.grid(row=i, column=1, sticky=tk.EW)
        tk.Button(row, text='Save', command=self.save, takefocus=False).grid(
            row=0, column=2, rowspan=2, padx=(5, 0))
        row.columnconfigure(1, weight=1)

    def _apply(self):
        saved = self.settings.config
        config.potion_threshold = saved['HP threshold %'] if saved['Manual potion use'] else None

    def save(self):
        self.focus()        # So that the key entry stops taking key presses
        saved = self.settings.config
        text = self.threshold.get().strip().rstrip('%').strip()
        if text.isdecimal() and 0 < int(text) < 100:
            saved['HP threshold %'] = int(text)
        else:
            print(f"[!] HP threshold must be a whole number from 1 to 99, not '{text}'")
        self.threshold.set(saved['HP threshold %'])
        saved['Manual potion use'] = self.manual.get()
        self.settings.save_config()
        config.bot.config['Potion'] = self.key.get()
        config.bot.save_config()
        self._apply()
        if config.potion_threshold is None:
            print('[~] Turned potion use off')
        else:
            print(f'[~] The bot uses a potion at {config.potion_threshold}% HP or less')
            if not self.key.get():
                print("[!] Set the 'Potion key', too")
