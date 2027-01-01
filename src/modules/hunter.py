"""Keeps the character on the right map, and goes back into one whose time ran out."""

import os
import time
import cv2
from src.common import config, log, maps, utils, vision, vkeys
from src.modules.extractor import CONFIRM, Extractor
from src.routine.components import Walk, stand
from src.routine.layout import Layout
from src.routine.platforms import PIXEL

# In the party window: its button to leave, and its title
LEAVE_PARTY = cv2.imread('assets/party/leave.png', 0)
PARTY_TITLE = cv2.imread('assets/party/title.png', 0)
CONFIRM_BUTTON = cv2.cvtColor(CONFIRM, cv2.COLOR_BGR2GRAY)
BUTTON_THRESHOLD = 0.85


class Hunter:
    """
    Works in the bot's thread. ready() keeps the character on the right map: from the entrance it
    takes them back in through the portal.

    Positions are in game pixels from the top left of the minimap, as in platforms.py.
    """

    MINIMAP_DEBUG_DIR = os.path.join(config.DEBUG_DIR, 'minimap')

    MAP_LOST = 1.5          # Seconds without the map's minimap after which it is looked for again
    MAP_UNKNOWN = 15        # Seconds after which the character must be on some other map
    FADE_TIMEOUT = 3        # How long to wait for the minimap's frame, as something may cover it
    TIMER_MARGIN = 2        # Seconds before the end of the timer in which the map may change
    TIMER_LOG_INTERVAL = 60     # Seconds between two lines about the timer in the log

    PORTAL_X, PORTAL_Y = 100, 2 * PIXEL     # From where to walk to a portal in short steps
    # At most how many of these steps, and how long one is for a single minimap pixel, in seconds
    LINE_UP_STEPS, LINE_UP_TIME = 10, 0.09
    ENTER_TIMEOUT = 3       # How long a portal may take
    ENTER_TRIES = 15        # How often to try a portal before giving up
    PARTY_KEY = 'p'
    WINDOW_TIMEOUT = 2.5    # How long the party window may take to open
    LEAVE_TIMEOUT = 10      # How long the game may take to send the character out of the map
    LEAVE_TRIES = 3         # How often to try that before giving up
    REST_MAP = 693100006    # Where to rest: 'Quanah: Proving Fields: Entrance'

    def __init__(self):
        self.maps = maps.load()
        self.extractor = Extractor()
        self.routine_layout = None  # The routine's Layout, while another one is in use
        self.reset()

    def reset(self):
        """Forgets everything about the last run. Should be called when the bot is started."""

        self.map = None             # Where the character is, if that is a known map
        self.checked = False        # Whether that was looked for in this run
        self.last_match = 0         # When the minimap last showed self.map
        self.mismatch = False       # Whether it did not the last time
        self.layout_away = False    # Whether config.layout is empty, as the map was in doubt
        self.fading_since = None    # Since when the screen fades in after a map change
        self.was_elsewhere = False  # Whether the bot ran on a map that is not known
        self.ends_at = None         # When the "Time Left" timer is over, as in time.time()
        self.timer_logged = 0       # When the time left was last logged
        self.entering = False       # Whether the character is on the way back in
        self.tries = 0              # How often the current portal was tried
        self.interrupted = False    # Whether the bot is off for a moment, as the map changes
        self.rest_time = None       # How many seconds to rest, until that is over
        self.rest_ends_at = None    # When the rest is over, once the character is at REST_MAP

    #############################
    #       Changing maps       #
    #############################
    def map_may_change(self):
        """Returns whether the character is about to change maps, so that a black screen is fine."""

        return self.entering or (self.ends_at is not None
                                 and time.time() > self.ends_at - self.TIMER_MARGIN)

    def no_monsters_here(self):
        """
        Returns whether there is nothing to attack where the character is: they are extracting, or on
        a known map without monsters, such as the entrance of the Proving Fields.
        """

        place = self.map
        return config.extracting or (config.quanah_world and place is not None and not place.spawns)

    def leaving_map(self):
        """
        Interrupts the current command, which would otherwise go on in the next map. The notifier
        calls this when the screen turns black at the end of the timer.
        """

        if self.entering or self.interrupted:
            return
        log.timer('MAP', 'the time is over')
        self.entering = True
        config.listener.enabled = False     # Or 'Start/stop' would enable the bot
        config.enabled = False
        vkeys.release_all()
        self.interrupted = True

    def resume(self):
        """Lets the bot go on once the interrupted command has ended."""

        self.interrupted = False
        config.enabled = True
        config.listener.enabled = True
        print('[~] The time on this map is over')

    def ready(self):
        """
        Returns whether the routine can go on. Otherwise does what is needed for that, such as
        entering the map, or waits for a moment.
        """

        if not self._find_map():
            return False
        if self._should_extract():
            self._extract()
            return False
        if self.rest_time is not None:
            self._rest()
            return False
        if self.map is None:
            self.was_elsewhere = True
            self._read_timer()
            return True
        if self.map.spawns and not self._is_on_the_way(self.map):
            if self.entering:
                self.entering, self.ends_at = False, None
                print(f"[~] Entered '{self.map.name}'")
                config.routine.restart()    # The summons are gone, so cast them first
            self._read_timer()
            return True

        # The character is outside, or in a map that the way leads through
        portal = None if self.was_elsewhere else self._way_in()
        if portal is None:
            self._stop('The way back to the monsters is not known')
        elif self.tries >= self.ENTER_TRIES:
            self._stop(f"Could not get through the portal in '{self.map.name}'")
        else:
            self._use_layout_of_map()
            self.entering = True
            self.tries += 1
            self._enter(portal)
        return False

    def _should_extract(self):
        """
        Returns whether the character is outside because the time on the map ran out, and equipment
        is to be extracted before it goes back in.
        """

        return config.quanah_world and config.extract and self.map is not None \
            and not self.map.spawns and self.ends_at is not None \
            and time.time() > self.ends_at - self.TIMER_MARGIN

    def _extract(self):
        """Extracts equipment in the laboratory, once each time the character was sent out."""

        self.entering, self.ends_at = True, None
        went_back = self.extractor.run()
        self.last_match, self.tries = time.time(), 0    # The map may still be loading
        if not went_back and config.enabled:
            self._stop('The character did not get back from the laboratory')

    def extract_once(self):
        """
        Extracts equipment right now, from any map, and leaves the bot stopped afterwards. The
        'Extract now' button calls this in its own thread. 'Start/stop' ends it early.
        """

        if config.enabled or config.routine_paused:
            return
        if not config.capture.calibrated and not config.capture.no_minimap:
            print('[!] Not extracting: neither a minimap nor the bar of a map without one was found yet')
            return
        if not config.listener.focus_game():
            return
        layout = config.layout
        config.routine_paused = True    # Keeps the bot's thread from doing anything meanwhile
        self.entering = True            # Black screens are fine
        config.layout = Layout('')      # The routine's Layout must not get to see another map
        config.enabled = True
        utils.print_state()
        try:
            self.extractor.run()
        finally:
            if config.enabled:
                config.enabled = False
                utils.print_state()
            vkeys.release_all()
            config.layout = layout
            self.entering = config.routine_paused = False

    def rest(self, seconds):
        """
        Makes ready() take the character to REST_MAP and rest there for SECONDS seconds. After that
        it goes back in as usual, which restarts the routine. The Rest command calls this.
        """

        if not config.quanah_world:
            print("[!] Not resting: 'Quanah world' is off in the Quanah tab")
            return
        if self.map is None or self._way(lambda place: place.id == self.REST_MAP) is None:
            print('[!] Not resting: the way from here to the entrance is not known')
            return
        self.rest_time, self.rest_ends_at = seconds, None
        print(f'[~] Going to the entrance to rest for {seconds:g} seconds')

    def _rest(self):
        """
        Takes one step of the rest: leaves the map with the monsters, goes through the next portal to
        REST_MAP, or waits there.
        """

        if self.map is not None and self.map.id == self.REST_MAP:
            if self.rest_ends_at is None:
                self.entering, self.ends_at = False, None
                self.rest_ends_at = time.time() + self.rest_time
                log.timer('REST', 'starts, for {:g} s', self.rest_time)
                print('[~] Resting')
            left = self.rest_ends_at - time.time()
            if left > 0:
                time.sleep(min(left, 0.1))
                return
            log.timer('REST', 'ends after {:.1f} of {:g} s', self.rest_time - left, self.rest_time)
            self.rest_time = self.rest_ends_at = None
            print('[~] The rest is over')
            return

        if self.map is not None and self.map.spawns:
            if self.tries >= self.LEAVE_TRIES:
                self._stop(f"Could not get out of '{self.map.name}' by leaving the party")
                return
            self.entering = True
            self.tries += 1
            self._leave_party()
            return

        portal = self._way(lambda place: place.id == self.REST_MAP) if self.map else None
        if portal is None:
            self._stop('The way to the entrance is not known')
        elif self.tries >= self.ENTER_TRIES:
            self._stop(f"Could not get through the portal in '{self.map.name}'")
        else:
            self._use_layout_of_map()
            self.entering = True
            self.tries += 1
            self._enter(portal)

    def _leave_party(self):
        """
        Leaves the party in the party window, after which the game sends the character out of the map.
        Returns once the map has changed or that did not work.
        """

        stand()
        button = self._find_button(LEAVE_PARTY)
        if button is None:
            vkeys.press(self.PARTY_KEY, 1)
            end = time.time() + self.WINDOW_TIMEOUT
            while config.enabled and button is None and time.time() < end:
                time.sleep(0.05)
                button = self._find_button(LEAVE_PARTY)
        if button is None:
            print(f"[!] Pressed '{self.PARTY_KEY}', but there is no 'Leave Party' button")
            return

        print('[~] Leaving the party')
        end = time.time() + self.LEAVE_TIMEOUT
        while config.enabled and time.time() < end:
            # The game does not react to every click, so click until the button is gone
            button = self._find_button(CONFIRM_BUTTON) or self._find_button(LEAVE_PARTY)
            if button:
                self._click(button)
                time.sleep(0.5)
            elif self._find_button(PARTY_TITLE):
                vkeys.press(self.PARTY_KEY, 1)      # Close it, as it may cover the minimap
                time.sleep(0.5)
            elif not self.map.matches(vision.crop(config.capture.frame, config.capture.minimap_rect)):
                break
            else:
                time.sleep(0.05)

        # The window can still be open in the next map
        while config.enabled and time.time() < end and config.capture.frame[:, :, :3].mean() < 15:
            time.sleep(0.05)
        time.sleep(0.5)
        if config.enabled and self._find_button(PARTY_TITLE):
            vkeys.press(self.PARTY_KEY, 1)

    @staticmethod
    def _find_button(template):
        """Returns where TEMPLATE is in the game window, or None."""

        found = utils.multi_match(config.capture.frame[:, :, :3], template, BUTTON_THRESHOLD)
        return found[0] if found else None

    @staticmethod
    def _click(point):
        """Clicks POINT of the game window, and moves the mouse off it, as buttons change under it."""

        window = config.capture.window
        x, y = int(window['left'] + point[0]), int(window['top'] + point[1])
        vkeys.click((x, y))
        time.sleep(Extractor.CLICK_REST)
        vkeys.move_mouse((x, y + 60))

    def _read_timer(self):
        """Reads the timer of Quanah world, if the character is there."""

        left = vision.read_timer(config.capture.frame) if config.quanah_world else None
        if left is not None:
            now = time.time()
            if self.ends_at is None or now - self.timer_logged >= self.TIMER_LOG_INTERVAL:
                log.timer('MAP', '{} min {} s left', left // 60, left % 60)
                self.timer_logged = now
            if self.ends_at is None:
                print(f"[~] {left // 60} min {left % 60} sec left on this map")
            self.ends_at = now + left

    @staticmethod
    def _stop(reason):
        print(f'[!] {reason}')
        if config.enabled:
            config.listener.toggle_enabled(reason)

    def _way_in(self):
        """
        Returns the first portal on the shortest way from here to the map that the user chose, or None
        if no way is known.
        """

        return self._way(lambda place: place.id == config.quanah_map)

    def _is_on_the_way(self, place):
        """Returns whether PLACE has monsters, but is not the map that the user chose."""

        return len(place.spawns) > 0 and place.id != config.quanah_map

    def _way(self, is_goal):
        """
        Returns the first portal on the shortest way from here to a map for which IS_GOAL returns
        True, or None if no way is known.
        """

        ways, seen = [(self.map, None)], {self.map}
        for place, first in ways:           # Grows meanwhile
            if is_goal(place):
                return first
            for portal, behind in self._doors(place):
                if behind not in seen:
                    seen.add(behind)
                    ways.append((behind, first or portal))
        return None

    def _doors(self, place):
        """
        Returns the portals of PLACE that lead to known maps, as (portal, map). The data does not
        say where some portals lead, but the exit of the map behind them says where it comes out.
        """

        doors = [(p, m) for p in place.portals for m in self.maps if m.id == p.to]
        return doors + [(place.portal(p.to_portal), m) for m in self.maps for p in m.portals
                        if p.to == place.id]

    def _find_map(self):
        """
        Keeps self.map up to date. Returns False while that is not possible, which is until the
        screen is no longer dark after a map change, or while something covers the minimap.
        """

        now = time.time()
        if self.checked:
            # While the screen fades to black, the minimap still matches the map that is over
            if vision.is_black(config.capture.frame):
                self.fading_since = None
                time.sleep(0.05)
                return False
            if self.map is None:
                # Whether an unknown map changed can only be told from the timer
                if self.ends_at is None or now < self.ends_at:
                    return True
            elif self._still_on_map():
                self.last_match, self.fading_since = now, None
                if self.layout_away:        # Something only hid the map for a moment
                    self._use_layout_for(self.map)
                return True
            elif now - self.last_match < self.MAP_LOST:
                time.sleep(0.05)
                return False

        vkeys.release_all()
        # The routine's Layout must not get to see another map
        if config.layout is not None and config.layout.name:
            self.routine_layout = config.layout
            log.decision('HUNTER', "the routine's platforms are put away")
        config.layout, self.layout_away = Layout(''), True
        if self.checked and not vision.shows_minimap_frame(config.capture.frame):
            # In a dark picture the minimap is easily found in the wrong place, and then the
            # character's position is wrong for as long as they are on this map
            if self.fading_since is None:
                self.fading_since = now
            if now - self.fading_since < self.FADE_TIMEOUT:
                time.sleep(0.05)
                return False
        self.fading_since = None
        config.listener.recalibrate_minimap()
        minimap = vision.crop(config.capture.frame, config.capture.minimap_rect)
        found = next((m for m in self.maps if m.matches(minimap)), None)
        if found is None and self.checked and now - self.last_match < self.MAP_UNKNOWN:
            time.sleep(0.2)
            return False            # Probably still loading

        self._use_layout_for(found)
        if found is not self.map:
            self.tries = 0
            if found:
                print(f"[~] The character is in '{found.name}'")
        self.map, self.checked, self.last_match = found, True, time.time()
        self.mismatch = False
        return True

    def _use_layout_for(self, place):
        """
        Puts back the routine's Layout, or that of PLACE if the routine does not run there. PLACE is
        None on an unknown map.
        """

        self.layout_away = False
        if self.routine_layout is not None and (
                place is None or (place.spawns and not self._is_on_the_way(place))):
            config.layout = self.routine_layout
            log.decision('HUNTER', "the routine's platforms are back")
        elif place:
            config.layout = self._fitted_layout(place)
            log.decision('HUNTER', "using the platforms of '{}'", place.name)

    def _still_on_map(self):
        """
        Returns whether the minimap shows self.map. When it stops doing so, logs how well it matches
        and saves a picture of it.
        """

        minimap = vision.crop(config.capture.frame, config.capture.minimap_rect)
        score = self.map.score(minimap)
        matches = score >= maps.MIN_SCORE
        if log.on and not matches and not self.mismatch:
            log.decision('HUNTER', "the minimap does not match '{}': {:.2f} instead of {:g}",
                         self.map.name, score, maps.MIN_SCORE)
            os.makedirs(self.MINIMAP_DEBUG_DIR, exist_ok=True)
            name = f"{time.strftime('%Y-%m-%d_%H-%M-%S')}_{score:.2f}.png"
            cv2.imwrite(os.path.join(self.MINIMAP_DEBUG_DIR, name), minimap[:, :, :3])
        self.mismatch = not matches
        return matches

    def _use_layout_of_map(self):
        """Puts the routine's Layout aside, as it may not know the way to the portal."""

        if config.layout.name:
            self.routine_layout = config.layout
            config.layout = self._fitted_layout(self.map)
            log.decision('HUNTER', "the routine's platforms are put away for those of '{}'",
                         self.map.name)

    @staticmethod
    def _fitted_layout(place):
        """Returns the Layout of PLACE, for the minimap as wide as the game shows it now."""

        layout = place.layout()
        layout.fit(config.capture.minimap_sample.shape[1])
        return layout

    def _enter(self, portal):
        """Goes to PORTAL and presses up. Returns once the map has changed or that did not work."""

        if not config.capture.minimap.get('player_found', True):
            # The marker of another player covers it, so step out from under that
            Walk('right', 0.3).execute()
            return

        x, y = portal.x + self._offset(), portal.y
        target = self._relative(x, y)
        book = config.bot.command_book
        log.decision('HUNTER', 'go to portal {}', target)
        for command in ('move', 'adjust'):
            if config.enabled and not self._near(x, y):
                book[command](*target).execute()
        # If the middle of the portal did not work, try right next to it
        column = int(x // PIXEL) + (0, -1, 1)[(self.tries - 1) % 3]
        if not self._near(x, y) or not self._line_up(column):
            return
        stand()
        vkeys.press('up', 1, down_time=0.15)
        end = time.time() + self.ENTER_TIMEOUT
        while config.enabled and time.time() < end:
            if not self.map.matches(vision.crop(config.capture.frame, config.capture.minimap_rect)):
                return
            time.sleep(0.05)

    def _near(self, x, y):
        player_x, player_y = self._player()
        return abs(player_x - x) <= self.PORTAL_X and abs(player_y - y) <= self.PORTAL_Y

    def _line_up(self, column):
        """
        Walks in short steps until the player's marker is in COLUMN of the minimap, as a portal is
        only a few minimap pixels wide. Returns whether that worked.
        """

        for _ in range(self.LINE_UP_STEPS):
            stand()
            distance = column - round(self._player()[0] / PIXEL)
            if distance == 0 or not config.enabled:
                break
            vkeys.press('left' if distance < 0 else 'right', 1,
                        down_time=min(self.LINE_UP_TIME * abs(distance) ** 0.5, 0.3), up_time=0.05)
            time.sleep(0.25)        # The player slides on, and the minimap is a little late
        return config.enabled and round(self._player()[0] / PIXEL) == column

    #############################
    #         Positions         #
    #############################
    def _offset(self):
        """Returns how far the game moved the map's picture to the right in a widened minimap."""

        return int((config.capture.minimap_sample.shape[1] - self.map.width) / 2) * PIXEL

    @staticmethod
    def _player():
        unit = PIXEL * config.capture.minimap_sample.shape[1]
        return config.player_pos[0] * unit, config.player_pos[1] * unit

    @staticmethod
    def _relative(x, y):
        unit = PIXEL * config.capture.minimap_sample.shape[1]
        return x / unit, y / unit
