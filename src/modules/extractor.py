"""Extracts the training equipment that no 3L set needs, at Libae's Laboratory in Quanah."""

import os
import time
import traceback
from collections import namedtuple
import cv2
import numpy as np
from src.common import config, gear, log, vision, vkeys


def _load(name):
    return cv2.imread(os.path.join('assets', 'extract', f'{name}.png'))


# The title of the window that extracts, and buttons
ALCHEMY = _load('alchemy')
CONFIRM = _load('confirm')                          # 'Extract ...?'
EXTRACTED_CONFIRM = _load('extracted_confirm')      # 'Extracted!'
NEXT = _load('next')                                # In a conversation
TELEPORT = _load('teleport')                        # 'Will you teleport to this map?'
PICTURE_THRESHOLD = 0.8

# In the user's screenshots these texts scored at least 0.97, and other text at most 0.71
TEXT_THRESHOLD = 0.85
# Other players' nametags can cover a part of 'Extract Equipment'. Other text scored at most 0.4
LONG_TEXT_THRESHOLD = 0.7

# A map without a minimap. In the game's data both are a single flat floor with the portal on the way
# out near its left end. For how many seconds to walk there before the first 'up', as the elevator at
# the right end of the Main Hall also reacts to that, and after how many the left end is surely reached
Room = namedtuple('Room', ('name', 'quiet_time', 'walk_time'))
LAB = Room("Libae's Laboratory", 0, 7)
HALL = Room('Main Hall', 2, 10)


def _has_qwinventory():
    """
    Imports what is needed of the qwinventory package, which reads the inventory and the tooltips.
    :return:    Whether that worked.
    """

    try:
        from qwinventory import controls, inventory, solver, tooltip
        return True
    except Exception as e:
        print(f'[!] Could not load qwinventory ({e}), extracting disabled')
        return False


class ExtractError(Exception):
    """Raised when a step did not work, with the reason."""


class Stopped(Exception):
    """Raised when the user stops the bot."""


class Extractor:
    """
    Works in the bot's thread. run() travels to the laboratory with the world map, extracts what
    gear.py does not keep, and walks back out to the Residential Zone, from where the Hunter knows the
    way. The laboratory and the Main Hall have no minimap, so this only uses the game window there.
    Positions are in pixels of the game window.
    """

    MAP_KEY, INVENTORY_KEY = 'w', 'i'

    TRIES = 3                   # How often to try a step
    TRAVEL_TIMEOUT = 8          # Seconds until the next map must be there
    WINDOW_TIMEOUT = 2.5        # Seconds until a window must be open or closed
    EXTRACT_TIMEOUT = 10
    # Seconds for which a button is clicked again and again, and how long to wait for each click
    BUTTON_TIMEOUT, CLICK_TIMEOUT = 8, 0.5
    # Seconds the mouse stays after a click. Moved away at once, about half of the clicks did nothing in
    # the user's runs, against none of 273 with this
    CLICK_REST = 0.1
    HOVER_TIME = 0.25           # Seconds until a tooltip shows
    # Where in a slot to put the mouse, from its middle. If the cursor covers a part of the tooltip,
    # the next place is tried
    HOVER_PLACES = (0, 0), (-15, -15), (15, 15)
    SETTLE = 0.4                # Seconds until the view stands still

    WALK_SPEED = 200            # Rough estimate, in pixels per second
    WALK_TIMEOUT = 30
    TAP_DISTANCE = 60           # From how far away to walk in short steps
    LOST_TIME = 1               # Seconds without the nametag after which to step aside
    # How close to Libae to stand, at each try. Talking worked from 110 pixels away in the user's
    # screenshot. Closer than about 60 the character's name and Libae's cover each other
    TALK_DISTANCES = 100, 60, 30
    # Seconds to walk back from the left end if the portal was missed, and until giving up on a room
    BACK_TIME, LEAVE_TIMEOUT = 1.5, 40

    # How many of the last steps the console shows when something did not work
    SHOWN_STEPS = 12

    # Where the mouse is out of the way: in the chat, from the left and from the bottom
    PARKED = 200, 60

    # Where the laboratory is only a black wall, from the top left of the game. The one that no window
    # covers is clicked, as the game ignores the inventory key while the Alchemy window is active
    OUTSIDE = (120, 110), (120, 200), (40, 90), (40, 200), (300, 110), (700, 110)
    # How far these windows reach, from the top left of their titles
    ALCHEMY_AREA, INVENTORY_AREA = (-12, -12, 326, 376), (-15, -15, 800, 540)
    MAP_BAR_AREA = -165, -20, 140, 20       # From the middle of the map's name
    EQUIP_TAB = 64, 31          # From the top left of the inventory's title

    # In the Alchemy window, from the top left of its title: the button, the 'x', and the slots
    EXTRACT_BUTTON, CLOSE_BUTTON = (264, 355), (310, 6)
    SLOTS, SLOT_PITCH, SLOT_SIZE = (12, 84), 50, 42
    SLOT_ROWS, SLOT_COLUMNS = 5, 6

    # The bar with the infinity sign at the bottom of a saved item, in BGR
    SAVED_COLOR = 229, 205, 45
    SAVED_PIXELS = 40

    def __init__(self):
        config.can_extract = _has_qwinventory()
        self.reader = None          # Reads tooltips. Loaded when it is first needed
        self.texts = {}
        self.steps = []             # What happened in the current run
        self.started = 0            # When it started
        self.last_distance = None   # From the character to Libae, when both were last seen

    def run(self):
        """
        Does all of it. A step that does not work ends the visit, but the character still goes back.
        :return:    Whether the character is on the way back to the monsters.
        """

        print("[~] Going to Libae's Laboratory to extract equipment")
        self.steps, self.started = [], time.time()
        window = config.capture.window
        self._step(f"start: the game window is at {window['left']}, {window['top']} and "
                   f"{window['width']} x {window['height']} big")
        try:
            try:
                self._travel()
                self._open_alchemy()
                self._extract_all()
            except ExtractError as e:
                print(f'[!] Not extracting: {e}')
                self._give_up(e)
            except Stopped:
                raise
            except Exception:           # Such as from the text recognition
                traceback.print_exc()
                print('[!] Not extracting: something went wrong')
                self._give_up(traceback.format_exc().splitlines()[-1])
            self._close_windows()
            self._leave()
            self._step('done')
            return True
        except ExtractError as e:
            print(f'[!] {e}')
            self._give_up(e)
        except Stopped:
            self._step('stopped by Start/stop')
        finally:
            vkeys.release_all()
        return False

    def _step(self, text, marks=(), say=None):
        """
        Records what happens now, and where in the window the character and MARKS are, as (name, x,
        y or None). The console only shows what is in SAY.
        """

        if say:
            # OCR can return characters that a console cannot show
            print(say.encode('ascii', 'replace').decode())
        feet = config.player_screen_pos
        marks = [*marks] + ([('you', *feet)] if feet else [])
        places = '; '.join(f'{name} at {x:.0f}' + ('' if y is None else f', {y:.0f}')
                           for name, x, y in marks)
        self._record(f'{text} ({places})' if places else text)

    def _record(self, text):
        """Adds TEXT to the steps of this run and to the log."""

        # OCR can return characters that a console cannot show
        text = text.encode('ascii', 'replace').decode()
        self.steps.append(f'{time.time() - self.started:6.1f}s  {text}')
        log.decision('EXTRACTOR', text)

    def _failed(self, text):
        """Records that a step did not work, and what the bot recognizes on the screen."""

        self._step(text)
        self._record(f'on screen: {self._seen()}')

    def _give_up(self, reason):
        """Records why the bot gives up, and shows the last steps in the console."""

        self._failed(f'gave up: {reason}')
        print('    The last steps:')
        for line in self.steps[-self.SHOWN_STEPS:]:
            print(f'    {line}')

    def _seen(self):
        """
        Describes what the bot recognizes on the screen: how well each window and button matches, of
        which 1 is a perfect match, and at least how much it takes.
        """

        frame = config.capture.frame[:, :, :3]
        seen = []
        for name, picture in (('Alchemy window', ALCHEMY), ('Next', NEXT), ('Confirm', CONFIRM),
                              ('Confirm after extracting', EXTRACTED_CONFIRM),
                              ('teleport question', TELEPORT)):
            score = cv2.minMaxLoc(cv2.matchTemplate(frame, picture, cv2.TM_CCOEFF_NORMED))[1]
            seen.append(f"{name} {'yes' if score >= PICTURE_THRESHOLD else 'no'} "
                        f'({score:.2f} of {PICTURE_THRESHOLD})')
        try:
            from qwinventory.inventory import MATCH_THRESHOLD, TemplateMatcher
            score = TemplateMatcher().find(np.ascontiguousarray(frame), -1).score
            seen.append(f"inventory {'yes' if score >= MATCH_THRESHOLD else 'no'} "
                        f'({score:.2f} of {MATCH_THRESHOLD})')
        except ImportError:
            seen.append('inventory unknown')
        for name, found in (("Libae's option to extract", self._find_option(frame)),
                            ('Libae', self._find_libae(frame)),
                            ('laboratory in the Favorite list', self._find_favorite(frame)),
                            (LAB.name, self._is_in(frame, LAB)), (HALL.name, self._is_in(frame, HALL)),
                            ("the character's name", config.player_screen_pos)):
            seen.append(f"{name} {'no' if found is None else 'yes'}")
        return ', '.join(seen)

    #############################
    #          Looking          #
    #############################
    @staticmethod
    def _frame():
        if not config.enabled:
            raise Stopped
        return config.capture.frame[:, :, :3]

    def _sleep(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self._frame()
            time.sleep(min(0.02, max(0, end - time.time())))

    def _wait(self, find, timeout):
        """Returns what FIND returns for a frame as soon as that is not None, or None after TIMEOUT."""

        end = time.time() + timeout
        while True:
            found = find(self._frame())
            if found is not None or time.time() > end:
                return found
            time.sleep(0.05)

    def _find_text(self, frame, text, dark=False, threshold=TEXT_THRESHOLD):
        """
        Returns the middle of each TEXT in FRAME, the best match first. The game draws all its small
        text like nametags. DARK text is on a bright background.
        """

        if text not in self.texts:
            self.texts[text] = vision.draw_nametag(text)
        gray = vision.to_gray(frame)
        return self._matches(255 - gray if dark else gray, self.texts[text], threshold)

    @staticmethod
    def _matches(image, template, threshold):
        height, width = template.shape[:2]
        if image.shape[0] < height or image.shape[1] < width:
            return []
        scores = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
        found = []
        while True:
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if not score >= threshold:
                return found
            found.append((x + width // 2, y + height // 2))
            scores[max(0, y - height):y + height, max(0, x - width):x + width] = -1

    def _find_picture(self, frame, picture):
        return next(iter(self._matches(frame, picture, PICTURE_THRESHOLD)), None)

    def _is_in(self, frame, room):
        """Returns True if the game says that the character is in ROOM, otherwise None."""

        return True if vision.shows_map_name(frame, room.name) else None

    def _find_favorite(self, frame):
        """Returns where the laboratory is in the Favorite list of the world map, or None."""

        title = vision.find_map_name(frame, LAB.name)
        places = [p for p in self._find_text(frame, LAB.name)
                  if title is None or max(abs(a - b) for a, b in zip(p, title)) > 5]
        return max(places, default=None)        # The list is on the right

    def _find_teleport_button(self, frame):
        """Returns where 'Confirm' is while the game asks whether to teleport, or None."""

        if self._find_picture(frame, TELEPORT) is None:
            return None
        return self._find_picture(frame, CONFIRM)

    def _find_libae(self, frame):
        """Returns the x of Libae, by the texts below them, or None."""

        found = self._find_text(frame, 'Extract Equipment', threshold=LONG_TEXT_THRESHOLD) \
            or [p for p in self._find_text(frame, 'Libae') if p[1] > frame.shape[0] / 2]
        return found[0][0] if found else None

    def _find_option(self, frame):
        found = self._find_text(frame, 'Extract training equipment obtained in Quanah.', dark=True)
        return found[0] if found else None

    def _find_alchemy(self, frame):
        """Returns the top left of the Alchemy window's title, or None."""

        middle = self._find_picture(frame, ALCHEMY)
        if middle is None:
            return None
        return middle[0] - ALCHEMY.shape[1] // 2, middle[1] - ALCHEMY.shape[0] // 2

    @staticmethod
    def _find_inventory(frame):
        """Returns qwinventory's Match of the inventory's title, or None."""

        from qwinventory.inventory import TemplateMatcher
        return TemplateMatcher().find(np.ascontiguousarray(frame))

    #############################
    #         Pressing          #
    #############################
    @staticmethod
    def _on_screen(point):
        window = config.capture.window
        return int(window['left'] + point[0]), int(window['top'] + point[1])

    def _click(self, point, button='left', times=1):
        self._frame()
        for _ in range(times):
            vkeys.click(self._on_screen(point), button)
        self._sleep(self.CLICK_REST)
        if button == 'left':        # The picture shows where the mouse really is
            x, y = self._on_screen(point)
            self._step(f'clicked at {point[0]:.0f}, {point[1]:.0f} of the window, '
                       f'which is {x}, {y} of the screen')

    def _press_button(self, find, button, text):
        """
        Clicks BUTTON until it is gone, as the game does not react to every click.
        :param find:    Returns where the button is in a frame, or None.
        :param button:  Where it is now.
        :param text:    What this does, for the log.
        :return:        Whether the button is gone.
        """

        end = time.time() + self.BUTTON_TIMEOUT
        while time.time() < end:
            self._step(text, [('click', *button)])
            self._click(button)
            self._park_mouse()          # The button looks different under the mouse
            if self._wait(lambda frame: None if find(frame) else True, self.CLICK_TIMEOUT):
                return True
            button = find(self._frame()) or button
        self._failed(f'{text}: the button is still there')
        return False

    def _park_mouse(self):
        """Moves the mouse out of the way, as it covers things and shows tooltips."""

        frame = self._frame()
        left, top, _, height = vision.game_area(frame)
        vkeys.move_mouse(self._on_screen((left + self.PARKED[0], top + height - self.PARKED[1])))
        self._sleep(0.2)

    #############################
    #         Walking           #
    #############################
    def _travel(self):
        """Goes to the laboratory with the Favorite list of the world map."""

        in_lab = lambda frame: self._is_in(frame, LAB)
        if in_lab(self._frame()):
            self._step('already in the laboratory')
            return
        for _ in range(self.TRIES):
            self._park_mouse()
            button = self._find_teleport_button(self._frame())
            if button is None:
                place = self._find_favorite(self._frame())
                if place is None:
                    vkeys.press(self.MAP_KEY, 1)
                    place = self._wait(self._find_favorite, self.WINDOW_TIMEOUT)
                if place is None:
                    self._failed(f"pressed '{self.MAP_KEY}', but the laboratory is not in the list")
                    continue
                self._step('double-clicking the laboratory in the Favorite list', [('click', *place)])
                self._click(place, times=2)
                button = self._wait(self._find_teleport_button, self.WINDOW_TIMEOUT)
            if button:
                self._press_button(self._find_teleport_button, button, 'pressing Confirm to teleport')
            else:
                self._failed('the game did not ask whether to teleport')
            if self._wait(in_lab, self.TRAVEL_TIMEOUT):
                self._step('arrived in the laboratory')
                self._park_mouse()
                self._sleep(1)
                if self._find_favorite(self._frame()):
                    vkeys.press(self.MAP_KEY, 1)        # The world map is still open
                    self._sleep(0.5)
                return
            self._failed('still not in the laboratory')
        raise ExtractError(f"could not travel with '{LAB.name}' in the world map's Favorite list")

    def _walk(self, distance, tolerance, goal):
        """
        Walks until DISTANCE() is at most TOLERANCE. It returns how many pixels to go, to the left if
        negative, or None if that is unknown right now. GOAL is its name for the log. Returns whether
        that worked.
        """

        end = time.time() + self.WALK_TIMEOUT
        seen, direction = time.time(), 'right'
        try:
            while time.time() < end:
                self._frame()
                left = distance()
                if left is None:
                    if time.time() - seen > self.LOST_TIME:
                        # Someone else's nametag covers the character's, so step out from under it
                        self._step(f'to {goal}: cannot see where the character is, '
                                   f'stepping {direction}')
                        vkeys.release_all()
                        vkeys.press(direction, 1, down_time=0.2)
                        seen = time.time()
                    time.sleep(0.02)
                    continue
                seen = time.time()
                if abs(left) <= tolerance:
                    vkeys.release_all()
                    self._sleep(self.SETTLE)
                    left = distance()
                    if left is not None and abs(left) <= tolerance:
                        self._step(f'to {goal}: there')
                        return True
                    continue
                direction = 'left' if left < 0 else 'right'
                if abs(left) <= tolerance + self.TAP_DISTANCE:
                    vkeys.release_all()
                    self._step(f'to {goal}: {left:.0f} pixels to go, short step {direction}')
                    # To the middle of the last stretch that is close enough
                    step = abs(left) - tolerance / 2
                    vkeys.press(direction, 1, down_time=max(0.04, step / self.WALK_SPEED * 0.7))
                    self._sleep(self.SETTLE)
                elif not vkeys.is_held(direction):
                    vkeys.release_all()
                    self._step(f'to {goal}: {left:.0f} pixels to go, walking {direction}')
                    vkeys.key_down(direction)
                time.sleep(0.02)
            self._failed(f'to {goal}: not there after {self.WALK_TIMEOUT} seconds')
            return False
        finally:
            vkeys.release_all()

    def _walk_to_libae(self, talk_distance):
        if config.capture.nametag is None:
            raise ExtractError('enter the character name in the Settings tab')

        def distance():
            feet, libae = config.player_screen_pos, self._find_libae(self._frame())
            if feet is None or libae is None:
                # Next to Libae the names and titles of the two cover each other
                near = self.last_distance is not None \
                    and abs(self.last_distance) <= talk_distance + self.TAP_DISTANCE
                return 0 if near else None
            self.last_distance = libae - feet[0]
            return self.last_distance

        if not self._walk(distance, talk_distance, 'Libae'):
            raise ExtractError('could not get to Libae')
        self._step(f'next to Libae, who was {self.last_distance:.0f} pixels away when last seen')

    def _leave(self):
        """Walks through the portals to the Residential Zone, if the character is in the laboratory."""

        if self._is_in(self._frame(), LAB):
            self._leave_room(LAB)
            if not self._wait(lambda frame: self._is_in(frame, HALL), self.TRAVEL_TIMEOUT):
                raise ExtractError(f"Did not get to '{HALL.name}'")
        elif not self._is_in(self._frame(), HALL):
            return                      # Never got there
        self._leave_room(HALL)
        self._sleep(1)

    def _leave_room(self, room):
        """
        Walks left through ROOM and presses 'up' again and again, until the character is in the portal.
        This does not need to know where the character is, as the chat, the menus and other players can
        cover the nametag.
        """

        in_room = lambda frame: self._is_in(frame, room)
        self._sleep(self.SETTLE)
        self._step(f"walking left to the portal of '{room.name}'")
        start = time.time()
        direction, turn = 'left', start + room.walk_time
        try:
            vkeys.key_down(direction)
            self._sleep(room.quiet_time)
            while time.time() < start + self.LEAVE_TIMEOUT:
                vkeys.press('up', 1, down_time=0.05, up_time=0.03)
                if not in_room(self._frame()):
                    vkeys.release_all()
                    if not self._wait(in_room, 1):
                        self._step(f"left '{room.name}'")
                        return
                    vkeys.key_down(direction)
                elif time.time() > turn:
                    # The portal was missed on the way, so go past it again
                    direction = 'right' if direction == 'left' else 'left'
                    turn = time.time() + (self.BACK_TIME if direction == 'right' else 2 * self.BACK_TIME)
                    self._step(f'missed the portal, walking {direction}')
                    vkeys.release_all()
                    vkeys.key_down(direction)
        finally:
            vkeys.release_all()
        raise ExtractError(f"Could not get out of '{room.name}'")

    #############################
    #          Windows          #
    #############################
    def _open_alchemy(self):
        """Walks to Libae and talks to them until the Alchemy window is open."""

        self.last_distance = None
        for talk_distance in self.TALK_DISTANCES:
            option = self._find_option(self._frame())
            if option is None:
                self._walk_to_libae(talk_distance)
                key = config.bot.config['Interact']
                self._step(f"pressing '{key}' to talk to Libae")
                vkeys.press(key, 1, down_time=0.15)
                option = self._wait(self._find_option, self.WINDOW_TIMEOUT)
            if option is None:
                self._failed('no conversation with Libae, or without the option to extract')
                continue
            self._step('choosing to extract', [('click', *option)])
            self._click(option)
            self._park_mouse()
            if self._wait(self._find_alchemy, self.WINDOW_TIMEOUT):
                return
            button = self._find_picture(self._frame(), NEXT)
            if button:
                self._step('pressing Next', [('click', *button)])
                self._click(button)
                self._park_mouse()
                if self._wait(self._find_alchemy, self.WINDOW_TIMEOUT):
                    return
            self._failed('the Alchemy window did not open')
        raise ExtractError('Libae did not open the Alchemy window')

    def _press_inventory_key(self):
        """Opens or closes the inventory, after a click next to all windows."""

        frame = self._frame()
        windows = []
        alchemy, inventory = self._find_alchemy(frame), self._find_inventory(frame)
        if alchemy:
            windows.append((alchemy, self.ALCHEMY_AREA))
        if inventory:
            windows.append((inventory.box, self.INVENTORY_AREA))
        bar = vision.find_map_name(frame, LAB.name)
        if bar:
            windows.append((bar, self.MAP_BAR_AREA))
        game_left, game_top, _, _ = vision.game_area(frame)
        for x, y in self.OUTSIDE:
            x, y = game_left + x, game_top + y
            if not any(left <= x - title[0] <= right and top <= y - title[1] <= bottom
                       for title, (left, top, right, bottom) in windows):
                self._step('clicking outside the windows', [('click', x, y)])
                self._click((x, y))
                self._park_mouse()      # The inventory can open right there, with the mouse on its title
                break
        else:
            self._step('the windows cover every place to click outside them')
        self._step(f"pressing '{self.INVENTORY_KEY}' for the inventory")
        vkeys.press(self.INVENTORY_KEY, 1)

    def _close_inventory(self):
        for _ in range(self.TRIES):
            if self._find_inventory(self._frame()) is None:
                return
            self._press_inventory_key()
            self._wait(lambda frame: None if self._find_inventory(frame) else True,
                       self.WINDOW_TIMEOUT)
        raise ExtractError('the inventory does not close')

    def _open_inventory(self):
        """
        Opens the Equip tab of the inventory, in front of other windows.
        :return:    The frame that shows it, and its slots with an item, as qwinventory's SlotPoints.
        """

        from qwinventory import controls
        from qwinventory.inventory import EMPTY_SLOT_TEMPLATE, INVALID_SLOT_TEMPLATE, \
            INVENTORY_GRID, TemplateMatcher

        self._park_mouse()
        self._close_inventory()
        for _ in range(self.TRIES):
            self._press_inventory_key()
            if self._wait(self._find_inventory, self.WINDOW_TIMEOUT):
                break
            self._failed('the inventory did not open')
        else:
            raise ExtractError('the inventory did not open')
        self._sleep(0.3)

        selected = lambda f: True if controls.is_equip_tab(np.ascontiguousarray(f)) else None
        for _ in range(self.TRIES):
            anchor = self._find_inventory(self._frame())
            if anchor is None:
                raise ExtractError('the inventory was closed')
            tab = [a + b for a, b in zip(anchor.box, self.EQUIP_TAB)]
            self._step('selecting the Equip tab', [('click', *tab)])
            self._click(tab)
            self._park_mouse()
            if self._wait(selected, self.WINDOW_TIMEOUT):
                break
            self._failed('the Equip tab is not selected')
        else:
            raise ExtractError('the Equip tab of the inventory did not open')
        self._sleep(0.2)
        frame = np.ascontiguousarray(self._frame())
        anchor = self._find_inventory(frame)
        if anchor is None:
            raise ExtractError('the inventory was closed')
        # There can be empty slots between the items
        empty = [TemplateMatcher(path) for path in (EMPTY_SLOT_TEMPLATE, INVALID_SLOT_TEMPLATE)]
        slots = [slot for slot in INVENTORY_GRID.slot_points(anchor.box, frame.shape[:2])
                 if not any(matcher.matches(frame, slot.box) for matcher in empty)]
        return frame, slots

    def _is_saved(self, frame, slot):
        """Returns whether the item in SLOT has the bar with the infinity sign."""

        left, _, right, bottom = slot.box
        bar = frame[bottom - 6:bottom + 1, left:right].astype(int)
        return np.count_nonzero(np.abs(bar - self.SAVED_COLOR).max(axis=2) < 15) >= self.SAVED_PIXELS

    #############################
    #        Extracting         #
    #############################
    def _extract_all(self):
        """
        Reads all equipment, and puts what is not kept into the Alchemy window right away. Extracts that
        whenever the window is full, and at the end.
        """

        if self.reader is None:
            print('[~] Loading the text recognition')
            from qwinventory.tooltip import PaddleTooltipReader
            self.reader = PaddleTooltipReader()

        capacity = self.SLOT_ROWS * self.SLOT_COLUMNS
        seen, full = set(), True
        while full:
            frame, slots = self._open_inventory()
            added, full = 0, False
            for slot in slots:
                place = slot.section, slot.column, slot.row
                if place in seen:
                    continue
                if added == capacity:
                    full = True
                    break
                seen.add(place)
                if self._is_saved(frame, slot) or self._read(slot) != gear.EXTRACT:
                    continue
                self._click((slot.center_x, slot.center_y), 'right')
                added += 1
                self._step(f'put it into the Alchemy window, {added} so far')
            if added == 0:
                self._step('nothing to extract', say='Nothing to extract')
                return
            self._extract(added)
            if config.extract_dry_run:
                if full:
                    self._step('dry run: the Alchemy window is full, the other items were not read',
                               say='The window is full, so the other items were not read')
                return

    def _read(self, slot):
        """
        Returns what gear.judge() decides about the item in SLOT. As long as that is unclear, the mouse
        goes to another place in the slot, and the tooltip is read again.
        """

        from qwinventory.parse import capture_equip_tooltip

        verdict = gear.UNCLEAR
        for place in self.HOVER_PLACES:
            x, y = slot.center_x + place[0], slot.center_y + place[1]
            self._frame()
            vkeys.move_mouse(self._on_screen((x, y)))
            self._sleep(self.HOVER_TIME)
            tooltip = capture_equip_tooltip(np.ascontiguousarray(self._frame()))
            verdict, reason = gear.UNCLEAR, 'no tooltip found'
            if tooltip is not None:
                verdict, reason = gear.judge(gear.read_rows(self.reader, tooltip))
            last = verdict != gear.UNCLEAR or place == self.HOVER_PLACES[-1]
            short = reason.replace("Libae's Supercharged ", '')
            self._step(f'{verdict}: {reason}', [('item', x, y)],
                       say=f'{verdict:<8} {short}' if last else None)
            if verdict != gear.UNCLEAR:
                break
        return verdict

    def _extract(self, added):
        """Extracts what is in the Alchemy window, which must be as many items as ADDED."""

        self._park_mouse()
        self._close_inventory()

        alchemy = self._wait(self._find_alchemy, self.WINDOW_TIMEOUT)
        if alchemy is None:
            raise ExtractError('the Alchemy window was closed')
        count = self._count_items(self._frame(), alchemy)
        self._step(f'{count} items are in the Alchemy window, {added} were put in')
        if count != added:
            raise ExtractError(f'{count} instead of {added} items are in the Alchemy window')
        if config.extract_dry_run:
            self._step("dry run: not pressing 'Extract'", say=f'Dry run: {added} items not extracted')
            return
        confirm = lambda frame: self._find_picture(frame, CONFIRM)
        extracted = lambda frame: self._find_picture(frame, EXTRACTED_CONFIRM)
        for _ in range(self.TRIES):
            place = [a + b for a, b in zip(alchemy, self.EXTRACT_BUTTON)]
            self._step('pressing Extract', [('click', *place)])
            self._click(place)
            self._park_mouse()
            button = self._wait(confirm, self.WINDOW_TIMEOUT)
            if button:
                break
            self._failed('the game did not ask to confirm')
        else:
            raise ExtractError('the game did not ask to confirm')
        if not self._press_button(confirm, button, 'pressing Confirm to extract'):
            raise ExtractError("the game did not react to 'Confirm'")
        button = self._wait(extracted, self.EXTRACT_TIMEOUT)
        if button is None:
            raise ExtractError('the game did not say that the items were extracted')
        self._press_button(extracted, button, 'pressing Confirm after extracting')
        self._step(f'extracted {added} items', say=f'Extracted {added} items')

    def _count_items(self, frame, alchemy):
        """Returns how many slots of the Alchemy window have an item, all of which have black lines."""

        count = 0
        for row in range(self.SLOT_ROWS):
            for column in range(self.SLOT_COLUMNS):
                x = alchemy[0] + self.SLOTS[0] + column * self.SLOT_PITCH
                y = alchemy[1] + self.SLOTS[1] + row * self.SLOT_PITCH
                slot = frame[y + 4:y + self.SLOT_SIZE - 4, x + 4:x + self.SLOT_SIZE - 4]
                count += np.count_nonzero(slot.max(axis=2) < 60) >= 20
        return count

    def _close_windows(self):
        """Closes what is still open, also after a step that did not work."""

        for _ in range(2 * self.TRIES):
            self._park_mouse()
            frame = self._frame()
            alchemy = self._find_alchemy(frame)
            cancel = self._find_picture(frame, CONFIRM)
            done = self._find_picture(frame, EXTRACTED_CONFIRM)
            if done:
                self._click(done)
            elif cancel or self._find_option(frame):
                vkeys.press('esc', 1)
            elif self._find_favorite(frame):
                vkeys.press(self.MAP_KEY, 1)
            elif self._inventory_open(frame):
                self._press_inventory_key()
            elif alchemy:
                self._click([a + b for a, b in zip(alchemy, self.CLOSE_BUTTON)])
            else:
                return
            self._sleep(0.5)

    def _inventory_open(self, frame):
        return self._find_inventory(frame) is not None
