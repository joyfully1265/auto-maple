"""The buttons that change the selected part of the routine."""

import tkinter as tk
from tkinter.messagebox import askyesno
from src.common import config
from src.gui.interfaces import Frame
from src.gui.view.tree import Selection
from src.routine.components import Branch, Routine


class Controls(Frame):
    """The buttons below the tree, and everything else that changes the selected part of it."""

    def __init__(self, parent, view, **kwargs):
        super().__init__(parent, **kwargs)
        self.view = view

        self.buttons = {}
        for i, (text, command) in enumerate((('+ Step', self.add_step),
                                             ('+ Routine', self.add_routine),
                                             ('+ Branch', self.add_branch),
                                             ('▲', lambda: self.move('up')),
                                             ('▼', lambda: self.move('down')),
                                             ('✕', self.delete))):
            button = tk.Button(self, text=text, width=max(6, len(text)), command=command)
            gap = 0 if i == 0 else 5 if text == '▼' else 10     # The arrows belong together
            button.grid(row=0, column=i, padx=(gap, 0))
            self.buttons[text] = button
        self.menu = tk.Menu(self, tearoff=False)

    def _usable(self):
        """Returns which of the buttons can do something with the current selection."""

        s = self.view.tree.selected
        movable = s is not None and not isinstance(s.component, Routine)
        return {
            '+ Branch': s is not None and s.option is not None and not s.routine.interval,
            '▲': movable,
            '▼': movable,
            '✕': s is not None,
        }

    def update_state(self):
        """Only enables the buttons that can do something with the current selection."""

        usable = self._usable()
        for text, button in self.buttons.items():
            button.config(state=tk.NORMAL if usable.get(text, True) else tk.DISABLED)

    def show_menu(self, event):
        """Shows what can be done with the current selection, at the mouse."""

        s = self.view.tree.selected
        usable = self._usable()
        self.menu.delete(0, tk.END)
        if s is None:
            self.menu.add_command(label='Add step', command=self.add_step)
            self.menu.add_command(label='Add routine', command=self.add_routine)
        elif s.command is None:
            if s.routine is not None:
                self.menu.add_command(label='Add step inside', command=self.add_step)
                self.menu.add_command(label='Add routine inside', command=self.add_routine)
            else:
                self.menu.add_command(label='Add step after', command=self.add_step)
            if s.option is not None or s.routine is None:
                self.menu.add_command(label='Add routine after',
                                      command=lambda: self.add_routine(inside=False))
            if usable['+ Branch']:
                self.menu.add_command(label='Add branch', command=self.add_branch)
        if s is not None:
            if usable['▲']:
                self.menu.add_separator()
                self.menu.add_command(label='Move up', command=lambda: self.move('up'))
                self.menu.add_command(label='Move down', command=lambda: self.move('down'))
            self.menu.add_separator()
            self.menu.add_command(label='Delete', command=self.delete)
        self.menu.tk_popup(event.x_root, event.y_root)

    def add_step(self):
        """Opens the form for a new step, which goes into the selected Routine or after the selected step."""

        if config.bot.command_book is None:
            print('[!] Load a command book before adding steps.')
            return
        self.view.editor.create_add_prompt()

    def add_routine(self, inside=True):
        """
        Adds an empty Routine into the selected one, or after it if INSIDE is False. If a step is
        selected, it goes after that and the Routines that follow, so that several of them end up in
        the order in which they are added. If nothing is selected, it goes to the end.
        """

        s = self.view.tree.selected
        routine, i = self.view.tree.insert_place(inside)
        if s is not None and s.routine is None and s.exists():
            while i < len(routine.steps) and isinstance(routine.steps[i], Branch):
                i += 1
        config.routine.insert_branch(routine, i)

    def add_branch(self):
        """Adds an empty Routine next to the selected one, so that one of them is picked by weight."""

        s = self.view.tree.selected
        config.routine.add_option(s.branch)
        self.view.select(s)         # Its weight is different now

    def drop(self, selection, routine, i):
        """Moves what is selected by SELECTION into ROUTINE, in front of the step at index I."""

        if selection.option is None:
            config.routine.move(selection.component, routine, i)
        else:
            branch, option = selection.option
            moved = config.routine.move_option(branch, option, routine, i)
            if moved is None:
                print('[!] A routine cannot be moved into itself.')
                return
            selection = Selection(option=(moved, option))
        self.view.select(selection)

    def move(self, direction):
        """
        Moves the selected step, Command or Routine in DIRECTION, within the Routine it is in. Those
        that branch from the same place move together.
        """

        s = self.view.tree.selected
        offset = -1 if direction == 'up' else 1
        if s.command is not None:
            config.routine.move_command(s.component, s.command, offset)
        else:
            config.routine.move_step(s.branch or s.component, offset)

    def delete(self):
        s = self.view.tree.selected
        routine = config.routine
        if s is None or not s.exists():
            return
        if s.command is None and (s.branch is not None or s.routine is not None):
            routines = [s.routine] if s.routine is not None else list(s.branch.weights)
            if any(r.steps for r in routines):
                if not askyesno(title='Delete', message='This also deletes everything in it. Continue?',
                                icon='warning'):
                    return
        if s.command is not None:
            routine.delete_command(s.component, s.command)
        elif s.option is not None:
            routine.delete_option(*s.option)
        elif isinstance(s.component, Branch):
            routine.delete_branch(s.component)
        elif isinstance(s.component, Routine):
            routine.delete_routine(s.component)
        else:
            routine.delete_component(s.component)
        self.view.select(None)
