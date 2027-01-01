"""Shows the routine and the minimap, and lets the user edit the routine."""

import tkinter as tk
from src.common import config, utils
from src.gui import actions
from src.gui.interfaces import Tab, Frame, LabelFrame
from src.gui.view.controls import Controls
from src.gui.view.editor import Editor
from src.gui.view.minimap import Minimap
from src.gui.view.status import Status
from src.gui.view.tree import Tree
from src.routine.components import Point


class View(Tab):
    REFRESH_DELAY = 100         # In milliseconds

    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'View', **kwargs)

        self.columnconfigure(0, weight=1)
        self.rowconfigure(3, weight=1)

        # These can be set on any thread, but only _refresh draws
        self.stale = True           # Whether the routine changed since it was drawn
        self.cleared = False        # Whether it was replaced by an empty one
        self.progress = None        # What the bot is executing, from MainRoutine.progress()

        routine = LabelFrame(self, 'Routine')
        routine.grid(row=0, column=0, rowspan=4, sticky=tk.NSEW, padx=5, pady=5)
        routine.columnconfigure(0, weight=1)
        routine.rowconfigure(1, weight=1)

        # Routine file actions; usable once a command book is loaded
        files = Frame(routine)
        files.grid(row=0, column=0)
        self.file_buttons = []
        for i, (text, action) in enumerate((('New', actions.new_routine),
                                            ('Save', actions.save_routine),
                                            ('Load', actions.load_routine))):
            button = tk.Button(files, text=text, width=6, state=tk.DISABLED,
                               command=utils.async_callback(self, action))
            button.grid(row=0, column=i, padx=(0 if i == 0 else 10, 0))
            self.file_buttons.append(button)

        self.controls = Controls(routine, self)
        self.controls.grid(row=2, column=0, pady=(0, 5))

        self.tree = Tree(routine, self.select, self.controls.drop, self.controls.show_menu,
                         self.controls.delete)
        self.tree.grid(row=1, column=0, sticky=tk.NSEW, padx=5, pady=5)

        self.editor = Editor(self)
        self.editor.grid(row=0, column=1, rowspan=4, sticky=tk.NSEW, padx=5, pady=5)

        self.minimap = Minimap(self)
        self.minimap.grid(row=0, column=2, sticky=tk.NSEW, padx=5, pady=5)

        self.status = Status(self)
        self.status.grid(row=2, column=2, sticky=tk.NSEW, padx=5, pady=5)

        self._refresh()

    def _refresh(self):
        """Redraws the routine if needed, and shows what the bot is executing."""

        if not config.enabled:
            self.progress = None
        if self.cleared:
            self.cleared = False
            self.select(None)
        if self.stale:
            self.stale = False
            selected = self.tree.selected
            self.tree.draw()
            if self.tree.selected != selected:      # It was deleted in the meantime
                self.editor.keep_form(False)
                self.editor.reset()
            self.controls.update_state()
            config.gui.fit_window()
        self.tree.show_progress(self.progress)
        self.after(View.REFRESH_DELAY, self._refresh)

    def select(self, selection):
        """
        Selects SELECTION, a Selection or None, and opens it in the Editor, unless that has the
        form for a new Command and SELECTION is the Point to add it to.
        """

        self.tree.selected = selection
        self.stale = True
        adds_to = selection is not None and selection.command is None \
            and isinstance(selection.component, Point)
        if not (self.editor.keeps_form and adds_to):
            self.editor.keep_form(False)
            self.editor.update_display()

    def enable_routine_buttons(self):
        for button in self.file_buttons:
            button.config(state=tk.NORMAL)
