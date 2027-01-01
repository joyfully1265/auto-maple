"""Draws the routine: what runs next is below, and one of several Routines is picked to the right."""

import tkinter as tk
from dataclasses import dataclass
from tkinter import font
from typing import Callable, Optional
from src.common import config
from src.gui.interfaces import Frame
from src.routine.components import Component, Point, Branch, Command, Routine, describe_times


@dataclass(frozen=True)
class Selection:
    """What is selected in the tree: a step, a command, a Routine, or the weights of a Branch."""

    component: Optional[Component] = None
    command: Optional[Component] = None     # One of COMPONENT's commands
    option: Optional[tuple] = None          # A Branch and a Routine it leads to

    @property
    def branch(self):
        """The Branch that is selected, or that leads to the selected Routine."""

        if self.option is not None:
            return self.option[0]
        return self.component if isinstance(self.component, Branch) else None

    @property
    def routine(self):
        """The Routine that is selected, or None."""

        if self.option is not None:
            return self.option[1]
        return self.component if isinstance(self.component, Routine) else None

    def exists(self):
        """Returns whether this is still a part of the routine."""

        component = self.component if self.option is None else self.option[0]
        return (component in config.routine.sequence or component in config.routine.inner) \
            and (self.command is None or self.command in component.commands) \
            and (self.option is None or self.option[1] in component.weights)


@dataclass
class Block:
    """A part of the drawing. DRAW takes its left, its top and the width it should fill."""

    width: int
    height: int
    draw: Callable


class Tree(Frame):
    MARGIN = 10                 # Around the drawing, and between a box and the boxes in it
    GAP = 10                    # Between two boxes
    ROW_HEIGHT = 20
    PADDING = 8                 # Between a box and its text
    MIN_WIDTH = 120
    MAX_TEXT = 300
    BRANCH_WIDTH = 80           # From a box to the ones it branches to
    MIN_SIZE = (450, 400)       # The size of the canvas follows the tree between these two
    MAX_SIZE = (1000, 600)
    SELECTED = '#ffd76a'
    RUNNING_ROUTINE = '#bfe3c6'
    RUNNING_STEP = '#8ec5ff'
    JUMPED_FROM = '#ffb066'     # A step after which something with an interval went first
    DRAG_DISTANCE = 6           # How far the mouse has to move until it drags what it clicked
    DROP_DISTANCE = 40          # How far from a gap something can be dropped into it

    def __init__(self, parent, on_select, on_drop, on_menu, on_delete, **kwargs):
        """
        :param on_select:   Called with the Selection that was clicked, or None.
        :param on_drop:     Called with the Selection that was dragged, and the Routine and the index
                            in it where it was dropped.
        :param on_menu:     Called with the event of a right click, after its Selection.
        :param on_delete:   Called when the Delete key is pressed.
        """

        super().__init__(parent, **kwargs)
        self.on_select = on_select
        self.on_drop = on_drop
        self.selected = None
        self.areas = []         # (left, top, right, bottom, Selection) of everything clickable
        self.gaps = []          # (left, right, y, Routine, index in it) of every place to drop something
        self.drawn = set()      # The Routines that are in the drawing
        self.cells = []         # The canvas item behind each part, and the Selection of that part
        self.progress = None    # What is highlighted, from MainRoutine.progress()
        self.pressed = None     # Where the mouse was pressed, and on which Selection

        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, bg='white', width=1, height=1, highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky=tk.NSEW)
        scroll_y = tk.Scrollbar(self, command=self.canvas.yview)
        scroll_y.grid(row=0, column=1, sticky=tk.NS)
        scroll_x = tk.Scrollbar(self, orient=tk.HORIZONTAL, command=self.canvas.xview)
        scroll_x.grid(row=1, column=0, sticky=tk.EW)
        self.canvas.config(xscrollcommand=scroll_x.set, yscrollcommand=scroll_y.set)

        def on_right_click(event):
            self._on_press(event)
            self.pressed = None
            on_menu(event)

        self.canvas.bind('<Button-1>', self._on_press)
        self.canvas.bind('<B1-Motion>', self._on_drag)
        self.canvas.bind('<ButtonRelease-1>', self._on_release)
        self.canvas.bind('<Button-3>', on_right_click)
        self.canvas.bind('<Delete>', lambda _: on_delete())
        self.canvas.bind('<MouseWheel>', lambda e: self.canvas.yview_scroll(-e.delta // 120, 'units'))
        self.canvas.bind('<Shift-MouseWheel>',
                         lambda e: self.canvas.xview_scroll(-e.delta // 120, 'units'))
        self.font = font.nametofont('TkDefaultFont')

    def insert_place(self, inside=True):
        """
        Returns where to insert a new Component, as a Routine and the index in it: at the end of the
        selected Routine, or after it if INSIDE is False, after the selected step, or at the end of
        the outermost Routine.
        """

        s = self.selected
        if s is not None and s.exists():
            if inside and s.routine is not None:
                return s.routine, len(s.routine.steps)
            place = config.routine.find(s.branch or s.component)
            if place is not None:
                return place[0], place[1] + 1
        return config.routine, len(config.routine.steps)

    #############################
    #          Drawing          #
    #############################
    def draw(self):
        """Draws the current routine."""

        if self.selected is not None and not self.selected.exists():
            self.selected = None
        self.canvas.delete('all')
        self.areas = []
        self.gaps = []
        self.drawn = set()
        self.cells = []

        x = y = Tree.MARGIN
        routine = config.routine
        if routine.steps:
            if routine.branches():
                block, margin = self._column(routine, ()), Tree.MARGIN
            else:
                block, margin = self._steps(routine), 0
            width, height = (size + 2 * margin for size in (block.width, block.height))
            self.canvas.create_rectangle(x, y, x + width, y + height)
            block.draw(x + margin, y + margin, block.width)
            y += height + Tree.GAP
        for inner in list(routine.inner):
            if inner not in self.drawn:
                block = self._box(inner, Selection(component=inner), (), ['Not used'])
                block.draw(x, y, block.width)
                y += block.height + Tree.GAP

        _, _, right, bottom = self.canvas.bbox('all') or (0, 0, 0, 0)
        size = right + Tree.MARGIN, bottom + Tree.MARGIN
        width, height = (min(max(s, low), high) for s, low, high
                         in zip(size, Tree.MIN_SIZE, Tree.MAX_SIZE))
        self.canvas.config(scrollregion=(0, 0, *size), width=width, height=height)

    def _box(self, routine, selection, path, notes=()):
        """
        Returns the Block of ROUTINE, with everything in it.
        :param selection:   What a click on its title selects.
        :param path:        The Routines it is in.
        :param notes:       More lines for its title.
        """

        self.drawn.add(routine)
        lines = ([routine.label] if routine.label else []) + describe_times(routine) + list(notes)
        content, margin = Block(0, 0, lambda *_: None), 0
        if routine in path:             # It leads to itself, so its steps are already there
            lines.append('Starts again')
        elif routine.branches():
            content, margin = self._column(routine, path + (routine,)), Tree.MARGIN
        else:
            content = self._steps(routine)
        lines = lines or ['']
        width = max([self._measure(text) for text in lines] + [content.width + 2 * margin])
        title_height = len(lines) * Tree.ROW_HEIGHT
        height = title_height + content.height + 2 * margin

        def draw(x, y, width):
            self.canvas.create_rectangle(x, y, x + width, y + height, fill='white')
            self.canvas.create_rectangle(x, y, x + width, y + title_height)
            self._add_cell(x, y, width, title_height, selection)
            for i, text in enumerate(lines):
                self._draw_text(x, y + i * Tree.ROW_HEIGHT, text)
            content.draw(x + margin, y + title_height + margin, width - 2 * margin)
        return Block(width, height, draw)

    @staticmethod
    def _describe(command):
        """Returns the text for COMMAND, such as 'Attack, left'."""

        kind, direction = (command.kwargs.get(key) for key in ('type', 'direction'))
        text = str(kind or command.id)
        if direction and direction != 'none':
            text += f', {direction}'
        return text

    def _steps(self, routine, start=0, end=None):
        """Returns the Block of the steps of ROUTINE from index START to END, without a Branch."""

        rows = []               # Text, Selection, and the index of the Component if it starts there
        steps = routine.steps[start:end]
        end = start + len(steps)
        for i, c in enumerate(steps, start):
            text = self._describe(c) if isinstance(c, Command) else str(c).strip().removeprefix('* ')
            rows.append((text, Selection(component=c), i))
            for command in c.commands if isinstance(c, Point) else ():
                rows.append((' ' * 6 + self._describe(command),
                             Selection(component=c, command=command), None))
        width = max([self._measure(text) for text, _, _ in rows], default=Tree.MIN_WIDTH)
        height = max(1, len(rows)) * Tree.ROW_HEIGHT      # An empty Routine has room for a step

        def draw(x, y, width):
            for text, selection, i in rows:
                if i is not None:
                    self.gaps.append((x, x + width, y, routine, i))
                self._add_cell(x, y, width, Tree.ROW_HEIGHT, selection)
                self._draw_text(x, y, text)
                y += Tree.ROW_HEIGHT
            self.gaps.append((x, x + width, y, routine, end))
        return Block(width, height, draw)

    def _column(self, routine, path):
        """
        Returns the Block of the steps of ROUTINE: one below the other, except for a Branch to
        several Routines, which are to the right of the Component above it.
        :param path:    The Routines it is in, and ROUTINE itself unless it is the outermost one.
        """

        steps = list(routine.steps)
        left = []               # (top, Block, index of the first Component, and after the last)
        branches = []           # (top of its line, Branch, [(top, Block)] of its Routines)
        dots = []               # (top, Branch) of those without anything above
        y = bottom = 0          # Of the left side, and of the Routines to the right
        beside = None           # The height of the line to a Branch from what is above it
        i = 0
        while i < len(steps):
            c = steps[i]
            if self._is_choice(c):
                if beside is None:
                    y = max(y, bottom)
                    dots.append((y, c))
                    beside = y + Tree.ROW_HEIGHT // 2
                    y += Tree.ROW_HEIGHT + Tree.GAP
                top = max(bottom, beside - Tree.ROW_HEIGHT // 2)
                options = []
                for option in c.weights:
                    block = self._box(option, Selection(option=(c, option)), path)
                    options.append((top, block))
                    top += block.height + Tree.GAP
                branches.append((beside, c, options))
                bottom, beside = top, None
                y += Tree.ROW_HEIGHT      # Room to drop something after the Branch
                i += 1
                continue
            start = i
            if isinstance(c, Branch):
                option, = c.weights
                block = self._box(option, Selection(option=(c, option)), path)
                i += 1
            else:
                while i < len(steps) and not isinstance(steps[i], Branch):
                    i += 1
                block = self._steps(routine, start, i)
            if i < len(steps) and self._is_choice(steps[i]):
                # Its lines start here, so they must not run into those of the Branch before it
                y = max(y, bottom - block.height + Tree.ROW_HEIGHT)
            left.append((y, block, start, i))
            beside = y + block.height - Tree.ROW_HEIGHT // 2
            y += block.height + Tree.GAP

        left_width = max([block.width for _, block, _, _ in left], default=Tree.MIN_WIDTH)
        width = left_width
        if branches:
            width += Tree.BRANCH_WIDTH + max(b.width for _, _, options in branches for _, b in options)
        height = max(y, bottom) - Tree.GAP
        last = y - Tree.GAP // 2

        def draw(x, y, _):
            for top, block, start, end in left:
                self.canvas.create_rectangle(x, y + top, x + left_width, y + top + block.height)
                # Halfway to the next box, as the end of a Routine is a gap too
                self.gaps.append((x, x + left_width, y + top - Tree.GAP // 2, routine, start))
                block.draw(x, y + top, left_width)
                self.gaps.append((x, x + left_width, y + top + block.height + Tree.GAP // 2,
                                  routine, end))
            self.gaps.append((x, x + left_width, y + last, routine, len(steps)))
            for top, branch in dots:
                self._draw_dot(x + left_width, y + top, Selection(component=branch))
                self.gaps.append((x, x + left_width, y + top, routine, steps.index(branch)))
            for beside, branch, options in branches:
                self._draw_branch(x + left_width, y + beside, branch, [(y + t, b) for t, b in options])
        return Block(width, height, draw)

    def _draw_dot(self, x, y, selection):
        """Draws where a Branch starts that has nothing above it. X is its right side."""

        size = Tree.ROW_HEIGHT // 2
        top = y + size // 2
        fill = Tree.SELECTED if selection == self.selected else 'black'
        self.canvas.create_oval(x - size, top, x, top + size, fill=fill)
        self.areas.append((x - 2 * size, y, x, y + Tree.ROW_HEIGHT, selection))

    def _draw_branch(self, x, y, branch, options):
        """
        Draws the lines from X, Y to OPTIONS, the tops and Blocks of what BRANCH leads to, with its
        weights, and then those.
        """

        selection = Selection(component=branch)
        left = x + Tree.BRANCH_WIDTH
        middle = x + Tree.BRANCH_WIDTH // 4
        for (top, block), weight in zip(options, branch.weights.values()):
            end = top + Tree.ROW_HEIGHT // 2
            self.canvas.create_line(x, y, middle, y, middle, end, left, end, arrow=tk.LAST)
            area = middle + 4, end - Tree.ROW_HEIGHT + 2, left - 12, end - 1
            if selection == self.selected:
                self.canvas.create_rectangle(*area, fill=Tree.SELECTED, width=0)
            self.areas.append((*area, selection))
            self.canvas.create_text((area[0] + area[2]) // 2, (area[1] + area[3]) // 2,
                                    text=f'{weight}%', font=self.font)
            block.draw(left, top, block.width)

    def _add_cell(self, x, y, width, height, selection):
        """Adds a clickable part, with a background that is inside the lines around it."""

        item = self.canvas.create_rectangle(x + 1, y + 1, x + width, y + height, width=0,
                                            fill=self._color(selection))
        self.cells.append((item, selection))
        self.areas.append((x, y, x + width, y + height, selection))

    def _color(self, selection):
        """Returns the color of the part for SELECTION: that of what is running goes first."""

        if self.progress is not None and selection.command is None:
            component, routine, origins = self.progress
            if selection.routine is not None:
                if selection.routine is routine:
                    return Tree.RUNNING_ROUTINE
            elif selection.component is component:
                return Tree.RUNNING_STEP
            elif selection.component in origins:
                return Tree.JUMPED_FROM
        return Tree.SELECTED if selection == self.selected else 'white'

    def show_progress(self, progress):
        """Highlights PROGRESS, from MainRoutine.progress(), or nothing if it is None."""

        if progress == self.progress:
            return
        self.progress = progress
        for item, selection in self.cells:
            self.canvas.itemconfig(item, fill=self._color(selection))
        if progress is not None and self.pressed is None:
            self._scroll_to(progress.component)

    def _scroll_to(self, component):
        """Scrolls as little as needed to make the step COMPONENT visible."""

        area = next((a for a in self.areas if a[4].component is component), None)
        if area is None:
            return
        size = [float(v) for v in self.canvas.cget('scrollregion').split()][2:]
        for low, high, position, visible, total, move in (
                (area[0], area[2], self.canvas.canvasx(0), self.canvas.winfo_width(), size[0],
                 self.canvas.xview_moveto),
                (area[1], area[3], self.canvas.canvasy(0), self.canvas.winfo_height(), size[1],
                 self.canvas.yview_moveto)):
            if low < position:
                move((low - Tree.MARGIN) / total)
            elif high > position + visible:
                move((high + Tree.MARGIN - visible) / total)

    @staticmethod
    def _is_choice(component):
        """Returns whether COMPONENT is a Branch to several Routines."""

        return isinstance(component, Branch) and len(component.weights) > 1

    def _measure(self, text):
        """Returns the width of a box with TEXT in it."""

        width = min(self.font.measure(text), Tree.MAX_TEXT) + 2 * Tree.PADDING
        return max(width, Tree.MIN_WIDTH)

    def _draw_text(self, x, y, text):
        """Draws a row of TEXT, shortened if it is too long."""

        if self.font.measure(text) > Tree.MAX_TEXT:
            while text and self.font.measure(text + '…') > Tree.MAX_TEXT:
                text = text[:-1]
            text += '…'
        self.canvas.create_text(x + Tree.PADDING, y + Tree.ROW_HEIGHT // 2,
                                text=text, font=self.font, anchor=tk.W)

    #############################
    #           Mouse           #
    #############################
    def _position(self, event):
        return self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)

    def _on_press(self, event):
        self.canvas.focus_set()
        x, y = self._position(event)
        selection = next((area[4] for area in self.areas
                          if area[0] <= x < area[2] and area[1] <= y < area[3]), None)
        self.pressed = x, y, selection
        self.on_select(selection)

    def _on_drag(self, event):
        """Shows where the selected step or Routine would go."""

        self.canvas.delete('drop')
        if self._dragged(event) is None:
            return
        for position, size, scroll in ((event.x, self.canvas.winfo_width(), self.canvas.xview_scroll),
                                       (event.y, self.canvas.winfo_height(), self.canvas.yview_scroll)):
            if not 0 <= position < size:
                scroll(-1 if position < 0 else 1, 'units')
        gap = self._gap_at(event)
        if gap is not None:
            left, right, y, *_ = gap
            self.canvas.create_line(left, y, right, y, width=4, tags='drop')

    def _on_release(self, event):
        self.canvas.delete('drop')
        selection, gap = self._dragged(event), self._gap_at(event)
        self.pressed = None
        if selection is not None and gap is not None:
            self.on_drop(selection, *gap[3:])

    def _dragged(self, event):
        """Returns the Selection that is being dragged, or None."""

        if self.pressed is None:
            return None
        x, y = self._position(event)
        start_x, start_y, s = self.pressed
        if s is None or s.command is not None or not s.exists() \
                or (s.option is None and isinstance(s.component, (Branch, Routine))) \
                or max(abs(x - start_x), abs(y - start_y)) < Tree.DRAG_DISTANCE:
            return None
        return s

    def _gap_at(self, event):
        """Returns the gap closest to the mouse, or None if there is none nearby."""

        x, y = self._position(event)

        def distance(gap):
            left, right, gap_y, *_ = gap
            return max(left - x, x - right, 0) + abs(y - gap_y), right - left

        gap = min(self.gaps, key=distance, default=None)
        return None if gap is None or distance(gap)[0] > Tree.DROP_DISTANCE else gap
