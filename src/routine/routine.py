"""The routine that is loaded: its steps, its file, its layout and what of it is running."""

from src.common import config, hooks, log, settings, utils
import csv
import math
import random
import time
from collections import namedtuple
from os.path import splitext, basename
from src.routine.components import Point, Label, Goto, Setting, Routine, Branch, Command, SYMBOLS, \
    FREE, log_timers_start, log_timers_end
from src.routine.layout import Layout


def update(func):
    """
    Decorator function that redraws the routine after all mutative MainRoutine operations. A
    routine that is running goes on with the same Component, even if that moved.
    """

    def f(self, *args, **kwargs):
        runs = self.runs
        steps = [(run, run.step) for run in runs] if runs[0].entered else []
        result = func(self, *args, **kwargs)
        if self.runs is runs:
            self._keep_place(steps)
        self._find_labels()
        config.gui.view.stale = True
        return result
    return f


def dirty(func):
    """Decorator function that sets the dirty bit for mutative MainRoutine operations."""

    def f(self, *args, **kwargs):
        result = func(self, *args, **kwargs)
        self.dirty = True
        return result
    return f


# The step that is executed, the Routine it is in, and for everything that went ahead of its turn,
# the step it went after
Progress = namedtuple('Progress', ('component', 'routine', 'origins'))


class Run:
    """A Routine, or a Point with an interval, that has started and not ended yet."""

    def __init__(self, routine, point=None, limit=math.inf, branch=None, ahead=False):
        """
        :param routine:     The Routine that is running, or that POINT is in.
        :param point:       The Point, if only that is running.
        :param limit:       When the routine around it has to end, as a time.
        :param branch:      The Branch that led here.
        :param ahead:       Whether this went ahead of its turn. The routine around it then goes on
                            with the step that was next, and otherwise with the one after that.
        """

        self.routine = routine
        self.point = point
        self.branch = branch
        self.ahead = ahead
        self.index = 0          # Of the current step, or None if that was deleted
        self.repeats = point is None and routine.duration > 0
        self.started_at = time.time()
        self.limit = min(limit, self.started_at + routine.duration) if self.repeats else limit
        self.entered = False
        self.order = None       # Only a Routine with a lower order can interrupt this one
        self.timed = None       # The Routine whose interval goes on when this ends
        self.settings = {}      # The settings to put back when this ends
        self.origin = None      # If this went ahead of its turn, the step it went after
        self.prioritized = []   # The Points that went ahead of their turn since the last step

    @property
    def step(self):
        """The current step, or None if there is none, such as before the first one."""

        if self.point is not None:
            return self.point
        if self.index is None or not 0 <= self.index < len(self.routine.steps):
            return None
        return self.routine.steps[self.index]


class MainRoutine(Routine):
    """
    The outermost Routine, which the bot runs and repeats forever. It is named after its file, and
    also has what only the outermost one needs: that file, its Layout, and what is running.
    """

    UNSAVED = 'untitled'

    def __init__(self):
        super().__init__(MainRoutine.UNSAVED)
        self.inner = []         # All other Routines, in the order of the file
        self.dirty = False
        self.path = ''
        self.labels = {}
        self.runs = [Run(self)]     # What is running, outermost first. Only the last one goes on
        self.layout = None      # config.layout can be that of another map for a while
        self.last_step = None   # The Component that was executed last, except for a Branch

    #############################
    #          Finding          #
    #############################
    @property
    def sequence(self):
        """All steps, also those of the inner Routines, in the order of the file."""

        return [c for routine in (self, *self.inner) for c in routine.steps]

    @property
    def current(self):
        """The step that is executed next, or that is being executed."""

        return self.runs[-1].step

    @property
    def index(self):
        """Where the current step is in the sequence."""

        current = self.current
        return 0 if current is None else self.sequence.index(current)

    def find(self, component):
        """Returns the Routine that COMPONENT is a step of and its index there, or None."""

        for routine in (self, *self.inner):
            if component in routine.steps:
                return routine, routine.steps.index(component)
        return None

    def named(self, name):
        """Returns the inner Routine called NAME, or None if there is none."""

        return next((routine for routine in self.inner if routine.name == name), None)

    def unused_name(self):
        """Returns a name for a Routine that the user did not give one. It is not shown."""

        number = 1
        while self.named(f'_{number}') is not None:
            number += 1
        return f'_{number}'

    def branch_to(self, routine):
        """Returns the first Branch that leads to ROUTINE, or None if there is none."""

        return next((c for c in self.sequence if isinstance(c, Branch) and routine in c.weights), None)

    #############################
    #          Editing          #
    #############################
    @dirty
    @update
    def set(self, steps):
        """Replaces everything with STEPS."""

        self.steps = steps
        self.inner = []

    @dirty
    @update
    def append_component(self, c):
        """Adds Component C to the end of the outermost steps."""

        self.steps.append(c)

    @dirty
    @update
    def insert_component(self, routine, i, c):
        """Inserts Component C into ROUTINE so that it ends up at index I."""

        routine.steps.insert(i, c)

    @dirty
    @update
    def insert_branch(self, routine, i):
        """
        Inserts a Branch into ROUTINE at index I that always runs the same new, empty Routine,
        until it gets more options.
        """

        routine.steps.insert(i, Branch({self._add_inner(): 100}))

    @dirty
    @update
    def add_option(self, branch):
        """Adds a new, empty Routine to the options of BRANCH, with an equal share."""

        branch.add_share(self._add_inner())

    @dirty
    @update
    def change_weights(self, branch, changed):
        """Changes the percentages of the options of BRANCH that are in CHANGED."""

        branch.change_weights(changed)

    @dirty
    @update
    def move(self, component, routine, i):
        """
        Moves COMPONENT into ROUTINE, in front of the step at index I. A Branch cannot move into a
        Routine that it leads to.
        :return:    Whether it moved.
        """

        if isinstance(component, Branch) and self._leads_to(component.weights, routine):
            return False
        source, before = self.find(component)
        source.steps.pop(before)
        routine.steps.insert(i - (source is routine and before < i), component)
        return True

    @dirty
    @update
    def move_option(self, branch, option, routine, i):
        """
        Moves the Routine OPTION of BRANCH into ROUTINE, in front of the step at index I, where it
        is not one of several any more. The others share its weight.
        :return:    The Branch that leads to it now, or None if it cannot move there.
        """

        if self._leads_to([option], routine):
            return None
        if len(branch.weights) == 1:
            self.move(branch, routine, i)
            return branch
        branch.set_weights({r: w for r, w in branch.weights.items() if r is not option})
        moved = Branch({option: 100})
        routine.steps.insert(i, moved)
        return moved

    @dirty
    @update
    def move_step(self, component, offset):
        """Moves COMPONENT by OFFSET, 1 or -1, within its Routine if possible."""

        steps = self.find(component)[0].steps
        _swap(steps, steps.index(component), offset)

    @dirty
    @update
    def delete_option(self, branch, option):
        """
        Removes the Routine OPTION from the options of BRANCH, and BRANCH itself if it was the
        last one. Routines that no other Branch leads to are deleted as well.
        """

        weights = {r: w for r, w in branch.weights.items() if r is not option}
        if weights:
            branch.set_weights(weights)
        else:
            self.find(branch)[0].steps.remove(branch)
        self._delete_unused([option])

    @dirty
    @update
    def delete_branch(self, branch):
        """Deletes BRANCH and the Routines that no other Branch leads to."""

        self.find(branch)[0].steps.remove(branch)
        self._delete_unused(list(branch.weights))

    @dirty
    @update
    def delete_routine(self, routine):
        """Deletes the inner ROUTINE, unless a Branch leads to it."""

        self._delete_unused([routine])

    @dirty
    @update
    def delete_component(self, component):
        self.find(component)[0].steps.remove(component)

    @update
    def update_component(self, component, new_kwargs):
        """Changes the arguments of COMPONENT, which can also be a Command or an inner Routine."""

        try:
            component.update(**new_kwargs)
            if isinstance(component, Routine):
                self._separate_timed()
            self.dirty = True
        except (ValueError, TypeError) as e:
            print(f"[!] Found invalid arguments for '{component.__class__.__name__}':")
            print(f"{' ' * 4} -  {e}")

    @dirty
    @update
    def append_command(self, point, c):
        """Appends Command object C to POINT."""

        point.commands.append(c)

    @dirty
    @update
    def move_command(self, point, command, offset):
        """Moves COMMAND by OFFSET, 1 or -1, within POINT if possible."""

        _swap(point.commands, point.commands.index(command), offset)

    @dirty
    @update
    def delete_command(self, point, command):
        point.commands.remove(command)

    def _add_inner(self):
        """Adds an empty inner Routine, and returns it."""

        routine = Routine(self.unused_name())
        self.inner.append(routine)
        return routine

    def _delete_unused(self, routines):
        """
        Deletes the ROUTINES that no Branch outside of them leads to, and then the ones that
        only those led to.
        """

        for routine in routines:
            if routine not in self.inner:
                continue
            if any(routine in branch.weights for other in (self, *self.inner) if other is not routine
                   for branch in other.branches()):
                continue
            self.inner.remove(routine)
            self._delete_unused([r for branch in routine.branches() for r in branch.weights])

    @staticmethod
    def _leads_to(routines, target):
        """Returns whether the Routine TARGET is one of ROUTINES, or inside them."""

        routines, seen = list(routines), set()
        while routines:
            routine = routines.pop()
            if routine is target:
                return True
            if routine not in seen:
                seen.add(routine)
                routines += [r for branch in routine.branches() for r in branch.weights]
        return False

    def _separate_timed(self):
        """
        Gives every Routine with an interval a Branch of its own, as it always gets a turn, and
        is not picked by weight.
        """

        for branch in [c for c in self.sequence if isinstance(c, Branch) and len(c.weights) > 1]:
            timed = [r for r in branch.weights if r.interval]
            if not timed:
                continue
            routine, i = self.find(branch)
            steps, options = routine.steps, list(branch.weights)
            others = {r: w for r, w in branch.weights.items() if r not in timed}
            if others:
                branch.set_weights(others)
                first = options.index(next(iter(others)))
            else:
                steps.pop(i)
                first = len(options)
            before = [Branch({r: 100}) for r in timed if options.index(r) < first]
            after = [Branch({r: 100}) for r in timed if options.index(r) > first]
            steps[i + bool(others):i + bool(others)] = after
            steps[i:i] = before

    def _find_labels(self):
        for c in self.sequence:
            if isinstance(c, Label):
                self.labels[c.label] = c

    #############################
    #          Running          #
    #############################
    @utils.run_if_enabled
    def step(self):
        """
        Goes on to the next Component. At the end of an inner Routine, that is its first one again
        until its duration is over, and then the one after the Branch that led to it. At the end
        of the outermost one, it is the first one.
        """

        if self.runs[0].entered:        # Otherwise the routine was restarted in the meantime
            self._go_on()
        hooks.emit('step', index=self.index)

    def _go_on(self):
        run = self.runs[-1]
        step = run.step
        if step is not None and not isinstance(step, Branch):
            self.last_step = step
        if isinstance(step, Point) and step.repeats(run.limit):
            run.prioritized = []
            return
        if run.point is not None:
            self._end_run()
            self.runs[-1].prioritized.append(run.point)
            self._return_from(run)
            return

        run.prioritized = []
        run.index += 1
        while run.index >= len(run.routine.steps):
            if run.routine is self:
                run.index = 0
                return
            time.sleep(0.01)            # Or a routine without Points would never rest
            if run.repeats and run.routine.steps and time.time() < run.limit:
                run.index = 0
                return
            self._end_run()
            if not self._return_from(run) or run.ahead:
                return
            run = self.runs[-1]
            run.index += 1

    def _return_from(self, run):
        """
        Starts over if the routine around RUN, which has ended, cannot go on where it was: that step
        was deleted, or a Goto led out of it.
        :return:    Whether it can go on.
        """

        if self.runs[-1].step is None or (run.branch is None and not run.ahead):
            self._start_over()
            return False
        return True

    def follow(self, branch):
        """
        Starts the Routine that BRANCH leads to, or one of them by weight, unless it has an interval
        that is not over yet. step() then goes on to its first Component.
        """

        options = {r: weight or 1 for r, weight in branch.weights.items() if weight or r.interval}
        if options:
            routine, = random.choices(list(options), list(options.values()))
            routine.waiting = False     # From now on, it can also run ahead of its turn
            if not routine.interval or (routine.is_due() and not self._is_running(routine)):
                parent = self.runs[-1]
                run = Run(routine, limit=parent.limit, branch=branch)
                run.index = -1          # step() goes on to the first one
                if routine.interval:
                    run.timed, run.order = routine, (len(self.runs) - 1, parent.index)
                self._log_start(run)
                self.runs.append(run)
                return
        time.sleep(0.01)                # Or a routine with only this Branch would never rest

    def jump(self, label):
        """Goes to LABEL, which can be in another Routine. step() then goes on after it."""

        place = self.find(label)
        if place is None:
            print(f"[!] Label '{label.label}' does not exist any more.")
        else:
            self._go_to(*place)

    def _go_to(self, routine, i):
        """
        Goes to the step at index I of ROUTINE. If that is around the one that is running, ends
        everything in it. If it is not running at all, it takes the place of the innermost one.
        """

        def is_running_in(run):
            return run.routine is routine and run.point is None

        if not any(is_running_in(run) for run in self.runs):
            run = self.runs[-1]
            if run.routine is self:
                run = Run(self, limit=run.limit)
                self.runs.append(run)
            run.routine = routine
            run.repeats = run.entered = False
        while not is_running_in(self.runs[-1]):
            left = self._end_run()
            step = self.runs[-1].step
            if left.ahead and isinstance(step, Point):
                step.ends_at = None
        self.runs[-1].index = i

    def hop_in(self):
        """
        Should be called before each Component is executed. If the interval of a Routine or a Point
        is over, that one goes first, and then the routine goes on where it was. Routines go before
        Points, and outer ones before inner ones. Both only count after their first turn. A Routine
        counts while the one around it is running, and a Point only while the Routine it is in is
        not waiting for another one.
        :return:    The Routine or the Point, or None if nothing is due.
        """

        run = self.runs[-1]
        if not run.entered:
            run.entered = True
            if run.point is None:
                for _, routine in self._timed_routines(run):
                    routine.waiting = True
                for c in run.routine.steps:
                    if isinstance(c, Point):
                        c.waiting = True
        return self._hop_to_routine() or self._hop_to_point()

    def _hop_to_routine(self):
        for n, parent in enumerate(self.runs):
            if parent.limit <= time.time():
                continue        # It is about to end
            orders = [run.order for run in self.runs[n + 1:] if run.order is not None]
            for i, routine in self._timed_routines(parent):
                # The lowest order goes first: outer ones before inner ones, then from top to bottom
                order = n, i
                if routine.steps and not routine.waiting and routine.is_due() \
                        and not self._is_running(routine) and all(order < other for other in orders):
                    run = Run(routine, limit=parent.limit, ahead=True)
                    run.timed, run.order = routine, order
                    self._log_start(run)
                    self._start_ahead(run, n, i)
                    return routine
        return None

    def _hop_to_point(self):
        """
        Of the Points in the current Routine, the one that has been due for the longest goes
        first. Each gets only one turn between two steps, so that the routine still goes on if an
        interval is shorter than the time its Point takes.
        """

        parent = self.runs[-1]
        if parent.point is not None or parent.limit <= time.time():
            return None
        due = [(c.overdue(), -i) for i, c in enumerate(parent.routine.steps)
               if isinstance(c, Point) and not c.waiting and c not in parent.prioritized]
        late, i = max((d for d in due if d[0] is not None), default=(None, None))
        if late is None:
            return None
        point = parent.routine.steps[-i]
        run = Run(parent.routine, point=point, limit=parent.limit, ahead=True)
        self._start_ahead(run, len(self.runs) - 1, -i)
        return point

    def _start_ahead(self, run, n, i):
        """
        Starts RUN ahead of its turn, with the settings that are written above it, until it ends.
        :param n:   Which of the current runs it belongs to.
        :param i:   The index of the Point, or of the Branch that leads to the Routine, in that one.
        """

        above = []
        for outer in self.runs[:n]:
            if outer.point is None:
                above += outer.routine.steps[:outer.index or 0]
        above += self.runs[n].routine.steps[:i]
        run.settings = {key: getattr(settings, key) for key in settings.SETTING_VALIDATORS}
        for c in above:
            if isinstance(c, Setting):
                setattr(settings, c.key, c.value)
        parent = self.runs[-1]
        steps = parent.routine.steps if parent.point is None else [parent.point]
        run.origin = self.last_step if self.last_step in steps else parent.step
        self.runs.append(run)

    def progress(self):
        """
        Returns what is being executed as a Progress, or None between two steps, when a Branch
        picks a Routine.
        """

        component = self.current
        if component is None or isinstance(component, Branch):
            return None
        origins = tuple(run.origin for run in self.runs if run.origin is not None)
        return Progress(component, self.runs[-1].routine, origins)

    @staticmethod
    def _log_start(run):
        late = None if run.routine.due_at is None else run.started_at - run.routine.due_at
        log_timers_start(run.routine, run.routine.name, late)

    def _end_run(self):
        """Ends the innermost run."""

        run = self.runs.pop()
        if run.timed is not None or run.repeats:
            routine = run.timed or run.routine      # A Goto can have changed run.routine
            log_timers_end(routine, routine.name, time.time() - run.started_at)
        if run.timed is not None:
            run.timed.finish()
        for key, value in run.settings.items():
            setattr(settings, key, value)
        return run

    def _start_over(self):
        """Goes to the top of the routine."""

        self.runs = [Run(self)]
        self.last_step = None

    def _keep_place(self, steps):
        """
        Lets what is running go on where it was after the routine was edited.
        :param steps:   What is running and the step each was at, as (Run, step), outermost first.
        """

        for run, step in steps:
            if run.routine is not self and run.routine not in self.inner:
                self._start_over()
                return
            if run.point is not None or step is None:
                continue
            if step in run.routine.steps:
                run.index = run.routine.steps.index(step)
            elif run is not steps[-1][0]:
                run.index = None        # Once the run in it ends, the routine starts over
            elif (place := self.find(step)) is not None:
                self._go_to(*place)
            elif run.routine.steps:
                run.index = min(run.index, len(run.routine.steps) - 1)
            else:
                self._start_over()

    @staticmethod
    def _timed_routines(run):
        """
        Returns the Routines with an interval that RUN leads to, each with the index of its Branch.
        """

        if run.point is not None:
            return []
        return [(i, routine) for i, c in enumerate(run.routine.steps) if isinstance(c, Branch)
                for routine in c.weights if routine.interval]

    def _is_running(self, routine):
        return any(run.routine is routine and run.point is None for run in self.runs)

    #############################
    #           File            #
    #############################
    def save(self, file_path):
        """Encodes and saves the current routine at location PATH, and its Layout under the same name."""

        result = []
        for routine in (self, *self.inner):
            if routine is not self:
                result.append(routine.encode())
            for item in routine.steps:
                free = isinstance(item, Command)
                result.append(f'{FREE}, {item.encode()}' if free else item.encode())
                if isinstance(item, Point):
                    for c in item.commands:
                        result.append(' ' * 4 + c.encode())
        result.append('')

        with open(file_path, 'w') as file:
            file.write('\n'.join(result))
        self.dirty = False
        self.name = splitext(basename(file_path))[0]
        if self.layout is not None:
            self.layout.save_as(file_path)

        utils.print_separator()
        print(f"[~] Saved routine to '{basename(file_path)}'.")

    def records_layout(self):
        """Returns whether this routine turns record_layout on, even if it is not running."""

        return any(isinstance(c, Setting) and c.key == 'record_layout' and c.value for c in self.sequence)

    def restart(self):
        """
        Starts the routine as it is in the View tab from the top, with fresh counters and
        settings, without reading its file.
        """

        utils.print_separator()
        print('[~] Restarting the routine from the top.')
        log.timer('ROUTINE', 'restarts, so all intervals and durations start over')
        self._start_over()
        settings.reset()
        for c in self.sequence:
            if isinstance(c, Point):
                c.restart()
            if isinstance(c, Goto):
                c.counter = int(settings.validate_boolean(str(c.kwargs.get('skip', 'False'))))
                c.bind()
        for routine in self.inner:
            routine.reset()

    def clear(self):
        self._start_over()
        self.set([])
        self.dirty = False
        self.path = ''
        self.name = MainRoutine.UNSAVED
        self.layout = config.layout = Layout('')    # Unnamed until a routine file is loaded or saved
        config.recent_commands.clear()
        settings.reset()

        config.gui.view.cleared = True

    def load(self, file=None):
        """
        Attempts to load FILE into a sequence of Components. If no file path is provided, attempts to
        load the previous routine file.
        :param file:    The file's path.
        :return:        None
        """

        utils.print_separator()
        print(f"[~] Loading routine '{basename(file)}':")

        if not file:
            if self.path:
                file = self.path
                print(' *  File path not provided, using previously loaded routine')
            else:
                print('[!] File path not provided, no routine was previously loaded either')
                return False

        ext = splitext(file)[1]
        if ext != '.csv':
            print(f" !  '{ext}' is not a supported file extension.")
            return False

        self.clear()

        # Compile and Link
        self.compile(file)
        for c in self.sequence:
            if isinstance(c, Goto):
                c.bind()

        self.dirty = False
        self.path = file
        self.name = splitext(basename(file))[0]
        self.layout = config.layout = Layout.load(file)
        print(f" ~  Finished loading routine '{self.name}'.")

    def compile(self, file):
        """Adds everything in FILE to this routine. Lines that are not valid are left out."""

        self.labels = {}
        branches = []           # Each Branch, and the weights of its Routines by name
        routine, point = self, None
        with open(file, newline='') as f:
            for line, row in enumerate(csv.reader(f, skipinitialspace=True), 1):
                free = bool(row) and row[0].strip() == FREE
                result = self._eval(row[1:] if free else row, line)
                if result is None:
                    continue
                if free and not (isinstance(result, Command) and self.accepts(type(result))):
                    print(f" !  Line {line}: '{row[1]}' cannot be used with '{FREE}'.")
                elif isinstance(result, Command) and not free:
                    if point:
                        point.commands.append(result)
                    else:
                        print(f" !  Line {line}: Command '{result.id}' does not belong to a Point.")
                elif isinstance(result, Routine):
                    if self.named(result.name) is not None:
                        print(f" !  Line {line}: Routine '{result.name}' already exists.")
                        continue
                    self.inner.append(result)
                    routine, point = result, None       # Its commands need a Point of its own
                else:
                    if isinstance(result, dict):
                        branches.append((Branch({}), result))
                        result = branches[-1][0]
                    routine.steps.append(result)
                    if isinstance(result, Point):
                        point = result
        # A Branch can lead to a Routine that is further down, so only now all of them are known
        for branch, weights in branches:
            branch.set_weights({self._get_inner(name): weight for name, weight in weights.items()})
        self._separate_timed()
        self._find_labels()
        config.gui.view.stale = True

    def _get_inner(self, name):
        """Returns the inner Routine called NAME, which is a new, empty one if the file has none."""

        routine = self.named(name)
        if routine is None:
            print(f" !  Routine '{name}' does not exist, so it is empty.")
            routine = Routine(name)
            self.inner.append(routine)
        return routine

    def _eval(self, row, i):
        """
        Returns the Component in ROW, which is line I, or None if there is none. For a Branch, this
        returns the names and weights of its Routines instead, as they may not be loaded yet.
        """

        if row and isinstance(row, list):
            first, rest = row[0].lower(), row[1:]
            args, kwargs = utils.separate_args(rest)
            line_error = f' !  Line {i}: '

            if first in SYMBOLS:
                c = SYMBOLS[first]
            elif first in config.bot.command_book:
                c = config.bot.command_book[first]
            else:
                print(line_error + f"Command '{first}' does not exist.")
                return

            try:
                if c is Branch:
                    return Branch.parse(*args, **kwargs)
                obj = c(*args, **kwargs)
                if isinstance(obj, Label):
                    self.labels[obj.label] = obj
                return obj
            except (ValueError, TypeError) as e:
                print(line_error + f"Found invalid arguments for '{c.__name__}':")
                print(f"{' ' * 4} -  {e}")

    @staticmethod
    def get_all_components():
        """Returns a dictionary mapping all creatable Components to their names."""

        options = config.bot.command_book.dict.copy()
        for e in (Point, Label, Goto, Setting):
            options[e.__name__.lower()] = e
        return options

    def __len__(self):
        return len(self.steps)


def _swap(items, i, offset):
    """Swaps the one at index I of ITEMS with the one that is OFFSET further, if there is one."""

    if 0 <= i + offset < len(items):
        items[i], items[i + offset] = items[i + offset], items[i]
