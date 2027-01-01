"""Displays Auto Maple's current settings and allows the user to edit them."""

import tkinter as tk
from src.gui.interfaces import KeyBindings, KeyEntry
from src.gui.interfaces import Tab, Frame, Info, LabelFrame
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
        self.character = Character(self.column1)
        self.character.pack(side=tk.TOP, fill='x', expand=True, pady=(5, 0))
        self.potion = Potion(self.column1)
        self.potion.pack(side=tk.TOP, fill='x', expand=True, pady=(5, 0))
        self.attack = Attack(self.column1)
        self.attack.pack(side=tk.TOP, fill='x', expand=True, pady=(5, 0))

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


class Character(LabelFrame):
    """Lets the user type the name of their character, whose nametag Capture looks for."""

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Character', **kwargs)

        self.name = tk.StringVar(value=config.capture.config['Character name'])

        row = Frame(self)
        row.pack(side=tk.TOP, fill='x', expand=True, padx=5, pady=5)
        label = tk.Entry(row)
        label.grid(row=0, column=0, sticky=tk.EW)
        label.insert(0, 'Character name')
        label.config(state=tk.DISABLED)
        tk.Entry(row, textvariable=self.name, width=14).grid(row=0, column=1, sticky=tk.EW)
        tk.Button(row, text='Save', command=self.save, takefocus=False).grid(
            row=0, column=2, padx=(5, 0))
        row.columnconfigure(1, weight=1)

    def save(self):
        self.name.set(self.name.get().strip())
        config.capture.set_character(self.name.get())
        print(f"[~] Saved character name '{self.name.get()}'")


class AttackSettings(Configurable):
    DEFAULT_CONFIG = {
        'Detect and attack': True,
        'Ignore mobs after an attack': True,
        'Attacks before ignoring': 1
    }


class Attack(LabelFrame):
    """
    Lets the user choose whether the bot attacks mobs, and how many attacks count as a kill. Grayed
    out without the mob_detector package.
    """

    MAX_ATTACKS = 5

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Attack', **kwargs)

        # A file that was saved before this option existed has '' here, which counts as on
        self.settings = AttackSettings('attack')
        chosen = self.settings.config['Detect and attack'] is not False
        self.settings.config['Detect and attack'] = chosen
        config.detect_and_attack = chosen and config.can_detect_monsters
        self.detect = tk.BooleanVar(value=config.detect_and_attack)
        row = Frame(self)
        row.pack(side=tk.TOP, anchor=tk.W, padx=5, pady=(5, 0))
        detect = tk.Checkbutton(row, text='Detect and attack', variable=self.detect,
                                command=self._save_detect, takefocus=False)
        detect.pack(side=tk.LEFT)
        Info(row, 'Depends on mob_detector module.').pack(side=tk.LEFT)

        self.ignore = tk.BooleanVar(value=self.settings.config['Ignore mobs after an attack'])
        config.ignore_attacked = self.ignore.get()
        # This is '' in an older file, too
        config.attacks_to_ignore = self.settings.config['Attacks before ignoring'] or 1
        self.settings.config['Attacks before ignoring'] = config.attacks_to_ignore
        self.attacks = tk.IntVar(value=config.attacks_to_ignore)
        row = Frame(self)
        row.pack(side=tk.TOP, anchor=tk.W, padx=5, pady=5)
        ignore = tk.Checkbutton(row, text='Ignore mobs after', variable=self.ignore,
                                command=self.save, takefocus=False)
        ignore.pack(side=tk.LEFT)
        attacks = tk.OptionMenu(row, self.attacks, *range(1, self.MAX_ATTACKS + 1),
                                command=lambda _: self.save())
        attacks.config(takefocus=False)
        attacks.pack(side=tk.LEFT)
        hit = tk.Label(row, text='hit')
        hit.pack(side=tk.LEFT)
        Info(row, 'When mobs may remain detected in the dying animation.\n'
                  'The number is how many attacks a mob takes before it is ignored.').pack(
            side=tk.LEFT)

        if not config.can_detect_monsters:
            for widget in (detect, ignore, attacks, hit):
                widget.config(state=tk.DISABLED)

    def _save_detect(self):
        config.detect_and_attack = self.detect.get()
        self.settings.config['Detect and attack'] = config.detect_and_attack
        self.settings.save_config()
        print(f"[~] Turned detect and attack {'on' if config.detect_and_attack else 'off'}")

    def save(self):
        config.ignore_attacked = self.ignore.get()
        self.settings.config['Ignore mobs after an attack'] = config.ignore_attacked
        config.attacks_to_ignore = self.attacks.get()
        self.settings.config['Attacks before ignoring'] = config.attacks_to_ignore
        self.settings.save_config()
        if config.ignore_attacked:
            times = 'once' if config.attacks_to_ignore == 1 else f'{config.attacks_to_ignore} times'
            print(f'[~] The bot attacks each mob {times}, and then ignores it while it dies')
        else:
            print('[~] The bot attacks mobs until they are gone')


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
