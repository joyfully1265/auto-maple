"""Lets the user edit whatever is selected in the routine."""

from src.common import config, settings
import inspect
import tkinter as tk
from tkinter import ttk
from src.routine.components import Point, Branch, Command, Routine, Setting
from src.gui.interfaces import Frame, LabelFrame
from src.gui.view.tree import Selection


# Units shown next to argument names in the Editor. Only the label changes: the names
# saved in routine files stay the same.
UNITS = {
    'interval': 's',
    'duration': 's',
    'distance': 'minimap widths',
    'delay': 'ms',
}


# Drop-down choices for direction, by the validator the Component applies to it
DIRECTION_CHOICES = (
    ('validate_horizontal_arrows(direction)', ('left', 'right')),
    ('validate_arrows(direction)', ('up', 'down', 'left', 'right')),
)
FACING = '(facing direction)'       # Shown for an optional direction left unset (None)


def direction_choices(component):
    """
    Returns the directions COMPONENT's constructor accepts, with FACING first if direction
    is optional, or None if they cannot be told from its source.
    """

    try:
        source = inspect.getsource(component.__init__)
    except (OSError, TypeError):
        return None
    for call, choices in DIRECTION_CHOICES:
        if call in source:
            sig = inspect.signature(component.__init__)
            param = sig.parameters.get('direction')
            if param is not None and param.default is None:
                return (FACING,) + choices
            return choices
    return None


def argument_choices(component, key):
    """
    Returns the drop-down choices for argument KEY of COMPONENT, or None if it takes free
    text. A Component can offer its own choices by defining a CHOICES dictionary that maps
    argument names to the accepted values.
    """

    if component is None:
        return None
    choices = getattr(component, 'CHOICES', {}).get(key)
    if choices is None and key == 'direction':
        return direction_choices(component)
    return choices


def is_boolean(component, key):
    """Returns True if COMPONENT's constructor validates KEY as a boolean."""

    try:
        return f'validate_boolean({key})' in inspect.getsource(component.__init__)
    except (OSError, TypeError):
        return False


class _ChoiceVar(tk.StringVar):
    """A StringVar whose FACING choice reads back as None, which leaves direction unset."""

    def get(self):
        value = super().get()
        return None if value == FACING else value


# Units of the settings a Setting can change, shown next to its value
SETTING_UNITS = {
    'adjust_tolerance': 'minimap widths',
    'buff_cooldown': 's',
}
BOOLEAN_CHOICES = ('True', 'False')


class Editor(LabelFrame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Editor', **kwargs)

        self.columnconfigure(0, minsize=350)

        self.vars = {}
        self.contents = None
        self.keeps_form = False
        self.create_default_state()

    def keep_form(self, keep):
        """Sets whether the current form stays when a Point is selected."""

        self.keeps_form = keep

    def reset(self):
        """Resets the Editor UI to its default state."""

        self.contents.destroy()
        self.create_default_state()

    def create_default_state(self):
        self.vars = {}

        self.contents = Frame(self)
        self.contents.grid(row=0, column=0, sticky=tk.EW, padx=5)

        title = tk.Entry(self.contents, justify=tk.CENTER)
        title.pack(expand=True, fill='x', pady=(5, 2))
        title.insert(0, 'Nothing selected')
        title.config(state=tk.DISABLED)

        self.create_disabled_entry()

    def create_disabled_entry(self):
        row = Frame(self.contents, highlightthickness=0)
        row.pack(expand=True, fill='x')

        label = tk.Entry(row)
        label.pack(side=tk.LEFT, expand=True, fill='x')
        label.config(state=tk.DISABLED)

        entry = tk.Entry(row)
        entry.pack(side=tk.RIGHT, expand=True, fill='x')
        entry.config(state=tk.DISABLED)

    def create_entry(self, key, value, component=None, unit=None):
        """
        Creates an input row for a single Component attribute. KEY is the name
        of the attribute while VALUE is its currently assigned value. An argument that
        COMPONENT accepts only certain values for gets a drop-down instead of free text. UNIT is
        shown next to KEY, by default the usual one of an argument called KEY.
        """

        row = Frame(self.contents, highlightthickness=0)
        row.pack(expand=True, fill='x')
        self._fill_row(row, key, value, component, unit)
        if component is Setting and key == 'value' and 'target' in self.vars:
            # What value takes depends on the chosen setting: rebuild the row when it changes
            def on_target(*_):
                for child in row.winfo_children():
                    child.destroy()
                self._fill_row(row, key, self.vars[key].get(), component)
            self.vars['target'].trace_add('write', on_target)

    def _fill_row(self, row, key, value, component, unit=None):
        """Fills ROW with KEY's label and the widget that edits its VALUE."""

        unit = unit or UNITS.get(key)
        choices = argument_choices(component, key)
        boolean = component is not None and is_boolean(component, key)
        if component is Setting and key == 'value' and 'target' in self.vars:
            target = self.vars['target'].get()
            unit = SETTING_UNITS.get(target)
            if settings.SETTING_VALIDATORS.get(target) is settings.validate_tolerance:
                self._fill_tolerance(row, key, '' if str(value) in BOOLEAN_CHOICES else str(value))
                return
            if settings.SETTING_VALIDATORS.get(target) is settings.validate_boolean:
                choices = BOOLEAN_CHOICES
                try:
                    value = str(settings.validate_boolean(str(value)))
                except ValueError:
                    value = 'False'
            elif str(value) in BOOLEAN_CHOICES or 'x' in str(value):
                value = ''                  # Left over from record_layout or move_tolerance
        if boolean:
            try:
                value = settings.validate_boolean(str(value))
            except ValueError:
                pass
            self.vars[key] = tk.StringVar(value=str(value))
        elif choices is not None:
            if value is None:
                value = FACING if FACING in choices else choices[0]
            elif str(value).lower() in choices:
                value = str(value).lower()
            self.vars[key] = _ChoiceVar(value=str(value))
        else:
            self.vars[key] = tk.StringVar(value=str(value))

        label = tk.Entry(row)
        label.pack(side=tk.LEFT, expand=True, fill='x')
        label.insert(0, f'{key} ({unit})' if unit else key)
        label.config(state=tk.DISABLED)

        if boolean:
            entry = tk.Checkbutton(row, variable=self.vars[key], onvalue='True',
                                   offvalue='False', anchor='w')
        elif choices is not None:
            entry = ttk.Combobox(row, textvariable=self.vars[key], values=choices,
                                 state='readonly', width=18)
        else:
            entry = tk.Entry(row, textvariable=self.vars[key])
        entry.pack(side=tk.RIGHT, expand=True, fill='x')

    def _fill_tolerance(self, row, key, value):
        """
        Fills ROW with a width and a height box that together edit VALUE, such as '0.1x0.05'.
        If both are the same, only that one number is saved.
        """

        width, _, height = value.lower().partition('x')
        width = tk.StringVar(value=width.strip())
        height = tk.StringVar(value=height.strip() or width.get())
        self.vars[key] = combined = tk.StringVar(value=value)

        def on_edit(*_):
            w, h = width.get().strip(), height.get().strip()
            combined.set(w if w == h else f'{w}x{h}')

        for name, var in (('width', width), ('height', height)):
            var.trace_add('write', on_edit)
            line = Frame(row, highlightthickness=0)
            line.pack(expand=True, fill='x')
            label = tk.Entry(line)
            label.pack(side=tk.LEFT, expand=True, fill='x')
            label.insert(0, f'{name} (each side)')
            label.config(state=tk.DISABLED)
            tk.Entry(line, textvariable=var).pack(side=tk.RIGHT, expand=True, fill='x')

    def create_position_button(self):
        """
        If the Component being edited has x and y, adds a button that fills them in with
        the player's current position. Only fills the fields: Add or Save still applies them.
        """

        if 'x' not in self.vars or 'y' not in self.vars:
            return
        message = tk.StringVar()

        def fill():
            capture = config.capture
            minimap = capture.minimap if capture is not None else None
            if not minimap or not minimap.get('player_found', False):
                message.set('Player not found on the minimap')
                return
            x, y = minimap['player_pos']
            self.vars['x'].set('{:.3f}'.format(x))
            self.vars['y'].set('{:.3f}'.format(y))
            message.set('')

        tk.Button(self.contents, text='Use current position', command=fill).pack(pady=(5, 0))
        tk.Label(self.contents, textvariable=message, fg='red').pack()

    def create_edit_ui(self, arr, i, func):
        """
        Creates a UI to edit existing routine Components.
        :param arr:     List of Components to choose from.
        :param i:       The index to choose.
        :param func:    When called, creates a function that can be bound to the button.
        :return:        None
        """

        self.keep_form(False)
        self.contents.destroy()
        self.vars = {}
        self.contents = Frame(self)
        self.contents.grid(row=0, column=0, sticky=tk.EW, padx=5)

        title = tk.Entry(self.contents, justify=tk.CENTER)
        title.pack(expand=True, fill='x', pady=(5, 2))
        title.insert(0, f"Editing {arr[i].__class__.__name__}")
        title.config(state=tk.DISABLED)

        if len(arr[i].kwargs) > 0:
            for key, value in arr[i].kwargs.items():
                self.create_entry(key, value, arr[i].__class__)
            self.create_position_button()
            button = tk.Button(self.contents, text='Save', command=func(arr, i, self.vars))
            button.pack(pady=5)
            self._save_on_return()
        else:
            self.create_disabled_entry()

    def _selected_point(self):
        """Returns the Point that is selected, or that the selected Command is in, or None."""

        s = self.parent.tree.selected
        if s is None or not s.exists() or not isinstance(s.component, Point):
            return None
        return s.component

    def _addable_components(self):
        """Returns the Components that can be added now by name: some Commands need a selected Point."""

        options = config.routine.get_all_components()
        if self._selected_point() is None:
            options = {name: c for name, c in options.items() if Routine.accepts(c)}
        return options

    def create_add_prompt(self):
        """Creates a UI that asks the user to select a class to create, of those that can be added."""

        self.contents.destroy()
        self.vars = {}
        self.contents = Frame(self)
        self.contents.grid(row=0, column=0, sticky=tk.EW, padx=5)

        title = tk.Entry(self.contents, justify=tk.CENTER)
        title.pack(expand=True, fill='x', pady=(5, 2))
        title.insert(0, f"Creating new ...")
        title.config(state=tk.DISABLED)

        options = self._addable_components()
        var = tk.StringVar(value=tuple(options.keys()))

        def update_search(*_):
            value = input_var.get().strip().lower()
            if value == '':
                var.set(tuple(options.keys()))
            else:
                new_options = []
                for key in options:
                    if key.lower().startswith(value):
                        new_options.append(key)
                var.set(new_options)

        def on_entry_return(e):
            value = e.widget.get().strip().lower()
            if value in options:
                self.create_add_ui(options[value], sticky=True)
            else:
                print(f"[!] '{value}' cannot be added here.")

        def on_entry_down(_):
            display.focus()
            display.selection_set(0)

        def on_display_submit(e):
            w = e.widget
            selects = w.curselection()
            if len(selects) > 0:
                value = w.get(int(selects[0]))
                if value in options:
                    self.create_add_ui(options[value], sticky=True)

        def on_display_up(e):
            selects = e.widget.curselection()
            if len(selects) > 0 and int(selects[0]) == 0:
                user_input.focus()

        # Search bar
        input_var = tk.StringVar()
        user_input = tk.Entry(self.contents, textvariable=input_var)
        user_input.pack(expand=True, fill='x')
        user_input.insert(0, 'Search for a component')
        user_input.bind('<FocusIn>', lambda _: user_input.selection_range(0, 'end'))
        user_input.bind('<Return>', on_entry_return)
        user_input.bind('<Down>', on_entry_down)
        input_var.trace('w', update_search)         # Show filtered results in real time
        user_input.focus()

        # Display search results
        results = Frame(self.contents)
        results.pack(expand=True, fill='both', pady=(1, 0))

        scroll = tk.Scrollbar(results)
        scroll.pack(side=tk.RIGHT, fill='both')

        display = tk.Listbox(results, listvariable=var,
                             activestyle='none',
                             yscrollcommand=scroll.set)
        display.bind('<Double-1>', on_display_submit)
        display.bind('<Return>', on_display_submit)
        display.bind('<Up>', on_display_up)
        display.pack(side=tk.LEFT, expand=True, fill='both')

        scroll.config(command=display.yview)

    def create_add_ui(self, component, sticky=False, kwargs=None):
        """
        Creates a UI that edits the parameters of a new COMPONENT instance, and allows
        the user to add this newly created Component to the current routine.
        :param component:   The class to create an instance of.
        :param sticky:      If True, adds a Cancel button, and selecting a Point for a new
                            Command keeps this UI. Any other selection opens its edit UI.
        :param kwargs:      Custom arguments for the new object.
        :return:            None
        """

        # A new Command goes to the selected Point, so selecting one must not overwrite this UI
        self.keep_form(sticky and issubclass(component, Command))

        self.contents.destroy()
        self.vars = {}
        self.contents = Frame(self)
        self.contents.grid(row=0, column=0, sticky=tk.EW, padx=5)

        title = tk.Entry(self.contents, justify=tk.CENTER)
        title.pack(expand=True, fill='x', pady=(5, 2))
        title.insert(0, f"Creating new {component.__name__}")
        title.config(state=tk.DISABLED)

        sig = inspect.getfullargspec(component.__init__)
        if sig.defaults is None:
            diff = len(sig.args)
        else:
            diff = len(sig.args) - len(sig.defaults)

        # Populate args
        if kwargs is None:
            kwargs = {}
        for i in range(diff):
            arg = sig.args[i]
            if arg != 'self' and arg not in kwargs:
                kwargs[sig.args[i]] = ''

        # Populate kwargs
        for i in range(diff, len(sig.args)):
            kwargs[sig.args[i]] = sig.defaults[i-diff]

        if len(kwargs) > 0:
            for key, value in kwargs.items():
                self.create_entry(key, value, component)
            self.create_position_button()
        else:
            self.create_disabled_entry()

        controls = Frame(self.contents)
        controls.pack(expand=True, fill='x')

        add_button = tk.Button(controls, text='Add', command=self.add(component))
        if sticky:          # Only create 'cancel' button if stickied
            add_button.pack(side=tk.RIGHT, pady=5)
            cancel_button = tk.Button(controls, text='Cancel', command=self.cancel, takefocus=False)
            cancel_button.pack(side=tk.LEFT, pady=5)
        else:
            add_button.pack(pady=5)

    def cancel(self):
        """Button callback that exits the current Component creation UI."""

        self.keep_form(False)
        self.update_display()

    def update_display(self):
        """Displays an edit UI for the current selection, or the default UI if it has none."""

        s = self.parent.tree.selected
        if s is None:
            self.reset()
        elif s.routine is not None:
            self._create_routine_form(s)
        elif isinstance(s.component, Branch):
            # Routines without a name are called by their place, counted from the top
            labels = [r.label or f'({i})' for i, r in enumerate(s.component.weights, 1)]
            weights = dict(zip(labels, s.component.weights.values()))
            self.create_form('Editing weights', weights, self.save_weights, percentages=weights)
        elif s.command is not None:
            self.create_edit_ui(s.component.commands, s.component.commands.index(s.command),
                                self.save_component)
        else:
            routine, i = config.routine.find(s.component)
            self.create_edit_ui(routine.steps, i, self.save_component)

    def _create_routine_form(self, s):
        values = {'name': s.routine.label}
        if s.branch is not None and len(s.branch.weights) > 1:
            values['weight'] = s.branch.weights[s.routine]
        values.update(interval=f'{s.routine.interval:g}', duration=f'{s.routine.duration:g}')
        self.create_form('Editing Routine', values, self.save_routine, percentages=('weight',))

    def create_form(self, title, values, save, percentages=()):
        """
        Creates a UI with a TITLE to edit VALUES, a dictionary, and to SAVE them with a button.
        PERCENTAGES are the keys of the values that are in percent.
        """

        self.contents.destroy()
        self.vars = {}
        self.contents = Frame(self)
        self.contents.grid(row=0, column=0, sticky=tk.EW, padx=5)

        entry = tk.Entry(self.contents, justify=tk.CENTER)
        entry.pack(expand=True, fill='x', pady=(5, 2))
        entry.insert(0, title)
        entry.config(state=tk.DISABLED)

        for key, value in values.items():
            self.create_entry(key, value, unit='%' if key in percentages else None)
        tk.Button(self.contents, text='Save', command=save).pack(pady=5)
        self._save_on_return()

    def _save_on_return(self):
        """Lets the user save the form with the Enter key."""

        children = self.contents.winfo_children()
        button = next((w for w in children if isinstance(w, tk.Button) and w['text'] == 'Save'), None)
        if button is not None:
            for widget in [w for row in children for w in row.winfo_children()]:
                widget.bind('<Return>', lambda _: button.invoke())

    def save_component(self, *_):
        """Returns a Button callback that saves the form to the selected Component or Command."""

        s = self.parent.tree.selected

        def f():
            new_kwargs = {k: v.get() for k, v in self.vars.items()}
            config.routine.update_component(s.command or s.component, new_kwargs)
            self.update_display()
        return f

    def save_weights(self):
        branch = self.parent.tree.selected.component
        if self._save_weights(branch, dict(zip(branch.weights, (v.get() for v in self.vars.values())))):
            self.update_display()

    def save_routine(self):
        s = self.parent.tree.selected
        new = {key: var.get().strip() for key, var in self.vars.items()}
        weight = new.pop('weight', None)
        config.routine.update_component(s.routine, new)
        if s.option is None:
            self.update_display()
            return
        branch, routine = s.option
        if config.routine.find(branch) is None or routine not in branch.weights:
            branch = config.routine.branch_to(routine)  # It got an interval, so it is on its own now
        elif weight is not None and not self._save_weights(branch, {routine: weight}):
            return
        self.parent.select(Selection(option=(branch, routine)))

    @staticmethod
    def _save_weights(branch, weights):
        """
        Gives BRANCH the WEIGHTS that are new, and lets its other options share the rest.
        :return:    Whether the weights are valid.
        """

        changed = {r: w for r, w in weights.items() if w.strip() != str(branch.weights[r])}
        try:
            if changed:
                config.routine.change_weights(branch, changed)
            return True
        except ValueError as e:
            print('[!] Found invalid weights, use whole percentages from 1 that add up to 100:')
            print(f"{' ' * 4} -  {e}")
            return False

    def add(self, component):
        """
        Returns a Button callback that adds the current Component after the selected one, or a
        Command to the selected Point. Without one, a Command that works anywhere is added like other
        Components. The form stays, so another can be added straight away.
        """

        def f():
            new_kwargs = {k: v.get() for k, v in self.vars.items()}
            canvas = self.parent.tree
            try:
                obj = component(**new_kwargs)
            except (ValueError, TypeError) as e:
                print(f"[!] Found invalid arguments for '{component.__name__}':")
                print(f"{' ' * 4} -  {e}")
                return

            point = self._selected_point()
            if isinstance(obj, Command) and point is not None:
                config.routine.append_command(point, obj)
            elif not Routine.accepts(component):
                print('[!] Error while adding Command: no Point is currently selected.')
            else:
                config.routine.insert_component(*canvas.insert_place(), obj)
                canvas.selected = Selection(component=obj)      # The next one goes after it
        return f
