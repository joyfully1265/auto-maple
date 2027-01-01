"""Interfaces that are used by various GUI pages."""

import tkinter as tk
import keyboard as kb
from tkinter import ttk
from src.common import utils
from src.common.interfaces import Configurable


class Frame(tk.Frame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self.parent = parent


class LabelFrame(ttk.LabelFrame):
    def __init__(self, parent, name, **kwargs):
        kwargs['text'] = name
        kwargs['labelanchor'] = tk.N
        super().__init__(parent, **kwargs)
        self.parent = parent


class Tab(Frame):
    def __init__(self, parent, name, **kwargs):
        super().__init__(parent, **kwargs)
        parent.add(self, text=name)


class KeyEntry(tk.Entry):
    """Shows the key in VARIABLE, and calls ON_KEY with the name of each key that is pressed."""

    def __init__(self, parent, variable, on_key, **kwargs):
        def validate(d):
            """Blocks user insertion, but allows StringVar set()."""

            return d == '-1'

        super().__init__(parent, textvariable=variable, validate='key',
                         validatecommand=(parent.register(validate), '%d'),
                         takefocus=False, **kwargs)
        self.bind('<KeyPress>', lambda _: on_key(kb.read_key()))


class Info(tk.Label):
    """An 'i' icon that shows TEXT in a tooltip while the mouse is over it."""

    def __init__(self, parent, text, **kwargs):
        super().__init__(parent, text='\u24d8', **kwargs)
        self.text = text
        self.tooltip = None
        self.bind('<Enter>', self._show)
        self.bind('<Leave>', self._hide)

    def _show(self, _):
        self._hide()
        self.tooltip = tk.Toplevel(self)
        self.tooltip.overrideredirect(True)
        self.tooltip.attributes('-topmost', True)
        self.tooltip.geometry(f'+{self.winfo_rootx()}+{self.winfo_rooty() + self.winfo_height()}')
        tk.Label(self.tooltip, text=self.text, background='#ffffe0', relief=tk.SOLID, borderwidth=1,
                 justify=tk.LEFT, padx=4, pady=2).pack()

    def _hide(self, _=None):
        if self.tooltip is not None:
            self.tooltip.destroy()
            self.tooltip = None


class KeyBindings(LabelFrame):
    """Lets the user edit the key bindings of TARGET, except for the actions in HIDDEN."""

    def __init__(self, parent, label, target, hidden=(), **kwargs):
        super().__init__(parent, label, **kwargs)
        if target is not None:
            assert isinstance(target, Configurable)
        self.target = target
        self.hidden = hidden
        self.long = False

        self.displays = {}          # Holds each action's display variable
        self.forward = {}           # Maps actions to keys
        self.backward = {}          # Maps keys to actions
        self.prev_a = ''
        self.prev_k = ''

        self.contents = None
        self.container = None
        self.canvas = None
        self.scrollbar = None
        self.reset = None
        self.save = None
        self.create_edit_ui()

    def create_edit_ui(self):
        self.displays = {}
        self.forward = {}
        self.backward = {}
        self.prev_a = ''
        self.prev_k = ''

        if self.target is None:
            self.contents = Frame(self)
            self.create_disabled_entry()
            self.contents.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=5, pady=5)
            return

        if len(self.target.config) > 27:
            self.long = True
            self.container = Frame(self, width=354, height=650)
            self.container.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=(5, 0))
            self.container.pack_propagate(False)
            self.canvas = tk.Canvas(self.container, bd=0, highlightthickness=0)
            self.scrollbar = tk.Scrollbar(self.container, command=self.canvas.yview)
            self.scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
            self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            self.contents = Frame(self.canvas)
            self.contents.bind(
                '<Configure>',
                lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all"))
            )
            self.canvas.create_window((0, 0), window=self.contents, anchor=tk.NW)
            self.canvas.configure(yscrollcommand=self.scrollbar.set)
        else:
            self.contents = Frame(self)
            self.contents.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=5, pady=5)

        for action, key in self.target.config.items():
            if action in self.hidden:
                continue
            self.forward[action] = key
            self.backward[key] = action
            self.create_entry(action, key)
        self.focus()

        self.reset = tk.Button(self, text='Reset', command=self.refresh_edit_ui, takefocus=False)
        self.reset.pack(side=tk.LEFT, padx=5, pady=5)
        self.save = tk.Button(self, text='Save', command=self._on_save, takefocus=False)
        self.save.pack(side=tk.RIGHT, padx=5, pady=5)

    def refresh_edit_ui(self):
        self.destroy_contents()
        self.create_edit_ui()

    def destroy_contents(self):
        self.contents.destroy()
        self.reset.destroy()
        self.save.destroy()
        if self.long:
            self.container.destroy()
            self.canvas.destroy()
            self.scrollbar.destroy()

    def _on_save(self):
        self.focus()        # Also when saving is refused, so that no entry takes more key presses
        self.save_keybindings()

    @utils.run_if_disabled('[!] Cannot save key bindings while Auto Maple is enabled')
    def save_keybindings(self):
        utils.print_separator()
        print(f"[~] Saving key bindings to '{self.target.TARGET}':")

        failures = 0
        for action, key in self.forward.items():
            if key != '':
                self.target.config[action] = key
            else:
                print(f" !  Action '{action}' was not bound to a key")
                failures += 1

        self.target.save_config()
        if failures == 0:
            print(' ~  Successfully saved all key bindings')
        else:
            print(f' ~  Successfully saved all except for {failures} key bindings')
        self.refresh_edit_ui()

    def create_entry(self, action, key):
        """
        Creates an input row for a single key bind. ACTION is assigned to KEY.
        """

        display_var = tk.StringVar(value=key)
        self.displays[action] = display_var

        row = Frame(self.contents, highlightthickness=0)
        row.pack(expand=True, fill='x')

        label = tk.Entry(row)
        label.grid(row=0, column=0, sticky=tk.EW)
        label.insert(0, action)
        label.config(state=tk.DISABLED)

        def on_key(k):
            if action != self.prev_a:
                self.prev_k = ''
                self.prev_a = action
            if k != self.prev_k:
                prev_key = self.forward[action]
                self.backward.pop(prev_key, None)
                if k in self.backward:
                    prev_action = self.backward[k]
                    self.forward[prev_action] = ''
                    self.displays[prev_action].set('')
                display_var.set(k)
                self.forward[action] = k
                self.backward[k] = action
                self.prev_k = k

        KeyEntry(row, display_var, on_key).grid(row=0, column=1, sticky=tk.EW)

    def create_disabled_entry(self):
        row = Frame(self.contents, highlightthickness=0)
        row.pack(expand=True, fill='x')

        label = tk.Entry(row)
        label.grid(row=0, column=0, sticky=tk.EW)
        label.config(state=tk.DISABLED)

        entry = tk.Entry(row)
        entry.grid(row=0, column=1, sticky=tk.EW)
        entry.config(state=tk.DISABLED)
