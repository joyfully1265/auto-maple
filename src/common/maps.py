"""The maps that Auto Maple knows from the game's data: their floors, portals, ropes and monster spawns.

The files are in assets/maps. export_hunt_map.py in the automaple_tools project writes them.
Positions are in game pixels from the top left of the minimap's picture. y points down.
"""

import glob
import json
import math
import os
from collections import namedtuple

import cv2
import numpy as np
from src.common import vision
from src.routine.layout import Layout
from src.routine.platforms import PIXEL


MAPS_DIR = os.path.join('assets', 'maps')

# How well the minimap has to match a map's picture. In recorded gameplay the right map scored at
# least 0.73, also with damage numbers behind it, and other maps at most 0.23
MIN_SCORE = 0.6

# How far the player's marker is above the floor they stand on, in minimap pixels
MARKER_HEIGHT = 5

# The portals between the stages of the Proving Fields: how much higher the id of the map behind them is,
# and where they come out. The data does not say that, as the game's server handles them
STAGE_PORTALS = {'Training_nxStage': (300, 'Training_pvStage'),
                 'Training_pvStage': (-300, 'Training_nxStage')}

Portal = namedtuple('Portal', ('name', 'x', 'y', 'to', 'to_portal'))


class Map:
    def __init__(self, path):
        with open(path) as file:
            data = json.load(file)
        self.id, self.name = data['id'], data['name']
        self.center = data['center']
        picture = cv2.imread(os.path.splitext(path)[0] + '.png', cv2.IMREAD_UNCHANGED)
        self.height, self.width = picture.shape[:2]
        # The game cuts off the last row, and the frame's round corners cover some more
        picture = picture[2:-3, 2:-2]
        self.picture = cv2.cvtColor(picture[:, :, :3], cv2.COLOR_BGR2GRAY)
        # The game shows through where the picture is transparent, so only the rest is compared
        self.platform_mask = (picture[:, :, 3] > 0).astype(np.uint8)

        self.floors = [(*self._place(left, y), right + self.center[0])
                       for left, right, y in data['floors']]
        self.spawns = [self._place(x, y) for x, y in data['spawns']]
        self.ropes = [(*self._place(x, top), self._place(x, bottom)[1])
                      for x, top, bottom in data['ropes']]
        self.portals = [Portal(p['name'], *self._place(p['x'], p['y']), p.get('to'),
                               p.get('to_portal')) for p in data['portals']]
        self.portals = [p._replace(to=self.id + STAGE_PORTALS[p.name][0],
                                   to_portal=STAGE_PORTALS[p.name][1])
                        if p.name in STAGE_PORTALS else p for p in self.portals]

    def _place(self, x, y):
        """Returns where the player's marker shows while they stand at (X, Y) of the game's data."""

        row = math.floor((y + self.center[1]) / PIXEL) - MARKER_HEIGHT
        return x + self.center[0], row * PIXEL

    def matches(self, minimap):
        """Returns whether MINIMAP, a BGR crop of the minimap, shows this map."""

        return self.score(minimap) >= MIN_SCORE

    def score(self, minimap):
        """Returns how well MINIMAP, a BGR crop of the minimap, matches this map, at most 1."""

        height, width = self.picture.shape
        if height > minimap.shape[0] or width > minimap.shape[1]:
            return 0
        minimap = vision.to_gray(minimap)
        if minimap.std() < 1:
            return 0            # A black screen, whose scores mean nothing
        scores = cv2.matchTemplate(minimap, self.picture, cv2.TM_CCOEFF_NORMED,
                                   mask=self.platform_mask)
        return np.nan_to_num(scores, nan=-1.0, posinf=-1.0).max()

    def layout(self):
        """Returns a Layout with all floors of this map, as if the player had walked everywhere."""

        layout = Layout('')         # Without a name it is not saved
        layout.walked = frozenset((x, y // PIXEL) for left, y, right in self.floors
                                  for x in range(max(0, math.ceil(left / PIXEL)),
                                                 min(self.width, math.floor(right / PIXEL) + 1)))
        layout.portals = [(p.x / PIXEL, p.y / PIXEL) for p in self.portals]
        layout.ropes = [(x / PIXEL, top / PIXEL, bottom / PIXEL) for x, top, bottom in self.ropes]
        layout.walked_width = self.width
        return layout

    def portal(self, name):
        return next(p for p in self.portals if p.name == name)


def load():
    """Returns all known maps."""

    return [Map(path) for path in sorted(glob.glob(os.path.join(MAPS_DIR, '*.json')))]
