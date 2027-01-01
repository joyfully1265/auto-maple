"""
Lets a test program that runs the bot see what it does. Only on with --hooks (config.hooks).

Events and their data:
    command      name                    a command, or one step of a move, starts
    command_end  command                 the Command object has finished
    note         text                    a remark from the command book, such as a missed drop
    key          key, down               a key was pressed or released
    step         index                   the routine goes on to the component at INDEX
"""

import time
from src.common import config

_listeners = []


def listen(listener):
    """
    Calls LISTENER(event, now, player_pos, data) for every event while --hooks is on, with
    the time from time.perf_counter(). It runs on the bot's own thread, so it has to be quick.
    """

    _listeners.append(listener)


def emit(event, **data):
    """Tells every listener about EVENT, if --hooks is on."""

    if config.hooks and _listeners:
        now = time.perf_counter()
        for listener in _listeners:
            listener(event, now, config.player_pos, data)
