"""Attacks the monsters in range while a routine moves the character."""

import threading
import time
import traceback
from collections import namedtuple
from src.common import config, log, vkeys
from src.routine.components import Air


# A monster that was just attacked: its position on the map, when it was last attacked, as in
# time.time(), and how many attacks it took
Hit = namedtuple('Hit', ('x', 'y', 'attacked', 'count'))


def in_area(area, facing, dx, dy):
    """Returns whether a place DX to the right of and DY below the character's feet is in AREA."""

    forward = dx if facing == 'right' else -dx
    return -area.back <= forward <= area.front and -area.up <= dy <= area.down


class Attacker:
    """
    Presses the attacks of the command book, which lists them in ATTACKS, as soon as a monster is
    in their area. Has its own thread, so routines only have to say where to go. Commands say with
    auto_attack whether this may attack while they run, and jumps keep it waiting until the
    character is in the air, as the game ignores the jump key during an attack.

    A monster counts as killed after as many attacks as the user chose in the Settings tab. The model
    still sees it while it takes the damage and vanishes, so it is then ignored for DYING_TIME
    seconds. The user can turn that off there, too. The attacks on a monster are forgotten if there
    is no other one for DYING_TIME seconds.
    """

    # In recorded gameplay monsters vanished 1 to 1.6 seconds after the attack that killed them
    DYING_TIME = 1.5
    # How far a monster may have moved between two pictures to still count as the same one, in game
    # pixels. The minimap only tells the character's position to 16 of them
    SAME_MONSTER = 90
    # The model sometimes takes the character or a skill effect for a monster, mostly in a single
    # picture. So only monsters that were this close to their place in the picture before count, in
    # game pixels
    STEADY = 60
    # The model can miss a monster in one picture, so an attack also counts for those that show up
    # in its area this many seconds later
    LATE_TIME = 0.3
    MAX_AGE = 0.25          # Seconds after which a picture is too old to attack
    # An attack stops the character from walking, so they walk at least this far before the next
    # one, in game pixels. Otherwise they would never get past many monsters
    WALK_DISTANCE = 100
    KEY_TIME = 0.05         # How long keys are held, in seconds

    def __init__(self):
        self.lock = threading.RLock()   # Held while this presses keys
        self.command = None         # The command that is running
        self.jumping = False        # Whether a jump is about to start
        self.busy_until = 0         # When the current attack is over, as in time.time()
        self.ready_at = {}          # When each skill can be used again, by key binding
        self.hits = []
        self.paired = {}            # Which of these each monster in the last picture is, by its box
        self.last = None            # The last attack, as (time, x, y, facing, areas, monsters left)
        self.walked_from = None     # Where the character was then, on the map
        self.sighting = None        # The last picture
        self.seen = []              # The middles of the monsters in it, on the map
        self.before = []            # The same for the picture before it
        self.warned = False
        self.skipped = None         # Why there was no attack, if that is in the log already
        self.thread = threading.Thread(target=self._main, daemon=True)

    def start(self):
        """Starts this Attacker's thread."""

        self.thread.start()

    #############################
    #    For the bot's thread   #
    #############################
    def begin(self, command):
        """
        Says that COMMAND starts. Waits for the current attack to end if there can be no attacks
        during COMMAND, as the game would ignore its keys. Returns what end() needs.
        """

        with self.lock:
            previous, self.command = self.command, command
        if not command.auto_attack:
            self.wait()
        return previous

    def end(self, previous):
        """Says that the command is over. PREVIOUS is what begin() returned for it."""

        with self.lock:
            self.command = previous

    def wait(self):
        """Waits until the current attack is over."""

        while config.enabled and time.time() < self.busy_until:
            time.sleep(max(0, min(0.01, self.busy_until - time.time())))

    def hold(self):
        """Allows no attacks until release(), and waits until the current one is over."""

        with self.lock:
            self.jumping = True
        self.wait()

    def release(self):
        self.jumping = False

    def is_busy(self):
        """Returns whether an attack keeps the character from walking."""

        return time.time() < self.busy_until

    def attack_blindly(self):
        """Uses the first attack that is ready and the free ones, wherever the monsters are."""

        if not config.detect_and_attack:
            return
        combos = self._combos()
        if combos:
            self.wait()
            log.decision('ATTACKER', 'attack without looking for mobs')
            with self.lock:
                self._press(combos[0])

    #############################
    #         Attacking         #
    #############################
    def _main(self):
        while True:
            time.sleep(0.005)
            sighting = config.sighting
            if sighting is None:
                continue
            try:
                # Also if the picture is not new, as there may have been no attack only because of
                # a jump that has started by now
                self.look(sighting)
            except Exception:
                traceback.print_exc()
                time.sleep(1)

    def look(self, sighting):
        """Attacks if there is a monster in range in SIGHTING."""

        if not config.enabled or not config.detect_and_attack \
                or config.routine_paused or len(config.routine) == 0:
            return
        if not self._skills():
            return
        if sighting.player is None:
            if config.capture.nametag is None and not self.warned:
                self.warned = True
                print('[!] Enter the character name in the Settings tab, or the bot cannot tell '
                      'which monsters are in range')
            return
        if sighting is not self.sighting:
            self.sighting = sighting
            self.before, self.seen = self.seen, self._middles(sighting)
        monsters = self._alive(sighting)
        steady = [box for box in monsters if self._was_there(box, sighting)]
        if not steady or time.time() - sighting.time > self.MAX_AGE:
            return
        with self.lock:
            command = self.command
            if command is None:
                return
            facing, skills, reason = None, [], self._reason_to_wait(command, sighting)
            if reason is None:
                facing, skills = self._choose(steady, command)
            if not skills:
                if log.on:
                    self._log_skipped(reason, steady)
                return
            if facing != vkeys.facing():
                vkeys.press(facing, 1, down_time=self.KEY_TIME, up_time=0.02)
            self._attack(skills, facing, sighting, monsters)

    def _reason_to_wait(self, command, sighting):
        """Returns why there can be no attack now, wherever the monsters are, or None."""

        if not command.auto_attack:
            return f'not during {command.id}'
        if self.jumping:
            return 'about to jump'
        if self.is_busy():
            return 'the last attack is not over'
        if self._has_to_walk(sighting):
            return 'has to walk first'
        return None

    def _log_skipped(self, reason, monsters):
        """
        Logs that there is no attack although one of MONSTERS is in range, each REASON once until the
        next attack. Without a REASON, finds out why no skill was chosen.
        """

        if not self._reaches(self._skills(), monsters):
            return
        if reason is None:
            reason = 'they are behind the character' if self._reaches(self._ready_skills(), monsters) \
                else 'cooldown'
        if reason != self.skipped:
            self.skipped = reason
            log.decision('ATTACKER', 'no attack: {}', reason)

    @staticmethod
    def _reaches(skills, monsters):
        """Returns whether one of SKILLS reaches one of MONSTERS after turning to it."""

        return any(in_area(skill.area, facing, (left + right) / 2, (top + bottom) / 2)
                   for left, top, right, bottom in monsters
                   for skill in skills for facing in ('left', 'right'))

    def describe(self, sighting):
        """
        Returns the monsters in SIGHTING for the log, as (x, y, whether an attack reaches it) from the
        character's feet, or None if it is not known where the character is.
        """

        if sighting.player is None:
            return None
        x, y = sighting.player
        skills = self._skills()
        boxes = [(left - x, top - y, right - x, bottom - y)
                 for left, top, right, bottom in sighting.monsters]
        return [((left + right) / 2, (top + bottom) / 2,
                 self._reaches(skills, [(left, top, right, bottom)]))
                for left, top, right, bottom in boxes]

    @staticmethod
    def _skills():
        """Returns the attacks of the command book that have a key."""

        book = config.bot.command_book
        if book is None:
            return []
        return [skill for skill in getattr(book.module, 'ATTACKS', ())
                if getattr(book.module.Key, skill.key)]

    def _ready_skills(self):
        now = time.time()
        return [skill for skill in self._skills() if now >= self.ready_at.get(skill.key, 0)]

    @staticmethod
    def _middles(sighting):
        """Returns where the middle of each monster in SIGHTING is on the map."""

        x, y = sighting.position[0] - sighting.player[0], sighting.position[1] - sighting.player[1]
        return [(x + (left + right) / 2, y + (top + bottom) / 2)
                for left, top, right, bottom in sighting.monsters]

    def _was_there(self, box, sighting):
        """Returns whether BOX, from _alive(), is close to a place in the picture before."""

        x = sighting.position[0] + (box[0] + box[2]) / 2
        y = sighting.position[1] + (box[1] + box[3]) / 2
        return any(max(abs(x - a), abs(y - b)) <= self.STEADY for a, b in self.before)

    def _alive(self, sighting):
        """
        Returns the monsters in SIGHTING that were not just attacked often enough to die, or all of
        them if the user does not want to ignore those, as boxes around the character's feet.
        """

        now = time.time()
        self.hits = [hit for hit in self.hits if now < hit.attacked + self.DYING_TIME]
        self.paired = {}
        feet_x, feet_y = sighting.player
        boxes = [(left - feet_x, top - feet_y, right - feet_x, bottom - feet_y)
                 for left, top, right, bottom in sighting.monsters]
        if not config.ignore_attacked:
            return boxes
        x, y = sighting.position
        middles = self.seen

        # Pair each hit with the closest monster, the closest pairs first. Another monster that
        # stands next to it still counts
        pairs = sorted((max(abs(hit.x - mx), abs(hit.y - my)), i, j)
                       for i, hit in enumerate(self.hits) for j, (mx, my) in enumerate(middles))
        paired = {}                 # The index of the hit for that of its monster
        for distance, i, j in pairs:
            if distance > self.SAME_MONSTER:
                break
            if j not in paired and i not in paired.values():
                paired[j] = i
                self.hits[i] = Hit(*middles[j], *self.hits[i][2:])
        self.paired = {boxes[j]: i for j, i in paired.items()}
        alive = [box for box in boxes if not self._is_dying(box)]

        if self.last is not None:
            attacked, last_x, last_y, facing, areas, left = self.last
            if sighting.time - attacked > self.LATE_TIME:
                self.last = None
            else:
                # Those that this attack already counts for can still be alive
                missed = [box for box in alive if box not in self.paired
                          or self.hits[self.paired[box]].attacked != attacked]
                late = self._touched(missed, facing, areas, x - last_x, y - last_y)[:left]
                self._remember(late, x, y, attacked)
                self.last = attacked, last_x, last_y, facing, areas, left - len(late)
                alive = [box for box in alive if not self._is_dying(box)]
        return alive

    def _is_dying(self, box):
        """Returns whether the monster with this BOX, from _alive(), took enough attacks to die."""

        return box in self.paired \
            and self.hits[self.paired[box]].count >= config.attacks_to_ignore

    def _has_to_walk(self, sighting):
        """Returns whether the character walks and has not come far since the last attack."""

        walking = vkeys.is_held('left') or vkeys.is_held('right')
        return walking and not Air.jumping and self.walked_from is not None \
            and abs(sighting.position[0] - self.walked_from[0]) < self.WALK_DISTANCE \
            and abs(sighting.position[1] - self.walked_from[1]) < self.WALK_DISTANCE

    def _combos(self):
        """
        Returns the lists of skills that can be pressed at the same time now: each attack together
        with all the free ones that are ready.
        """

        ready = self._ready_skills()
        free = [skill for skill in ready if skill.free]
        combos = [[skill] + free for skill in ready if not skill.free]
        return combos or ([free] if free else [])

    def _choose(self, monsters, command):
        """
        Returns the direction to attack in and the skills to use: the ones that hit the most
        MONSTERS together. Only turns around if COMMAND allows it.
        """

        now = vkeys.facing()
        directions = [now] if now else []
        if command.can_turn:
            directions += [d for d in ('left', 'right') if d != now]
        best, best_facing, most = [], None, 0
        for facing in directions:
            for skills in self._combos():
                hit = set().union(*(self._in_range(monsters, facing, skill) for skill in skills))
                if len(hit) > most:
                    best, best_facing, most = skills, facing, len(hit)
        return best_facing, best

    @staticmethod
    def _in_range(monsters, facing, skill):
        """Returns the indices of up to skill.monsters MONSTERS whose middle SKILL reaches."""

        hit = [i for i, (left, top, right, bottom) in enumerate(monsters)
               if in_area(skill.area, facing, (left + right) / 2, (top + bottom) / 2)]
        hit.sort(key=lambda i: abs(monsters[i][0] + monsters[i][2]))
        return set(hit[:skill.monsters])

    @staticmethod
    def _touched(monsters, facing, areas, dx=0, dy=0):
        """
        Returns the MONSTERS of which any part is in one of AREAS, the closest ones first, for a
        character who was DX to the left of and DY above where they are now.
        """

        def touches(box, area):
            left, top, right, bottom = box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy
            behind, ahead = (left, right) if facing == 'right' else (-right, -left)
            return ahead >= -area.back and behind <= area.front \
                and bottom >= -area.up and top <= area.down

        touched = [box for box in monsters if any(touches(box, area) for area in areas)]
        return sorted(touched, key=lambda box: abs(box[0] + box[2]))

    def _attack(self, skills, facing, sighting, monsters):
        """Uses SKILLS, and remembers which MONSTERS they hit."""

        x, y = sighting.position
        attacked = time.time()
        self._press(skills)
        areas = [skill.area for skill in skills]
        # They all hit the closest monsters, so together no more than one of them does
        most = max(skill.monsters for skill in skills)
        hit = self._touched(monsters, facing, areas)[:most]
        self._remember(hit, x, y, attacked)
        self.last = attacked, x, y, facing, areas, most - len(hit)
        self.walked_from = x, y
        self.skipped = None
        log.decision('ATTACKER', 'attack {}, {} mobs', facing, len(hit))

    def _remember(self, monsters, x, y, attacked):
        """Counts an attack on each of MONSTERS, seen when the character was at (X, Y)."""

        for box in monsters:
            left, top, right, bottom = box
            middle = x + (left + right) / 2, y + (top + bottom) / 2
            if box in self.paired:
                i = self.paired[box]
                self.hits[i] = Hit(*middle, attacked, self.hits[i].count + 1)
            else:
                self.paired[box] = len(self.hits)
                self.hits.append(Hit(*middle, attacked, 1))

    def _press(self, skills):
        """Presses the keys of SKILLS at the same time."""

        keys = [getattr(config.bot.command_book.module.Key, skill.key) for skill in skills]
        now = time.time()
        self.busy_until = now + skills[0].time
        Air.attacked = Air.attacked or Air.jumping
        for skill in skills:
            self.ready_at[skill.key] = now + skill.cooldown
        for key in keys:
            vkeys.key_down(key)
        time.sleep(self.KEY_TIME)
        for key in keys:
            vkeys.key_up(key)
