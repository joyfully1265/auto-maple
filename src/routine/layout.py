"""A module for saving map layouts and determining shortest paths."""

import os
import cv2
import math
import pickle
from src.common import config, settings, utils
from src.routine.platforms import PIXEL, Platforms
from os.path import join, isfile, splitext, basename
from heapq import heappush, heappop


class Node:
    """Represents a vertex on a quadtree."""

    def __init__(self, x, y):
        """
        Creates a new Node at (X, Y). Also initializes the Node's children.
        :param x:   The x position of the node.
        :param y:   The y position of the node.
        """

        self.x = x
        self.y = y
        self.up_left = None
        self.up_right = None
        self.down_left = None
        self.down_right = None

    def children(self):
        """
        Returns an array of this Node's children if they exist.
        :return:    This Node's children.
        """

        result = []
        if self.up_left:
            result.append(self.up_left)
        if self.up_right:
            result.append(self.up_right)
        if self.down_left:
            result.append(self.down_left)
        if self.down_right:
            result.append(self.down_right)
        return result

    def __str__(self):
        """
        Returns a string representation of this Node as a coordinate point.
        :return:    A string of the form '(x, y)'.
        """

        return str(tuple(self))

    def __iter__(self):
        """
        Support converting a Node into a tuple.
        :return:    This Node's x and y positions.
        """

        yield self.x
        yield self.y


class Layout:
    """Uses a quadtree to represent possible player positions in a map layout."""

    TOLERANCE = settings.move_tolerance / 2
    WALK_TIME = 0.4         # Seconds at the same height after which the player surely walks

    # Files of older Layouts do not have these
    walked = frozenset()    # Where the player has walked, in minimap pixels
    walked_width = None     # The width of the minimap that these are on
    # What the arrow keys can get the player into, if it is known, in minimap pixels
    portals = ()            # As (x, y)
    ropes = ()              # As (x, top, bottom)
    game_width = None       # The width of the minimap in the game, once the routine has run there
    seen, known, unsaved = (), (None, None), False

    def __init__(self, name):
        """
        Creates a new Layout object with the given NAME.
        :param name:     The name of this layout.
        """

        self.name = name
        self.root = None

    @utils.run_if_enabled
    def add(self, x, y):
        """
        Adds a Node to the quadtree at position (X, Y) if it does not already exist.
        :param x:   The x-position of the new point.
        :param y:   The y-position of the new point.
        :return:    None
        """

        def add_helper(node):
            if not node:
                return Node(x, y)
            if y >= node.y and x < node.x:
                node.up_left = add_helper(node.up_left)
            elif y >= node.y and x >= node.x:
                node.up_right = add_helper(node.up_right)
            elif y < node.y and x < node.x:
                node.down_left = add_helper(node.down_left)
            else:
                node.down_right = add_helper(node.down_right)
            return node

        def check_collision(point):
            return utils.distance(tuple(point), (x, y)) >= Layout.TOLERANCE

        checks = map(check_collision, self.search(x - Layout.TOLERANCE,
                                                  x + Layout.TOLERANCE,
                                                  y - Layout.TOLERANCE,
                                                  y + Layout.TOLERANCE))
        if all(checks):
            self.root = add_helper(self.root)

    def watch(self, position, now, width):
        """
        Remembers where the player walks, also while they play without the bot. Should be called
        with every new POSITION on the minimap, which is WIDTH pixels wide, and the time in seconds.
        A place counts if the player has moved sideways at the same height for WALK_TIME seconds:
        in a jump the height changes, and on a rope they do not move sideways.
        """

        x, y = (round(v * width) for v in position)
        self.seen = [s for s in self.seen if 0 <= now - s[0] <= Layout.WALK_TIME + 0.1] + [(now, x, y)]
        if now - self.seen[0][0] < Layout.WALK_TIME:
            return
        xs, ys = [s[1] for s in self.seen], [s[2] for s in self.seen]
        if max(xs) > min(xs) and max(ys) - min(ys) <= 1 and (x, y) not in self.walked:
            self.walked = self.walked | {(x, y)}
            self.unsaved = True

    def platforms(self):
        """Returns the Platforms made up by the places where the player has walked."""

        if self.known[0] is not self.walked:
            self.known = self.walked, Platforms(
                [(x * PIXEL, y * PIXEL) for x, y in self.walked],
                [(x * PIXEL, y * PIXEL) for x, y in self.portals],
                [(x * PIXEL, a * PIXEL, b * PIXEL) for x, a, b in self.ropes])
        return self.known[1]

    def fit(self, width):
        """
        Moves the places where the player has walked to a minimap that is WIDTH pixels wide. The
        game widens the minimap for a long map name, and keeps the map in the middle.
        """

        if width == self.walked_width:
            return
        shift = int((width - (self.walked_width or width)) / 2)
        self.walked = frozenset((x + shift, y) for x, y in self.walked)
        self.portals = [(x + shift, y) for x, y in self.portals]
        self.ropes = [(x + shift, top, bottom) for x, top, bottom in self.ropes]
        self.walked_width = width

    def remember_width(self, width):
        """Remembers WIDTH as that of the game's minimap."""

        if width != self.game_width:
            self.game_width = width
            self.unsaved = True

    def search(self, x_min, x_max, y_min, y_max):
        """
        Returns a list of all Nodes bounded horizontally by X_MIN and X_MAX, and bounded
        vertically by Y_MIN and Y_MAX.
        :param x_min:   The left boundary of the range.
        :param x_max:   The right boundary of the range.
        :param y_min:   The bottom boundary of the range.
        :param y_max:   The top boundary of the range.
        :return:        A list of all Nodes in the range.
        """

        nodes = []

        def search_helper(node):
            if node:
                if x_min <= node.x <= x_max and y_min <= node.y <= y_max:
                    nodes.append(node)
                if x_min < node.x:
                    if y_min < node.y:
                        search_helper(node.down_left)
                    if y_max >= node.y:
                        search_helper(node.up_left)
                if x_max >= node.x:
                    if y_min < node.y:
                        search_helper(node.down_right)
                    if y_max >= node.y:
                        search_helper(node.up_right)

        search_helper(self.root)
        return nodes

    def shortest_path(self, source, target):
        """
        Returns the shortest path from A to B using horizontal and vertical teleports.
        This method uses a variant of the A* search algorithm.
        :param source:  The position to start at.
        :param target:  The destination.
        :return:        A list of all Nodes on the shortest path in order.
        """

        reach_x, reach_y = reach = settings.move_reach()
        fringe = []
        vertices = [source]
        distances = [0]
        edge_to = [0]

        def push_neighbors(index):
            """
            Adds possible Nodes that can be reached from POINT (using only one or
            two teleports) to the fringe. The Nodes that are returned are all closer
            to TARGET than POINT is.
            :param index:   The index of the current position.
            :return:        None
            """

            point = vertices[index]

            def push_best(nodes):
                """
                Pushes the Node closest to TARGET to the fringe.
                :param nodes:   A list of points to compare.
                :return:        None
                """

                if nodes:
                    points = [tuple(n) for n in nodes]
                    closest = utils.closest_point(points, target)

                    # Push to the fringe
                    distance = distances[index] + utils.distance(point, closest)
                    heuristic = distance + utils.distance(closest, target)
                    heappush(fringe, (heuristic, len(vertices)))

                    # Update vertex and edge lists to include the new node
                    vertices.append(closest)
                    distances.append(distance)
                    edge_to.append(index)

            x_error = (target[0] - point[0])
            y_error = (target[1] - point[1])
            delta_x, delta_y = reach_x / math.sqrt(2), reach_y / math.sqrt(2)

            # Push best possible node using horizontal teleport
            if abs(x_error) > reach_x:
                if x_error > 0:
                    x_min = point[0] + reach_x / 4
                    x_max = point[0] + reach_x * 2
                else:
                    x_min = point[0] - reach_x * 2
                    x_max = point[0] - reach_x / 4
                candidates = self.search(x_min,
                                         x_max,
                                         point[1] - delta_y,
                                         point[1] + delta_y)
                push_best(candidates)

            # Push best possible node using vertical teleport
            if abs(y_error) > reach_y:
                if y_error > 0:
                    y_min = point[1] + reach_y / 4
                    y_max = 1
                else:
                    y_min = 0
                    y_max = point[1] - reach_y / 4
                candidates = self.search(point[0] - delta_x,
                                         point[0] + delta_x,
                                         y_min,
                                         y_max)
                push_best(candidates)

        # Perform the A* search algorithm
        i = 0
        while not utils.within(vertices[i], target, reach):
            push_neighbors(i)
            if len(fringe) == 0:
                break
            i = heappop(fringe)[1]

        # Extract and return shortest path
        path = [target]
        while i != 0:
            path.append(vertices[i])
            i = edge_to[i]

        path.append(source)
        path = list(reversed(path))
        config.path = path.copy()
        return path

    def draw(self, image):
        """
        Draws the points in this QuadTree onto IMAGE using in-order traversal.
        :param image:   The image to draw on.
        :return:        None
        """

        def draw_helper(node):
            if node:
                draw_helper(node.up_left)
                draw_helper(node.down_left)

                center = utils.convert_to_absolute(tuple(node), image)
                cv2.circle(image, center, 1, (255, 165, 0), -1)

                draw_helper(node.up_right)
                draw_helper(node.down_right)

        draw_helper(self.root)
        if self.walked and config.capture.minimap_sample is not None:
            ratio = image.shape[1] / config.capture.minimap_sample.shape[1]
            for x, y in self.walked:
                cv2.circle(image, (round(x * ratio), round(y * ratio)), 1, (255, 165, 0), -1)

    @staticmethod
    def load(routine):
        """
        Loads the Layout object associated with ROUTINE. Creates and returns a
        new Layout if the specified Layout does not exist.
        :param routine:     The routine associated with the desired Layout.
        :return:            A Layout instance.
        """

        layout_name = name_for(routine)
        target = os.path.join(get_layouts_dir(), layout_name)
        if isfile(target):
            print(f" -  Found existing Layout file at '{target}'.")
            with open(target, 'rb') as file:
                return pickle.load(file)
        else:
            print(f" -  Created new Layout file at '{target}'.")
            new_layout = Layout(layout_name)
            new_layout.save()
            return new_layout

    def __getstate__(self):
        return {'name': self.name, 'root': self.root, 'walked': self.walked,
                'walked_width': self.walked_width, 'game_width': self.game_width}

    def save_changes(self):
        """
        Saves this Layout if the player walked to a new place or the width of the minimap is new,
        also while the bot is off.
        """

        if self.unsaved:
            self.unsaved = False
            self._write()

    def save_as(self, routine):
        """
        Saves this Layout as that of the file ROUTINE, also while the bot is off, and keeps saving it
        there from now on. An empty Layout does not replace one that was recorded before.
        :param routine:     The path of the routine file.
        :return:            None
        """

        name = name_for(routine)
        empty = self.root is None and not self.walked
        if empty and isfile(join(get_layouts_dir(), name)):
            return
        self.name = name
        self.unsaved = False
        self._write()

    @utils.run_if_enabled
    def save(self):
        """
        Pickles this Layout instance to a file that is named after the routine in which
        this Layout was generated.
        :return:    None
        """

        self._write()

    def _write(self):
        if not self.name:       # No routine file to name it after
            return
        layouts_dir = get_layouts_dir()
        if not os.path.exists(layouts_dir):
            os.makedirs(layouts_dir)
        with open(join(layouts_dir, self.name), 'wb') as file:
            pickle.dump(self, file)


def name_for(routine):
    """Returns the name of the Layout that belongs to the file ROUTINE."""

    return splitext(basename(routine))[0]


def get_layouts_dir():
    return os.path.join(config.RESOURCES_DIR, 'layouts', config.bot.command_book.name)
