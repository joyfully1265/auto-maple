"""
A module for finding a way between the platforms of a map. It only knows the places where the
player has walked, which the Layout remembers for routines that turn record_layout on.
"""

import math
from collections import namedtuple
from heapq import heappush, heappop


PIXEL = 16              # Game pixels per minimap pixel
# Recorded places belong to the same platform if they are at most this far apart, in game pixels
GAP, RISE = 5 * PIXEL, 1.5 * PIXEL
# How far a position on the minimap can be from its platform, in game pixels
NEAR = 48
# How far a drop can fall, in game pixels
DROP_HEIGHT = 600
# Distance between the places on a platform from which the moves are worked out, in game pixels
STEP = 8
# How far to stay away from the ends of the area from which a move works, in game pixels
MARGIN = 24
# Narrower areas are hard to stop in, so a route only goes through them if it has to
NARROW = 100
# How far up jumps stay away from portals, in game pixels, as the up key enters them
PORTAL_NEAR = 64
# How far up jumps and drops stay away from ropes, in game pixels, as the player would grab them
ROPE_NEAR = 40
# Rough estimates of how long it takes to walk one game pixel, to do one move, and to stop in
# a narrow area, in seconds
WALK_TIME, MOVE_TIME, NARROW_TIME = 1 / 200, 1, 3


# What the player's class can do, in game pixels. LANDING takes how much higher a platform is and
# returns how far a leap to the side goes before it lands there, or None if it is too high.
Reach = namedtuple('Reach', ('up', 'landing'))

# One move of a route: go to a place between LEFT and RIGHT, best at X, then DO 'up', 'down',
# 'left' or 'right' to get to platform TO
Hop = namedtuple('Hop', ('do', 'left', 'right', 'x', 'to'))


def travel_time(distance, reach):
    """
    Returns roughly how long it takes to go DISTANCE along a platform, in seconds. The player
    leaps while the place is far away and walks the rest.
    """

    leap = reach.landing(0)
    leaps = distance // leap
    return min(distance * WALK_TIME, leaps * MOVE_TIME + (distance - leaps * leap) * WALK_TIME)


class Platform:
    """Recorded places that can be walked between without a jump, from left to right."""

    def __init__(self, places):
        self.places = sorted(places)
        self.left, self.right = self.places[0][0], self.places[-1][0]

    def height(self, x):
        """Returns y at X, or at the nearest end if X is beside the platform."""

        before = max((p for p in self.places if p[0] <= x), default=self.places[0])
        after = min((p for p in self.places if p[0] >= x), default=self.places[-1])
        if after[0] == before[0]:
            return before[1]
        return before[1] + (after[1] - before[1]) * (x - before[0]) / (after[0] - before[0])

    def spans(self, x):
        return self.left <= x <= self.right


class Platforms:
    """The platforms of one map, in game pixels from the minimap's top left. y points down."""

    def __init__(self, places, portals=(), ropes=()):
        self.all = self._connect(sorted(places))
        self.portals = portals          # As (x, y)
        self.ropes = ropes              # As (x, top, bottom)
        self._hops = {}

    @staticmethod
    def _connect(places):
        groups = []
        for x, y in places:
            near = [g for g in groups if any(x - a <= GAP and abs(y - b) <= RISE for a, b in g[-8:])]
            groups = [g for g in groups if g not in near]
            groups.append(sorted(sum(near, [])) + [(x, y)])
        return [Platform(g) for g in groups if len(g) > 1]

    def at(self, x, y):
        """Returns the index of the platform at (X, Y), or None if there is none."""

        near = [(abs(p.height(x) - y), i) for i, p in enumerate(self.all)
                if p.left - NEAR <= x <= p.right + NEAR]
        distance, i = min(near, default=(math.inf, None))
        return i if distance <= NEAR else None

    def above(self, i, x, up):
        """
        Returns the platform that an up jump of UP pixels from platform I ends on, or None. It
        passes through platforms on the way up and lands on the highest one.
        """

        y = self.all[i].height(x)
        if any(abs(x - a) < PORTAL_NEAR and abs(y - b) <= NEAR for a, b in self.portals) \
                or any(abs(x - a) < ROPE_NEAR and top < y and bottom > y - up
                       for a, top, bottom in self.ropes):
            return None
        reached = [(p.height(x), n) for n, p in enumerate(self.all)
                   if n != i and p.spans(x) and y - up <= p.height(x) < y]
        return min(reached)[1] if reached else None

    def below(self, i, x):
        """Returns the platform that a drop from platform I at X ends on, or None."""

        y = self.all[i].height(x)
        if any(abs(x - a) < ROPE_NEAR and abs(y - top) <= NEAR for a, top, _ in self.ropes):
            return None
        reached = [(p.height(x), n) for n, p in enumerate(self.all)
                   if n != i and p.spans(x) and y < p.height(x) < y + DROP_HEIGHT]
        return min(reached)[1] if reached else None

    def beside(self, i, x, sign, landing):
        """
        Returns the platform that a leap from platform I at X to the left (SIGN -1) or right (1)
        ends on, and where, or None if it stays on platform I or finds none.
        """

        y = self.all[i].height(x)
        reached = []
        for n, p in enumerate(self.all):
            distance = landing(y - p.height(x + sign * 300))
            if distance is not None and p.spans(x + sign * distance):
                reached.append((distance, n, x + sign * distance))
        if not reached:
            return None
        _, n, end = min(reached)            # The first one that it comes down on
        return None if n == i else (n, end)

    def hops(self, i, reach):
        """Returns every move from platform I to another, as (do, left, right, to, how far it goes)."""

        if (i, reach) in self._hops:
            return self._hops[i, reach]
        platform, found = self.all[i], []

        def ends(do, x):
            if do == 'up':
                to = self.above(i, x, reach.up)
            elif do == 'down':
                to = self.below(i, x)
            else:
                return self.beside(i, x, -1 if do == 'left' else 1, reach.landing) or (None, x)
            return to, x

        for do in ('up', 'down', 'left', 'right'):
            run = None                      # The current area with the same result: to, left, right, how far
            for x in range(math.ceil(platform.left), math.floor(platform.right) + 1, STEP):
                to, end = ends(do, x)
                if run and run[0] == to:
                    run[2] = x
                    continue
                if run:
                    found.append((do, run[1], run[2], run[0], run[3]))
                run = None if to is None else [to, x, x, end - x]
            if run:
                found.append((do, run[1], run[2], run[0], run[3]))
        self._hops[i, reach] = [h for h in found if h[2] - h[1] >= 2 * STEP]
        return self._hops[i, reach]

    def route(self, start, x, end, target_x, reach, failed=()):
        """
        Returns the fastest way from X on platform START to TARGET_X on platform END, as a list
        of Hops, or None if there is none. FAILED has the moves that led nowhere, as
        (platform, do, to, x). They are not tried again near that x.
        """

        fringe, done, count = [(0, 0, start, x, [])], set(), 0
        while fringe:
            time, _, i, x, hops = heappop(fringe)
            if i is None:
                return hops
            if (i, round(x)) in done:
                continue
            done.add((i, round(x)))
            if i == end:
                count += 1
                heappush(fringe, (time + travel_time(abs(target_x - x), reach), count, None, x, hops))
            for do, left, right, to, far in self.hops(i, reach):
                for platform, *move, place in failed:
                    if (platform, *move) == (i, do, to) and left <= place <= right:
                        if right - place < place - left:
                            right = place - 2 * PIXEL
                        else:
                            left = place + 2 * PIXEL
                if right - left < 2 * STEP:
                    continue
                margin = min(MARGIN, (right - left) / 2)
                # The very ends are not safe: the player may have slid off while recording
                inset = min(PIXEL, margin)
                # The nearest place, and the one nearest to the target
                for goal in {x, target_x}:
                    place = min(max(goal, left + margin), right - margin)
                    cost = travel_time(abs(place - x), reach) + MOVE_TIME
                    if right - left < NARROW:
                        cost += NARROW_TIME
                    count += 1
                    heappush(fringe, (time + cost, count, to, place + far,
                                      hops + [Hop(do, left + inset, right - inset, place, to)]))
        return None
