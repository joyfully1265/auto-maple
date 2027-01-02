"""A collection of classes used to execute a Routine."""

import math
import re
import time
from collections import namedtuple
from src.common import config, hooks, log, settings, utils
from src.common.vkeys import dump_command, key_down, key_up, press


#################################
#       Routine Components      #
#################################
class Component:
    id = 'Routine Component'
    PRIMITIVES = {int, str, bool, float}

    def __init__(self, *args, **kwargs):
        if len(args) > 1:
            raise TypeError('Component superclass __init__ only accepts 1 (optional) argument: LOCALS')
        if len(kwargs) != 0:
            raise TypeError('Component superclass __init__ does not accept any keyword arguments')
        if len(args) == 0:
            self.kwargs = {}
        elif type(args[0]) != dict:
            raise TypeError("Component superclass __init__ only accepts arguments of type 'dict'.")
        else:
            self.kwargs = args[0].copy()
            self.kwargs.pop('__class__')
            self.kwargs.pop('self')

    @utils.run_if_enabled
    def execute(self):
        self.main()

    def main(self):
        pass

    def update(self, *args, **kwargs):
        """Updates this Component's constructor arguments with new arguments."""

        self.__class__(*args, **kwargs)     # Validate arguments before actually updating values
        self.__init__(*args, **kwargs)

    def encode(self):
        """Encodes an object using its ID and its __init__ arguments."""

        arr = [self.id]
        for key, value in self.kwargs.items():
            if key != 'id' and type(self.kwargs[key]) in Component.PRIMITIVES:
                arr.append(f'{key}={value}')
        return ', '.join(arr)


class Point(Component):
    """
    Represents a location in a user-defined routine. It executes once every FREQUENCY
    iterations. With an INTERVAL, it first executes at its own turn, and from then on also as soon
    as that many seconds have passed since it last finished, ahead of the rest of its own Routine.
    If FREQUENCY is 1, only INTERVAL counts. With a DURATION, it repeats for that many seconds each time it executes.
    """

    id = '*'

    def __init__(self, x, y, frequency=1, skip='False', adjust='False', interval=0, duration=0):
        super().__init__(locals())
        self.x = float(x)
        self.y = float(y)
        self.location = (self.x, self.y)
        self.frequency = settings.validate_nonnegative_int(frequency)
        self.counter = int(settings.validate_boolean(skip))
        self.adjust = settings.validate_boolean(adjust)
        self.interval = settings.validate_seconds(interval)
        self.duration = settings.validate_seconds(duration)
        if not hasattr(self, 'commands'):       # Updating Point should not clear commands
            self.commands = []
            self.finished_at = None     # When a Point with an interval last finished
            self.ends_at = None         # Until when it repeats, or None if it is not repeating
            self.started_at = None      # When it started, for the log, or None if it is not running
            self.waiting = True         # Whether its turn is still to come

    def main(self):
        """Executes the set of actions associated with this Point, once."""

        self.waiting = False        # From now on, it can also execute ahead of its turn
        late = None
        if self.ends_at is not None:
            self.counter = 0        # Another round
            time.sleep(0.01)        # Or a Point without commands would never rest
        elif (late := self.overdue()) is not None:
            self.counter = 0        # Ahead of its turn, so the iterations count from here
        elif self.interval and self.frequency == 1:
            time.sleep(0.01)        # Or a routine with only such Points would never rest
            return
        if self.counter == 0:
            if self.ends_at is None:
                self.started_at = time.time()
                log_timers_start(self, self.location, late)
            if self.duration and self.ends_at is None:
                self.ends_at = time.time() + self.duration
            log.decision('ROUTINE', 'go to {}', self.location)
            move = config.bot.command_book['move']
            move(*self.location).execute()
            if self.adjust:
                log.decision('ROUTINE', 'adjust to {}', self.location)
                adjust = config.bot.command_book['adjust']      # TODO: adjust using step('up')?
                adjust(*self.location).execute()
            for command in self.commands:
                if config.enabled:
                    config.recent_commands.append(command)
                command.execute()
                if isinstance(command, Rest) and config.bot.hunter.rest_time is not None:
                    break       # The routine starts from the top after the rest
            self._start_interval()
        self._increment_counter()

    def repeats(self, limit):
        """
        Returns whether this Point has to execute again, as its duration is not over yet.
        :param limit:   When its routine has to end, as a time.
        """

        if self.ends_at is not None and time.time() < min(self.ends_at, limit):
            return True
        self.ends_at = None
        if self.started_at is not None:
            log_timers_end(self, self.location, time.time() - self.started_at)
            self.started_at = None
        return False

    def overdue(self):
        """
        Returns for how many seconds this Point has been due, or None if it is not due or has no
        interval. It is due at its first turn, or with SKIP one interval after that.
        """

        if not self.interval or self.ends_at is not None:
            return None
        now = time.time()
        if self.finished_at is None:
            if not self.counter:
                return math.inf
            self.finished_at = now
        late = now - self.finished_at - self.interval
        return late if late >= 0 else None

    def restart(self):
        """Makes this Point start over, as if the routine had just been loaded."""

        self.counter = int(settings.validate_boolean(str(self.kwargs.get('skip', 'False'))))
        self.finished_at = self.ends_at = self.started_at = None
        self.waiting = True

    @utils.run_if_enabled
    def _increment_counter(self):
        """Increments this Point's counter, wrapping back to 0 at the upper bound."""

        self.counter = (self.counter + 1) % self.frequency

    @utils.run_if_enabled
    def _start_interval(self):
        """Starts the interval, unless the bot was stopped: an unfinished Point stays due."""

        self.finished_at = time.time()

    def encode(self):
        return without_unused_times(self, super().encode())

    def __str__(self):
        return '  '.join([f'  * {self.location}'] + describe_times(self))


def without_unused_times(component, line):
    """
    Returns LINE, the encoded COMPONENT, without an interval or duration of 0, so that saving
    does not change every line.
    """

    unused = tuple(f'{key}=' for key in ('interval', 'duration') if not getattr(component, key))
    return ', '.join(part for part in line.split(', ') if not part.startswith(unused))


def describe_times(component):
    """Returns the interval and the duration of COMPONENT as text, such as ['Interval: 60 s']."""

    times = (('Interval', component.interval), ('Duration', component.duration))
    return [f'{name}: {seconds:g} s' for name, seconds in times if seconds]


def log_timers_start(component, name, late):
    """
    Logs that COMPONENT, a Routine or a Point, starts, if it has an interval or a duration.
    :param name:    What to call it.
    :param late:    How many seconds ago its interval was over, or None or infinite if it starts
                    at its own turn.
    """

    if component.interval:
        if late is None or late == math.inf:
            log.timer('INTERVAL', '{} starts at its turn', name)
        else:
            log.timer('INTERVAL', '{} starts, {:.1f} s after its {:g} s were over', name, late,
                      component.interval)
    if component.duration:
        log.timer('DURATION', '{} starts, for {:g} s', name, component.duration)


def log_timers_end(component, name, seconds):
    """Logs that COMPONENT, a Routine or a Point called NAME, ends after SECONDS seconds, as above."""

    if component.duration:
        log.timer('DURATION', '{} ends after {:.1f} of {:g} s', name, seconds, component.duration)
    if component.interval:
        log.timer('INTERVAL', '{} is done after {:.1f} s, due again in {:g} s', name, seconds,
                  component.interval)


class Label(Component):
    id = '@'

    def __init__(self, label):
        super().__init__(locals())
        self.label = str(label)
        if self.label in config.routine.labels:
            raise ValueError
        self.links = set()

    def encode(self):
        return '\n' + super().encode()

    def __delete__(self, instance):
        del self.links
        config.routine.labels.pop(self.label)

    def __str__(self):
        return f'{self.label}:'


class Goto(Component):
    """Jumps to the given Label."""

    id = '>'

    def __init__(self, label, frequency=1, skip='False'):
        super().__init__(locals())
        self.label = str(label)
        self.frequency = settings.validate_nonnegative_int(frequency)
        self.counter = int(settings.validate_boolean(skip))
        self.link = None

    def main(self):
        if self.link is None:
            print(f"[!] Label '{self.label}' does not exist.")
        else:
            if self.counter == 0:
                config.routine.jump(self.link)
            self._increment_counter()

    @utils.run_if_enabled
    def _increment_counter(self):
        self.counter = (self.counter + 1) % self.frequency

    def bind(self):
        """
        Binds this Goto to its corresponding Label. The Label can move to another place, and
        this Goto still jumps to it.
        :return:    Whether the binding was successful
        """

        if self.label in config.routine.labels:
            self.link = config.routine.labels[self.label]
            self.link.links.add(self)
            return True
        return False

    def __delete__(self, instance):
        if self.link is not None:
            self.link.links.remove(self)

    def __str__(self):
        return f'  > {self.label}'


class Setting(Component):
    """Changes the value of the given setting variable."""

    id = '$'
    CHOICES = {'target': tuple(settings.SETTING_VALIDATORS)}     # Drop-down in the Editor

    def __init__(self, target, value):
        super().__init__(locals())
        self.key = str(target)
        if self.key not in settings.SETTING_VALIDATORS:
            raise ValueError(f"Setting '{target}' does not exist")
        self.value = settings.SETTING_VALIDATORS[self.key](value)

    def main(self):
        setattr(settings, self.key, self.value)

    def __str__(self):
        return f'  $ {self.key} = {self.value}'


class Routine(Component):
    """
    Steps that run in order. The outermost Routine is a MainRoutine, which repeats them forever. All
    others run when a Branch leads to them, and then the one around them goes on. With an INTERVAL,
    such a Routine first runs at its own turn, and from then on again that many seconds after it last
    finished, for as long as the one around it is running. With a DURATION, it repeats for that many
    seconds each time it runs.

    Each one has a NAME, as a routine file lists them one after the other: there, a Branch can only
    say by name which ones it leads to. In the program it holds the Routines themselves.
    """

    id = '#'
    RESERVED = ',|:="'      # Characters that have a meaning in routine files

    def __init__(self, name, interval=0, duration=0):
        super().__init__(locals())
        self.name = str(name).strip()
        if not self.name or any(c in self.name for c in Routine.RESERVED):
            raise ValueError(f"'{name}' is not a valid routine name: it cannot be empty or "
                             f"contain any of {' '.join(Routine.RESERVED)}")
        self.kwargs['name'] = self.name
        self.interval = settings.validate_seconds(interval)
        self.duration = settings.validate_seconds(duration)
        if not hasattr(self, 'steps'):      # Updating a Routine should not clear it or make it due
            self.steps = []
            self.reset()

    @property
    def label(self):
        """The name to show, which is empty if the user did not give this Routine one."""

        return '' if re.fullmatch(r'_\d+', self.name) else self.name

    @staticmethod
    def accepts(kind):
        """Returns whether KIND, a class of Components, can be a step, or only belong to a Point."""

        return not issubclass(kind, Command) or issubclass(kind, FreeCommand)

    def branches(self):
        """Returns the Branches among the steps."""

        return [c for c in self.steps if isinstance(c, Branch)]

    def reset(self):
        """Forgets when this Routine is due, as if the routine file had just been loaded."""

        self.due_at = None      # When its interval is over, or None if it did not run yet
        self.waiting = True     # Whether its turn is still to come

    def is_due(self):
        """Returns whether the interval is over. If this Routine did not run yet, it is due."""

        return self.due_at is None or self.due_at <= time.time()

    def finish(self):
        """Should be called when this Routine ends, if it has an interval, which starts then."""

        self.due_at = time.time() + self.interval

    def update(self, name, interval=0, duration=0):
        """Updates this Routine. If NAME is empty, it gets one that is not shown."""

        if not str(name).strip():
            name = config.routine.unused_name() if self.label else self.name
        new = Routine(name, interval, duration).name
        if config.routine.named(new) not in (None, self):
            raise ValueError(f"Routine '{new}' already exists")
        before = self.interval
        self.__init__(new, interval, duration)
        if self.interval != before:
            self.reset()

    def encode(self):
        return '\n' + without_unused_times(self, super().encode())

    def __str__(self):
        return '  '.join([f'# {self.name}'] + describe_times(self))


def share_percent(total, weights):
    """
    Splits TOTAL percent in proportion to WEIGHTS, a dictionary with numbers, into whole
    percentages of at least 1. Those with a weight of 0 keep it.
    """

    used = {name: w for name, w in weights.items() if w}
    if len(used) > total:
        raise ValueError(f'{total}% is not enough for {len(used)} more routines')
    exact = {name: total * w / sum(used.values()) for name, w in used.items()}
    result = {name: max(1, int(share)) for name, share in exact.items()}
    while used and sum(result.values()) != total:
        if sum(result.values()) < total:
            result[max(result, key=lambda n: exact[n] - result[n])] += 1
        else:
            result[max((n for n in result if result[n] > 1), key=lambda n: result[n] - exact[n])] -= 1
    return {name: result.get(name, 0) for name in weights}


class Branch(Component):
    """
    Runs a Routine, or one of several that is picked at random by weight, and then continues with
    the next Component. WEIGHTS is a dictionary of Routines and percentages. Those that do not add
    up to 100% are scaled so that they do. A Routine with an interval always has a Branch of its
    own.
    """

    id = '?'

    def __init__(self, weights):
        super().__init__()
        self.set_weights(weights)

    @staticmethod
    def parse(options):
        """
        Returns the names of Routines and their weights in OPTIONS, which looks like
        'left sweep:60% | right sweep:40%', as a dictionary.
        """

        weights = {}
        for option in str(options).split('|'):
            name, separator, weight = option.rpartition(':')
            if not separator:
                raise ValueError(f"'{option.strip()}' is not a valid option, use 'name:weight%'")
            name = Routine(name).name
            if name in weights:
                raise ValueError(f"Routine '{name}' is listed twice")
            weight = weight.strip().removesuffix('%').strip()
            weights[name] = 0 if weight == '0' else Branch.validate_weight(weight)
        return share_percent(100, weights)

    @staticmethod
    def validate_weight(value):
        """Returns VALUE, such as '60%' or '60', as a whole number from 1."""

        return settings.validate_nonnegative_int(str(value).strip().removesuffix('%').strip())

    def set_weights(self, weights):
        """Replaces the options with WEIGHTS, a dictionary of Routines and percentages."""

        self.weights = share_percent(100, {routine: weight and Branch.validate_weight(weight)
                                           for routine, weight in weights.items()})

    def change_weights(self, changed):
        """
        Gives the options in CHANGED, a dictionary of Routines and percentages, exactly
        those, and lets the other options share the rest as they did before.
        """

        changed = {routine: Branch.validate_weight(w) for routine, w in changed.items()}
        others = {routine: w for routine, w in self.weights.items() if routine not in changed}
        total = sum(changed.values())
        if total > 100 or (total < 100 and not any(others.values())):
            raise ValueError(f'the weights add up to {total}% instead of 100%')
        self.set_weights({**self.weights, **changed, **share_percent(100 - total, others)})

    def add_share(self, routine):
        """Gives ROUTINE, which can be a new option, an equal share of the picks."""

        others = {r: w for r, w in self.weights.items() if r is not routine}
        weight = 100 // (sum(w > 0 for w in others.values()) + 1)
        self.set_weights({**self.weights, routine: weight, **share_percent(100 - weight, others)})

    def main(self):
        config.routine.follow(self)

    def encode(self):
        return f'{self.id}, options=' + ' | '.join(f'{routine.name}:{weight}%'
                                                   for routine, weight in self.weights.items())

    def __str__(self):
        return '  ? ' + ' | '.join(f'{routine.name} {weight}%' if weight else routine.name
                                   for routine, weight in self.weights.items())


SYMBOLS = {
    '*': Point,
    '@': Label,
    '>': Goto,
    '$': Setting,
    '#': Routine,
    '?': Branch
}
FREE = '!'      # Comes before a FreeCommand that is a step itself. Others belong to the Point above


#############################
#          Landing          #
#############################
class Air:
    """Keeps track of the current jump, if the command book calls jump_starts before its jumps."""

    jumping = False  # Whether the player jumped and has not been seen standing since
    takeoff = 0  # The height at which they stood before the jump
    landed = (0, 0)  # When wait_for_landing last saw them standing, and at which height


def jump_starts():
    """
    Should be called right before the player jumps while standing. The bot does not attack from then
    until the attacker's release() or wait_for_landing is called, which should be as soon as the
    last jump key is down.
    """

    config.bot.attacker.hold()
    Air.jumping = True
    Air.takeoff = config.player_pos[1]


def wait_for_landing(duration=0.0, expected=None):
    """
    Waits for at least DURATION seconds, until the player is standing. A height that stays
    the same is not enough, as that also happens at the top of a jump. Above the height of
    the take-off, the player only counts as standing after coming down onto a platform, or
    if the height stays the same for much longer. An attack in mid-air does not change how
    they fall. The minimap can also stop updating for a moment during a fall, so the height
    has to be the same in several new captures. EXPECTED is the height on the minimap where they
    should land, if that is not close to the top of the jump. They fall so fast there that the
    height only stays the same once they stand. Climbing a rope is slower, but goes up.
    """

    config.bot.attacker.release()
    pixel = 1 / config.capture.minimap_sample.shape[1]
    start = time.time()
    previous = snapshot = config.capture.snapshot
    y, moved, fell = snapshot.position[1], start, False
    captures_at_height = 0
    while config.enabled and time.time() - start < duration + 1.5:
        now = time.time()
        height = snapshot.position[1]
        if height != y:
            fell = height > y
            y, moved, captures_at_height = height, now, 0
        if snapshot is not previous:
            captures_at_height += snapshot.found
        if fell and expected is not None and abs(y - expected) < 1.5 * pixel:
            still = 0.08
        elif not Air.jumping or y > Air.takeoff + 1.5 * pixel:
            still = 0.15
        elif y >= Air.takeoff - 1.5 * pixel:
            still = 0.08
        else:
            # Just past the top of a jump, the height stays the same for up to 0.13 seconds
            still = 0.18 if fell else 0.35
        if now - start >= duration and now - moved > still and captures_at_height >= 3:
            Air.landed = now, y
            break
        previous, snapshot = snapshot, config.capture.wait_for_snapshot(snapshot)
    Air.jumping = False


def stand(can_slide=False):
    """
    Waits for the player to land if they may be in mid-air: after a jump, or if they moved just
    now, as they may have come off the edge of a platform. With CAN_SLIDE, this does not wait
    for the same landing twice: right after a landing the player often still slides a bit,
    which is not a fall as long as the height stays the same.
    """

    landed_at, height = Air.landed
    just_landed = 0 <= time.time() - landed_at < 0.1 and config.player_pos[1] == height
    moved = time.time() - config.capture.moved_at < 0.2
    if Air.jumping or (moved and not (can_slide and just_landed)):
        wait_for_landing()


# How far an attack reaches from the character's feet, in game pixels: to the front, to the back,
# up and down
Area = namedtuple('Area', ('front', 'back', 'up', 'down'))

# An attack that the bot uses by itself when a monster is in its AREA. A command book lists them in
# ATTACKS. KEY is the name of its key binding, TIME how many seconds the character cannot jump or
# walk after the key press, COOLDOWN how many seconds until it can be used again, and MONSTERS how
# many it hits. A FREE one is pressed together with every other attack once it is ready, and takes no
# time of its own then
Skill = namedtuple('Skill', ('key', 'area', 'time', 'cooldown', 'monsters', 'free'),
                   defaults=(0, 8, False))


#############################
#       Shared Commands     #
#############################
class Command(Component):
    id = 'Command Superclass'

    # Whether the bot may attack monsters in range while this command runs, and turn around for that
    auto_attack = False
    can_turn = False

    # Whether the log shows that this command starts. Moves log each of their steps instead
    logged = True

    def __init__(self, *args):
        super().__init__(*args)
        self.id = self.__class__.__name__

    @utils.run_if_enabled
    def execute(self):
        details = [self.kwargs.get(key) for key in ('type', 'direction')]
        details = [d for d in details if d and d != 'none']
        dump_command(' '.join([self.id] + details))
        if self.logged:
            shared = type(self).__module__ == __name__
            tag = 'ROUTINE' if shared else config.bot.command_book.name.upper()
            name = details if self.kwargs.get('type') else [self.id] + details
            log.decision(tag, '{} {}', config.player_pos, ' '.join(name))
        previous = config.bot.attacker.begin(self)
        try:
            self.main()
        finally:
            config.bot.attacker.end(previous)
        hooks.emit('command_end', command=self)

    def __str__(self):
        variables = self.__dict__
        result = '    ' + self.id
        if len(variables) - 1 > 0:
            result += ':'
        for key, value in variables.items():
            if key != 'id':
                result += f'\n        {key}={value}'
        return result


class PointCommand(Command):
    """A Command for which it matters where the player is, so it has to belong to a Point."""


class FreeCommand(Command):
    """A Command that works anywhere: in a Point, or as a step of a Routine, without moving first."""


class Move(PointCommand):
    """Moves to a given position using the shortest path based on the current Layout."""

    auto_attack = True
    logged = False

    def __init__(self, x, y, max_steps=15):
        super().__init__(locals())
        self.target = (float(x), float(y))
        self.max_steps = settings.validate_nonnegative_int(max_steps)
        self.prev_direction = ''

    @staticmethod
    def _log_step(direction):
        """Logs a step, unless the command book does that itself, which knows more about it."""

        book = config.bot.command_book
        if not getattr(book.module, 'LOGS_MOVES', False):
            log.move(book.name.upper(), direction)

    def _new_direction(self, new):
        key_down(new)
        if self.prev_direction and self.prev_direction != new:
            key_up(self.prev_direction)
        self.prev_direction = new

    def main(self):
        counter = self.max_steps
        path = config.layout.shortest_path(config.player_pos, self.target)
        for i, point in enumerate(path):
            toggle = True
            self.prev_direction = ''
            reach = settings.move_reach()
            while config.enabled and counter > 0 and \
                    not utils.within(config.player_pos, point, reach) and \
                    not utils.within(config.player_pos, self.target, reach):
                if toggle:
                    d_x = point[0] - config.player_pos[0]
                    if abs(d_x) > reach[0] / math.sqrt(2):
                        if d_x < 0:
                            key = 'left'
                        else:
                            key = 'right'
                        dump_command(f'Move {key}')
                        self._log_step(key)
                        self._new_direction(key)
                        step(key, point)
                        if settings.record_layout:
                            config.layout.add(*config.player_pos)
                        counter -= 1
                        if i < len(path) - 1:
                            time.sleep(0.15)
                else:
                    d_y = point[1] - config.player_pos[1]
                    if abs(d_y) > reach[1] / math.sqrt(2):
                        if d_y < 0:
                            key = 'up'
                        else:
                            key = 'down'
                        dump_command(f'Move {key}')
                        self._log_step(key)
                        self._new_direction(key)
                        step(key, point)
                        if settings.record_layout:
                            config.layout.add(*config.player_pos)
                        counter -= 1
                        if i < len(path) - 1:
                            time.sleep(0.05)
                toggle = not toggle
            if self.prev_direction:
                key_up(self.prev_direction)


class Adjust(PointCommand):
    """Fine-tunes player position using small movements."""

    logged = False

    def __init__(self, x, y, max_steps=5):
        super().__init__(locals())
        self.target = (float(x), float(y))
        self.max_steps = settings.validate_nonnegative_int(max_steps)


def jump_keys():
    """Returns the movement keys from the bot's keybindings."""

    bot_config = getattr(config.bot, 'config', {}) or {}
    return {'jump': bot_config.get('Jump') or 'space'}


def step(direction, target):
    """
    The default 'step' function. If not overridden, immediately stops the bot.
    :param direction:   The direction in which to move.
    :param target:      The target location to step towards.
    :return:            None
    """

    print("[!] Function 'step' not implemented in current command book, aborting process.")
    config.enabled = False


class Wait(FreeCommand):
    """Waits for a set amount of time."""

    auto_attack = can_turn = True

    def __init__(self, duration):
        super().__init__(locals())
        self.duration = float(duration)

    def main(self):
        time.sleep(self.duration)


class Rest(FreeCommand):
    """
    Goes to 'Proving Fields: Entrance' of Quanah world, rests there for DURATION seconds and goes
    back in, where the routine starts from the top. Needs 'Quanah world' in the Quanah tab.
    """

    def __init__(self, duration):
        super().__init__(locals())
        self.duration = float(duration)

    def main(self):
        config.bot.hunter.rest(self.duration)


class Walk(PointCommand):
    """Walks in the given direction for a set amount of time, not counting attacks on the way."""

    auto_attack = True

    def __init__(self, direction, duration):
        super().__init__(locals())
        self.direction = settings.validate_horizontal_arrows(direction)
        self.duration = float(duration)

    def main(self):
        key_down(self.direction)
        left = self.duration
        while config.enabled and left > 0:
            start = time.time()
            time.sleep(min(left, 0.02))
            if not config.bot.attacker.is_busy():
                left -= time.time() - start
        key_up(self.direction)
        time.sleep(0.05)


class Fall(PointCommand):
    """
    Performs a down-jump and then free-falls until the player exceeds a given distance
    from their starting position.
    """

    def __init__(self, distance=settings.move_tolerance / 2):
        super().__init__(locals())
        self.distance = float(distance)

    def main(self):
        start = config.player_pos
        key_down('down')
        time.sleep(0.05)
        counter = 6
        while config.enabled and \
                counter > 0 and \
                utils.distance(start, config.player_pos) < self.distance:
            press(jump_keys()['jump'], 1, down_time=0.1)
            counter -= 1
        key_up('down')
        time.sleep(0.05)


class ErdaFountain(PointCommand):
    """
    Summons 'Erda Fountain' where the player is standing. It lasts 60 seconds and can be
    summoned again after 60 seconds. Every command book has a key binding for it. Lands first,
    as an attack can end in mid-air.
    """

    def main(self):
        key = config.bot.command_book.module.Key.ERDA_FOUNTAIN
        if not key:
            return
        stand()
        press(key, 2)
        # The cast takes 0.62 seconds at attack speed 9, and the presses 0.3 of them
        time.sleep(0.32)


class JanusDawn(PointCommand):
    """
    Summons 'Sol Janus: Dawn' where the player is standing. It lasts at least 60 seconds and
    can be summoned again after 60 seconds. Every command book has a key binding for it.
    """

    def main(self):
        key = config.bot.command_book.module.Key.JANUS_DAWN
        if not key:
            return
        press(key, 2)
        # The cast takes 0.37 seconds at attack speed 9, and the presses 0.3 of them
        time.sleep(0.07)


class Buff(FreeCommand):
    """Undefined 'buff' command for the default command book."""

    def main(self):
        print("[!] 'Buff' command not implemented in current command book, aborting process.")
        config.enabled = False
