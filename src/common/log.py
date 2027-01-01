"""
Shows and saves what the bot decides, presses and sees. Only on with --debug.

    14:02:31.480 [ROUTINE]  go to (0.600,0.210)
    14:02:31.481 [EREL]     (0.856,0.210) big flash jump left (0.680,0.210)
    14:02:31.482 [KEY]      left+
    14:02:31.530 [MOB]      *(-160,-45) *(-260,-42) (-700,-40)
    14:02:31.576 [ATTACKER] attack left, 2 mobs

The tag is the module that a line comes from. A move shows where the character is and where they
should land, on the minimap, and starts with MISSED if the move before it ended somewhere else.
Monsters are shown by where their middle is from the character's feet, in game pixels, with a *
if an attack reaches them.

The bot's threads only store the values. They become text when a line is shown or saved. Only the
newest lines are kept: CONSOLE_SIZE of the console, which go to FILE when the bot stops and when
Auto Maple is closed, and TAB_SIZES for the parts of the Log tab.

The long timers, which are the intervals and durations of the routine, the timer of the map and the
rests, go to a part of the Log tab and a file of their own, TIMER_FILE, instead of the console. They
have few lines, so the file goes back for hours.
"""

import atexit
import os
import queue
import sys
import threading
import time
from collections import deque, namedtuple
from src.common import config

CONSOLE_SIZE = 5000
TIMER_SIZE = 5000
FILE = os.path.join(config.DEBUG_DIR, 'automaple.log')
TIMER_FILE = os.path.join(config.DEBUG_DIR, 'timers.log')

# The parts of the Log tab
DECISIONS, KEYS, MOBS, TIMERS = 'Decisions', 'Keys', 'Mobs', 'Timers'
TAB_SIZES = {DECISIONS: 300, KEYS: 300, MOBS: 300, TIMERS: 50}

# TEXT is a format string for VALUES, or a function that makes the text out of them. TAG is None
# for what the rest of Auto Maple prints
Entry = namedtuple('Entry', ('time', 'tag', 'text', 'values'))

on = False
_tabs = {name: deque(maxlen=size) for name, size in TAB_SIZES.items()}
_counts = dict.fromkeys(_tabs, 0)       # How many entries each of them ever got
_console = deque(maxlen=CONSOLE_SIZE)
_timers = deque(maxlen=TIMER_SIZE)
_lock = threading.Lock()
_to_print = queue.SimpleQueue()
_changed = 0        # When the last entry was added, or 0 if everything is saved

_target = None      # Where the current move should end, as ((left, right), (top, bottom))
_missed = False     # Whether the last move ended somewhere else
_mobs_seen = None   # How many monsters were in range in the last picture, or None if unknown


#############################
#          Adding           #
#############################
def add(name, tag, text, *values):
    """Adds a line to the part NAME of the Log tab and to the console."""

    global _changed
    if not on:
        return
    entry = Entry(time.time(), tag, text, values)
    with _lock:
        _tabs[name].append(entry)
        _counts[name] += 1
        _console.append(entry)
        _to_print.put(entry)
        _changed = entry.time


def decision(tag, text, *values):
    add(DECISIONS, tag, text, *values)


def stopped(reason):
    """Adds why the bot has stopped."""

    decision('BOT', 'stopped: {}', reason)


def timer(tag, text, *values):
    """Adds a line to the timers in the Log tab and to TIMER_FILE, but not to the console."""

    global _changed
    if not on:
        return
    entry = Entry(time.time(), tag, text, values)
    with _lock:
        _tabs[TIMERS].append(entry)
        _counts[TIMERS] += 1
        _timers.append(entry)
        _changed = entry.time


def key(name, action):
    add(KEYS, 'KEY', '{}{}', name, action)


def mobs(seen):
    """
    Adds the monsters in a new picture, as (x, y, whether an attack reaches it), or None if it is
    not known where the character is. Pictures without any are left out, except for the first.
    """

    global _mobs_seen
    if not on:
        return
    count = None if seen is None else sum(in_range for _, _, in_range in seen)
    changed, _mobs_seen = count != _mobs_seen, count
    if seen or changed:
        add(MOBS, 'MOB', _describe_mobs, seen)


def move(tag, name, landing=(None, None), error=(0, 0, 0)):
    """
    Adds a move that is about to start.
    :param landing:     Where on the minimap it should end. x or y is None if that is not known.
    :param error:       How far to the left, to the right, and up or down of that is still normal.
    """

    global _target, _missed
    if not on:
        return
    (x, y), (left, right, height) = landing, error
    _target = (None if x is None else (x - left, x + right),
               None if y is None else (y - height, y + height))
    decision(tag, _describe_move, _missed, config.player_pos, name, landing)
    _missed = False


def landed():
    """Should be called when a move is over, to find out whether it ended where it should."""

    global _target, _missed
    if _target is not None and config.enabled:
        _missed = not all(limits is None or limits[0] <= value <= limits[1]
                          for value, limits in zip(config.player_pos, _target))
    _target = None


def moves_over(tag):
    """Should be called when no other move follows, which would show that the last one missed."""

    global _missed
    if _missed:
        decision(tag, 'MISSED {}', config.player_pos)
    _missed = False


#############################
#          Reading          #
#############################
def lines(name, after=0):
    """
    Returns the lines in the part NAME of the Log tab that are newer than the first AFTER ones it
    ever got, and how many it has got by now.
    """

    with _lock:
        entries, count = list(_tabs[name]), _counts[name]
    new = min(count - after, len(entries))
    return [_line(entry) for entry in entries[len(entries) - new:]], count


def save_when_idle():
    """Saves the log if there is something new, once nothing has happened for a second."""

    if _changed and time.time() - _changed > 1:
        save()


def save():
    """Writes what the console showed to FILE and the timers to TIMER_FILE, if there is something new."""

    global _changed
    with _lock:
        if not _changed:
            return
        _changed = 0
        files = {FILE: list(_console), TIMER_FILE: list(_timers)}
    try:
        for path, entries in files.items():
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as file:
                file.writelines(_line(entry) + '\n' for entry in entries)
    except OSError as e:
        print(f'[!] Could not save the log: {e}')


def _line(entry):
    text = entry.text
    if callable(text):
        text = text(*entry.values)
    elif entry.values:
        text = text.format(*(_place(v) if isinstance(v, tuple) else v for v in entry.values))
    clock = time.strftime('%H:%M:%S', time.localtime(entry.time))
    tag = f'[{entry.tag}]' if entry.tag else ''
    return f'{clock}.{int(entry.time % 1 * 1000):03} {tag:<10} {text}'


def _place(position):
    return f'({position[0]:.3f},{position[1]:.3f})'


def _describe_move(missed, start, name, landing):
    x, y = landing
    if x is not None and y is not None:
        end = ' ' + _place(landing)
    elif x is not None:
        end = f' (x {x:.3f})'
    else:
        end = '' if y is None else f' (y {y:.3f})'
    return f"{'MISSED ' if missed else ''}{_place(start)} {name}{end}"


def _describe_mobs(seen):
    if seen is None:
        return 'character not found on the screen'
    return ' '.join(f"{'*' if in_range else ''}({x:.0f},{y:.0f})" for x, y, in_range in seen) or 'none'


#############################
#          Console          #
#############################
class _Copy:
    """Stands in for the console STREAM, and also adds what is printed there to the log."""

    def __init__(self, stream):
        self.stream = stream
        self.rest = ''

    def write(self, text):
        global _changed
        written = self.stream.write(text)
        with _lock:
            *whole, self.rest = (self.rest + text).split('\n')
            for line in whole:
                if line.strip():
                    _changed = time.time()
                    _console.append(Entry(_changed, None, line, ()))
        return written

    def __getattr__(self, name):
        return getattr(self.stream, name)


def start():
    """Turns the log on. A thread of its own prints, so that a slow console never delays the bot."""

    global on
    console = sys.stdout
    sys.stdout, sys.stderr = _Copy(sys.stdout), _Copy(sys.stderr)

    def print_lines():
        while True:
            console.write(_line(_to_print.get()) + '\n')
            if _to_print.empty():
                console.flush()

    threading.Thread(target=print_lines, daemon=True).start()
    atexit.register(save)
    on = True
