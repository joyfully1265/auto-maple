"""An interpreter that reads and executes user-created routines."""

import csv
import os
import threading
import time
import cv2
import inspect
import importlib
import traceback
import numpy as np
import keyboard as kb
from os.path import splitext, basename
from src.common import config, log, utils, vision, vkeys
from src.modules.attacker import Attacker
from src.modules.hunter import Hunter
from src.routine import components
from src.routine.routine import MainRoutine
from src.command_book.command_book import CommandBook
from src.routine.components import Command, Point, Wait
from src.common.vkeys import press, click, dump_command, dump_note
from src.common.interfaces import Configurable


# The rune's buff icon
RUNE_BUFF_TEMPLATE = cv2.imread('assets/rune_buff_template.jpg', 0)

RUNE_MODEL_DIR = 'assets/models/rune_model_rnn_filtered_cannied/saved_model'


def _load_rune_model():
    """
    Loads the TensorFlow rune model if TensorFlow and the model files are available.
    Rune solving is optional: without the model the bot still runs, it just skips runes.
    :return:    The model, or None if it could not be loaded.
    """

    if not os.path.isdir(RUNE_MODEL_DIR):
        print(f"[!] Rune model not found at '{RUNE_MODEL_DIR}', rune solving disabled")
        return None
    try:
        from src.detection import detection
        print('[~] Initializing detection algorithm:')
        model = detection.load_model()
        print('[~] Initialized detection algorithm')
        return model
    except Exception as e:
        print(f'[!] Could not load rune model ({e}), rune solving disabled')
        return None


def _load_rune_solver():
    """
    Imports the rune_solver package, which reads the arrows with OpenCV.
    :return:    The RuneSolver class, or None if the package is not installed.
    """

    try:
        from rune_solver import RuneSolver
        return RuneSolver
    except ImportError as e:
        print(f'[!] Could not load rune_solver ({e}), rune solving disabled')
        return None


class FollowFigureReader:
    """
    Finds the follow figure mini-game in frames of the game window and holds the shape detector
    of the follow_figure package. The thresholds are the ones follow_figure cuts its recordings with.
    """

    # The background's share of the play area while the mini-game is open
    MIN_TAN = 0.40
    MIN_TITLE_SCORE = 0.85

    def __init__(self, cpu=False):
        """
        :param cpu:     Detect on the CPU, with one view per frame instead of six.
        """

        from follow_figure.tracker import extract_follow_figure_frames as frames
        from follow_figure.tracker import shape_segment, tracking

        self.frames = frames
        self.tracking = tracking
        self.find_shape = shape_segment.white_shape_bbox
        self.options = (tracking.FieldSolverOptions(views=('orig',)) if cpu
                        else tracking.FieldSolverOptions())

        path = str(frames.ROOT / 'res' / 'follow_figure_template.png')
        title = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
        if title is None:
            raise FileNotFoundError(path)
        self.titles = [cv2.resize(title, None, fx=scale, fy=scale)
                       for scale, _, _ in frames.LAYOUTS]

        self.detector = tracking.Detector(str(frames.ROOT / 'models' / 'follow_figure.onnx'))
        if cpu:
            self.detector.session.set_providers(['CPUExecutionProvider'])
        # The first detection is slow, so do it now instead of during the mini-game
        width, height = frames.LAYOUTS[0][2]
        self.detect(np.zeros((height, width, 3), np.uint8))

    def detect(self, area):
        """Returns the shapes detected in AREA, an image of the play area."""

        return self.detector.detect_views(area, self.options.views, conf=self.options.conf,
                                          merge=False)

    def is_open(self, area):
        """Returns whether AREA shows the mini-game, not a pop-up or a black screen."""

        return self.frames.tan_mask(area).mean() >= self.MIN_TAN

    def find_area(self, frame):
        """Returns the play area in FRAME as (x, y, width, height), or None if it is not open."""

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        best_score, best = self.MIN_TITLE_SCORE, None
        for title, (_, offset, (w, h)) in zip(self.titles, self.frames.LAYOUTS):
            result = cv2.matchTemplate(gray, title, cv2.TM_CCOEFF_NORMED)
            _, score, _, loc = cv2.minMaxLoc(np.nan_to_num(result, nan=-1.0))
            x, y = loc[0] + offset[0], loc[1] + offset[1]
            # The countdown pop-up has the same title, but no play area under it
            if score >= best_score and x + w <= frame.shape[1] and y + h <= frame.shape[0] \
                    and self.is_open(frame[y:y + h, x:x + w]):
                best_score, best = score, (x, y, w, h)
        return best

    @staticmethod
    def _channels(area, top, bottom, left, right):
        """Returns the b, g, r channels of a part of AREA, and AREA's size relative to 698x460."""

        h, w = area.shape[:2]
        part = area[int(top * h):int(bottom * h), int(left * w):int(right * w)].astype(np.int16)
        return part[..., 0], part[..., 1], part[..., 2], w * h / (698 * 460)

    def countdown_pixels(self, area):
        """Returns how many pixels of AREA are the countdown's cyan text, for a 698x460 area."""

        b, g, r, scale = self._channels(area, 0, 0.35, 0.25, 0.75)
        return np.count_nonzero((b > 140) & (b - r > 40) & (g - r > 30)) / scale

    def result_shown(self, area):
        """Returns whether the yellow banner that ends the mini-game is in AREA."""

        b, g, r, scale = self._channels(area, 0.30, 0.70, 0.20, 0.80)
        yellow = (r > 200) & (g > 170) & (b < 160) & (r - b > 80)
        return np.count_nonzero(yellow) / scale > 5000


def _load_follow_figure_reader():
    """
    Loads the follow_figure package and its detector.
    :return:    The FollowFigureReader, or None if it could not be loaded.
    """

    try:
        print('[~] Loading the follow figure solver')
        return FollowFigureReader(cpu=config.follow_figure == 'cpu')
    except Exception as e:
        print(f'[!] Could not load follow_figure ({e}), follow figures will only play an alert')
        return None


class Bot(Configurable):
    """A class that interprets and executes user-defined routines."""

    DEFAULT_CONFIG = {
        'Interact': 'y',
        'Jump': 'space',
        'Potion': ''
    }

    # Seconds until a potion can be used again
    POTION_COOLDOWN = 10

    # A potion worked if HP rose by this many percent, or was not seen low for this many seconds
    POTION_RISE = 5
    POTION_UNSEEN = 0.5

    # How long the player's marker may be missing before the routine waits for it
    PLAYER_GRACE = 1.0

    # The game closes a rune puzzle after about 10 seconds
    RUNE_TIMEOUT = 10

    # Where the frames given to rune_solver are saved, in "success" or
    # "fail". A solved rune's buff icon shows within about a second of the last arrow.
    RUNE_DEBUG_DIR = os.path.join(config.DEBUG_DIR, 'rune')
    RUNE_BUFF_TIMEOUT = 3
    # Where the puzzle's sentence and arrows can be: rows, and pixels to each side of the middle
    RUNE_AREA_ROWS = slice(90, 413)
    RUNE_AREA_HALF_WIDTH = 372

    # Where the play areas given to the follow figure solver are saved, like RUNE_DEBUG_DIR
    FOLLOW_FIGURE_DEBUG_DIR = os.path.join(config.DEBUG_DIR, 'follow_figure')

    # How long to follow the shape before giving up, from when it starts to move
    FOLLOW_FIGURE_TIMEOUT = 20
    # How long to wait for the mini-game to start
    FOLLOW_FIGURE_START_TIMEOUT = 60
    # Follow the shape anyway if the open window shows no countdown text for this long
    FOLLOW_FIGURE_NO_TEXT = 3
    FOLLOW_FIGURE_BOUNDED_FPS = 50

    def __init__(self):
        """Loads a user-defined routine on start up and initializes this Bot's main thread."""

        super().__init__('keybindings')
        config.bot = self

        self.rune_active = False
        self.player_lost = None         # time.time() when the player's marker went missing
        self.holding = False            # Whether the routine waits for the player to be found
        self.rune_pos = (0, 0)
        self.rune_closest_pos = (0, 0)      # Location of the Point closest to rune
        self.follow_figure_active = False   # From when it is found until the bot is done with it
        self.follow_figure_failed = False   # Whether the notifier has to alert the user
        self.follow_figure_resume = False   # Whether the routine was running when it was found
        self.follow_figure_reader = None    # FollowFigureReader, with --follow-figure
        self.follow_figure_stopped = False  # Whether 'Start/stop' cancelled the solving
        self.command_book = None            # CommandBook instance
        # self.module_name = None
        # self.buff = components.Buff()

        # self.command_book = {}
        # for c in (components.Wait, components.Walk, components.Fall,
        #           components.Move, components.Adjust, components.Buff):
        #     self.command_book[c.__name__.lower()] = c

        config.routine = MainRoutine()
        self.hunter = Hunter()
        self.attacker = Attacker()

        self.ready = False
        self.thread = threading.Thread(target=self._main)
        self.thread.daemon = True

    def start(self):
        """
        Starts this Bot object's thread.
        :return:    None
        """

        print('[~] Started main bot loop')
        self.thread.start()
        threading.Thread(target=self._use_potions, daemon=True).start()
        self.attacker.start()

    def _use_potions(self):
        """
        Presses the potion key while HP is at or below the threshold of the Settings tab, about
        every 100 ms until HP rises, and then not again before the cooldown is over. The cooldown
        counts from the first press. Has its own thread, as commands can take seconds.
        """

        ready_at = 0
        first_press = lowest = last_low = None      # Set while a potion has not worked yet
        while True:
            time.sleep(0.05)
            key, threshold = self.config['Potion'], config.potion_threshold
            if not config.enabled or not key or threshold is None:
                first_press = None
                continue
            if time.time() < ready_at:
                continue
            frame = config.capture.frame
            hp = vision.read_hp(frame) if frame is not None else None
            now = time.time()

            if first_press is not None:
                # HP cannot be read when it is nearly full, but also when something covers it
                if hp is None:
                    worked = now - last_low >= self.POTION_UNSEEN
                else:
                    worked = hp >= lowest + self.POTION_RISE
                    lowest, last_low = min(lowest, hp), now
                if worked:
                    ready_at = first_press + self.POTION_COOLDOWN
                    first_press = None
                    continue

            if hp is not None and hp <= threshold:
                if first_press is None:
                    print(f'[~] HP is at {hp:.0f}%, using a potion')
                    first_press, lowest, last_low = now, hp, now
                vkeys.press(key, 1, up_time=0)      # The sleep above is the rest of the 100 ms

    def _main(self):
        """
        The main body of Bot that executes the user's routine.
        :return:    None
        """

        model = solver = None
        if config.rune == 2:
            solver = _load_rune_solver()
        elif config.rune == 1:
            model = _load_rune_model()
        else:
            print('[~] Rune solving skipped (--rune 0)')
        if config.follow_figure:
            self.follow_figure_reader = _load_follow_figure_reader()

        self.ready = True
        config.listener.enabled = True
        while True:
            if self.follow_figure_active:
                self._solve_follow_figure()
            elif self.hunter.interrupted:
                self.hunter.resume()
            elif config.enabled and len(config.routine) > 0 and not config.routine_paused:
                if config.quanah_world and not self.hunter.ready():
                    continue
                if not self._player_visible():
                    time.sleep(0.05)
                    continue

                # Buff
                dump_command('Buff')
                self.command_book.buff.main()

                # A Routine or a Point whose interval is over goes first
                due = config.routine.hop_in()
                if due is not None:
                    dump_note(f'interval over: {str(due).strip()}')
                    log.decision('BOT', 'interval over: {}', str(due).strip())

                # Highlight the current step
                config.gui.view.progress = config.routine.progress() or config.gui.view.progress

                # Execute next Point in the routine
                element = config.routine.current
                if self.rune_active and isinstance(element, Point) \
                        and element.location == self.rune_closest_pos:
                    if solver is not None:
                        self._solve_rune_opencv(solver)
                    elif model is not None:
                        self._solve_rune(model)
                if isinstance(element, Command):
                    config.recent_commands.append(element)
                    time.sleep(0.01)    # Or a routine with only such steps might never rest
                element.execute()
                config.routine.step()
            else:
                log.save_when_idle()
                time.sleep(0.01)

    def _player_visible(self):
        """
        Returns False while the player's marker has been missing from the minimap for longer
        than PLAYER_GRACE seconds, so the routine waits instead of acting on a stale
        position. Releases all keys when it starts waiting, and says when it waits and
        when it continues.
        """

        minimap = config.capture.minimap if config.capture else None
        if minimap and minimap.get('player_found', True):
            self.player_lost = None
            if self.holding:
                self.holding = False
                print('[~] Player found on the minimap, continuing the routine')
            return True
        now = time.time()
        if self.player_lost is None:
            self.player_lost = now
        if now - self.player_lost < Bot.PLAYER_GRACE:
            return True
        if not self.holding:
            self.holding = True
            vkeys.release_all()
            print('[!] Player not found on the minimap, holding the routine')
        return False

    def _go_to_rune(self):
        """Moves to the position of the rune."""

        print('[~] Moving to rune')
        log.decision('BOT', 'go to rune {}', tuple(self.rune_pos))
        move = self.command_book['move']
        move(*self.rune_pos).execute()
        adjust = self.command_book['adjust']
        adjust(*self.rune_pos).execute()
        dump_command('Solve rune')
        log.decision('BOT', 'solve rune')
        time.sleep(0.2)

    @utils.run_if_enabled
    def _solve_rune_opencv(self, solver_class):
        """
        Moves to the position of the rune and solves the arrow-key puzzle with rune_solver.
        If the rune is still there afterwards, the notifier finds it again.
        :param solver_class:    The RuneSolver class.
        :return:                None
        """

        self._go_to_rune()
        config.capture.rune_capture(True)
        try:
            press(self.config['Interact'], 1, down_time=0.2)
            print('[~] Solving rune')
            frames = []
            solution = self._read_arrows(solver_class(), frames)
        finally:
            config.capture.rune_capture(False)
        answer = 'No solution found' if solution is None else ', '.join(solution.directions)
        print(answer)
        if solution is not None:
            for arrow in solution.directions:
                press(arrow, 1, down_time=0.1)
        threading.Thread(target=self._save_frames, args=(frames, answer, solution is not None),
                         daemon=True).start()
        if solution is not None:
            time.sleep(1)
            self.rune_active = False

    def _save_frames(self, frames, answer, pressed):
        """
        Saves ANSWER as solution.txt and the rune area of FRAMES as lossless images
        in a new folder, freeing each frame once written. If PRESSED, the arrows were just
        entered, and the folder goes under "success" once the rune's buff shows up.
        """

        name = time.strftime('%Y-%m-%d_%H-%M-%S')
        result = 'success' if pressed and self._rune_buff_appears() else 'fail'
        folder = os.path.join(self.RUNE_DEBUG_DIR, result, name)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, 'solution.txt'), 'w') as file:
            file.write(answer + '\n')
        for i in range(len(frames)):
            path = os.path.join(folder, f'{i:04d}.png')
            middle = frames[i].shape[1] // 2
            columns = slice(max(0, middle - self.RUNE_AREA_HALF_WIDTH),
                            middle + self.RUNE_AREA_HALF_WIDTH)
            area = frames[i][self.RUNE_AREA_ROWS, columns]
            cv2.imwrite(path, area, [cv2.IMWRITE_PNG_COMPRESSION, 1])
            frames[i] = None        # Free the memory as soon as it is written

    def _rune_buff_appears(self):
        """Returns whether the buff of a solved rune shows up within RUNE_BUFF_TIMEOUT."""

        end = time.time() + self.RUNE_BUFF_TIMEOUT
        while time.time() < end:
            frame = config.capture.frame
            if utils.multi_match(frame[:frame.shape[0] // 8, :], RUNE_BUFF_TEMPLATE, threshold=0.9):
                return True
            time.sleep(0.05)
        return False

    def _read_arrows(self, solver, frames):
        """
        Passes each new frame to SOLVER once and adds it to FRAMES. Returns the Solution,
        or None if time runs out.
        """

        last = None
        end = time.time() + self.RUNE_TIMEOUT
        while config.enabled and time.time() < end:
            frame = config.capture.frame
            if frame is last:
                time.sleep(0.001)
                continue
            last = frame
            frames.append(frame)
            solution = solver.add(frame)
            if solution is not None:
                return solution
        return None

    def follow_figure_found(self):
        """
        Interrupts the routine, so that the main loop gets to _solve_follow_figure as soon as
        the current command has ended. The notifier calls this.
        """

        config.listener.enabled = False     # Or 'Start/stop' would enable the bot
        self.follow_figure_resume = not config.routine_paused
        config.enabled = False
        vkeys.release_all()
        self.follow_figure_active = True

    def _solve_follow_figure(self):
        """
        Solves the follow figure, while another thread repeats the last commands so that the
        character does not die to mobs. The routine continues afterwards. If it could not be
        solved, the commands go on until the user stops the notifier's alert, and the bot stops.
        """

        # Only now, as the interrupted command would have continued if the bot was enabled earlier
        config.enabled = self.follow_figure_resume
        done = threading.Event()
        keys = threading.Thread(target=self._repeat_commands, args=(done,), daemon=True)
        keys.start()
        config.capture.follow_figure_capture(True)
        try:
            solved = self._run_follow_figure_solver()
        finally:
            config.capture.follow_figure_capture(False)

        if not solved and not self.follow_figure_stopped:
            self.follow_figure_failed = True
            while self.follow_figure_failed:
                time.sleep(0.01)
        done.set()
        keys.join()
        if not config.enabled:
            vkeys.release_all()
        self.follow_figure_active = False
        print('[~] ' + ('Continuing the routine' if config.enabled else 'The bot is stopped'))

    @staticmethod
    def _repeat_commands(done):
        """
        Repeats the last commands of the routine until DONE is set or the bot is stopped. Leaves
        out the ones that go to a position, as the mini-game's window can cover the minimap, Rest,
        which leaves the map, and the summons, which last longer than the mini-game and would only
        take time from the attacks. Then attacks the monsters in range, or blindly if none are
        seen there, as the mini-game's window can cover them.
        """

        commands = [command for command in config.recent_commands
                    if command.id.lower() not in ('move', 'adjust', 'rest', 'spearoflight',
                                                  'erdafountain', 'janusdawn')]
        attacker = config.bot.attacker
        while config.enabled and not done.is_set():
            for command in commands:
                if done.is_set():
                    break
                try:
                    command.execute()
                except Exception:
                    traceback.print_exc()
            attacker.wait()
            if not attacker.is_busy():
                attacker.attack_blindly()
            time.sleep(0.01)

    def _run_follow_figure_solver(self):
        """
        Waits for the follow figure to start and keeps the mouse on its shape until the result
        shows. The 'Start/stop' key gives up.
        :return:    Whether it was solved.
        """

        self.follow_figure_stopped = False
        reader = self.follow_figure_reader
        if reader is None:
            return False

        finished = False
        frames, points = [], []
        config.listener.enabled = False
        try:
            rect = self._wait_for_follow_figure(reader)
            if rect is not None:
                print('[~] Solving follow figure')
                finished = self._follow_shape(reader, rect, frames, points)
        except Exception:
            finished = False
            traceback.print_exc()
        finally:
            while kb.is_pressed(config.listener.config['Start/stop']):
                time.sleep(0.01)
            config.listener.enabled = True

        if self.follow_figure_stopped:
            print('[~] Follow figure cancelled')
        elif finished:
            # The yellow banner said "SUCCESS!" in all 18 recordings that show one. What a fail
            # looks like is not known.
            print('[~] Follow figure solved')
        else:
            print('[!] Follow figure not solved')
        if frames:
            threading.Thread(target=self._save_follow_figure, args=(frames, points, finished),
                             daemon=True).start()
        return finished

    def _save_follow_figure(self, frames, points, finished):
        """
        Saves FRAMES as lossless images in a new folder under "success" or "fail", freeing each
        one once written, and POINTS, where the mouse went, as points.csv. follow_figure can
        track the folder again, and its own points.csv has the same columns.
        """

        folder = os.path.join(self.FOLLOW_FIGURE_DEBUG_DIR, 'success' if finished else 'fail',
                              time.strftime('%Y-%m-%d_%H-%M-%S'))
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, 'points.csv'), 'w', newline='') as file:
            rows = csv.writer(file)
            rows.writerow(('frame', 'x', 'y'))
            rows.writerows((f'{i:04d}.png', x, y) for i, x, y in points)
        for i in range(len(frames)):
            cv2.imwrite(os.path.join(folder, f'{i:04d}.png'), frames[i],
                        [cv2.IMWRITE_PNG_COMPRESSION, 1])
            frames[i] = None

    def _follow_figure_frames(self, seconds, interval):
        """
        Yields a new BGR frame of the game window every INTERVAL seconds, for SECONDS seconds
        or until the 'Start/stop' key is pressed.
        """

        last = None
        next_time = 0
        end = time.time() + seconds
        while time.time() < end:
            if kb.is_pressed(config.listener.config['Start/stop']):
                self.follow_figure_stopped = True
                config.enabled = False
                log.stopped('Start/stop was pressed')
                return
            frame = config.capture.frame
            if frame is last or time.time() < next_time:
                time.sleep(0.001)
                continue
            last = frame
            next_time = time.time() + interval
            yield np.ascontiguousarray(frame[:, :, :3])     # mss frames have a 4th channel

    def _wait_for_follow_figure(self, reader):
        """
        Waits until the mini-game's window is open and the countdown text in it is gone.
        Returns the play area as (x, y, width, height), or None if it never started.
        """

        opened = last_text = None
        text_frames = 0
        for frame in self._follow_figure_frames(self.FOLLOW_FIGURE_START_TIMEOUT, 0.1):
            rect = reader.find_area(frame)
            if rect is None:
                continue
            now = time.time()
            opened = opened or now
            x, y, w, h = rect
            text = reader.countdown_pixels(frame[y:y + h, x:x + w])
            if text > 3500:         # Large text: follow_figure's recordings start here
                return rect
            if text > 150:
                last_text = now
                text_frames += 1
            elif text_frames >= 5 and now - last_text >= 0.2:
                return rect
            elif text_frames < 5 and now - (last_text or opened) >= self.FOLLOW_FIGURE_NO_TEXT:
                return rect
        return None

    def _follow_shape(self, reader, rect, frames, points):
        """
        Keeps the mouse on the shape in the play area RECT. The shape is white at first, which
        tells it from the decoys. As it fades, the solver tells it by its motion.
        Adds each image of the play area to FRAMES, as the solver gets it, without the cursor,
        and each point on the shape to POINTS, as (index in FRAMES, x, y).
        Returns whether the result showed up before FOLLOW_FIGURE_TIMEOUT, once the window has
        closed, since it can cover the minimap.
        """

        x, y, w, h = rect
        solver = None
        finished = False
        fill = reader.frames.TemporalFill()
        for frame in self._follow_figure_frames(self.FOLLOW_FIGURE_TIMEOUT,
                                                1 / self.FOLLOW_FIGURE_BOUNDED_FPS):
            area = frame[y:y + h, x:x + w]
            if not reader.is_open(area):
                if finished:
                    return True
                continue
            finished = finished or reader.result_shown(area)
            if finished:
                continue
            # The game's cursor covers part of the shape, so paint the background over it
            area = fill.remove(area)[0]
            frames.append(area.copy())
            if solver is None:
                shape = reader.find_shape(area)
                if shape is None:
                    continue
                solver = reader.tracking.FieldHypothesisSolver(reader.options)
                solver.seed(shape)
            point = solver.solve(reader.detect(area), w, h)
            point = min(max(int(point[0]), 0), w - 1), min(max(int(point[1]), 0), h - 1)
            points.append((len(frames) - 1, *point))
            target = (config.capture.window['left'] + x + point[0],
                      config.capture.window['top'] + y + point[1])
            # The backend directly: vkeys.move_mouse only works while the bot is enabled
            vkeys.get_backend().move_mouse(target)
        return finished

    @utils.run_if_enabled
    def _solve_rune(self, model):
        """
        Moves to the position of the rune and solves the arrow-key puzzle.
        :param model:   The TensorFlow model to classify with.
        :param sct:     The mss instance object with which to take screenshots.
        :return:        None
        """

        self._go_to_rune()
        press(self.config['Interact'], 1, down_time=0.2)        # Inherited from Configurable

        from src.detection import detection

        print('Solving rune:')
        inferences = []
        for _ in range(15):
            frame = config.capture.frame
            solution = detection.merge_detection(model, frame)
            if solution:
                print(', '.join(solution))
                if solution in inferences:
                    print('Solution found, entering result')
                    for arrow in solution:
                        press(arrow, 1, down_time=0.1)
                    time.sleep(1)
                    for _ in range(3):
                        time.sleep(0.3)
                        frame = config.capture.frame
                        rune_buff = utils.multi_match(frame[:frame.shape[0] // 8, :],
                                                      RUNE_BUFF_TEMPLATE,
                                                      threshold=0.9)
                        if rune_buff:
                            rune_buff_pos = min(rune_buff, key=lambda p: p[0])
                            target = (
                                round(rune_buff_pos[0] + config.capture.window['left']),
                                round(rune_buff_pos[1] + config.capture.window['top'])
                            )
                            click(target, button='right')
                    self.rune_active = False
                    break
                elif len(solution) == 4:
                    inferences.append(solution)

    def load_commands(self, file):
        try:
            self.command_book = CommandBook(file)
            config.gui.settings.update_class_bindings()
        except ValueError:
            pass    # TODO: UI warning popup, say check cmd for errors
        #
        # utils.print_separator()
        # print(f"[~] Loading command book '{basename(file)}':")
        #
        # ext = splitext(file)[1]
        # if ext != '.py':
        #     print(f" !  '{ext}' is not a supported file extension.")
        #     return False
        #
        # new_step = components.step
        # new_cb = {}
        # for c in (components.Wait, components.Walk, components.Fall):
        #     new_cb[c.__name__.lower()] = c
        #
        # # Import the desired command book file
        # module_name = splitext(basename(file))[0]
        # target = '.'.join(['resources', 'command_books', module_name])
        # try:
        #     module = importlib.import_module(target)
        #     module = importlib.reload(module)
        # except ImportError:     # Display errors in the target Command Book
        #     print(' !  Errors during compilation:\n')
        #     for line in traceback.format_exc().split('\n'):
        #         line = line.rstrip()
        #         if line:
        #             print(' ' * 4 + line)
        #     print(f"\n !  Command book '{module_name}' was not loaded")
        #     return
        #
        # # Check if the 'step' function has been implemented
        # step_found = False
        # for name, func in inspect.getmembers(module, inspect.isfunction):
        #     if name.lower() == 'step':
        #         step_found = True
        #         new_step = func
        #
        # # Populate the new command book
        # for name, command in inspect.getmembers(module, inspect.isclass):
        #     new_cb[name.lower()] = command
        #
        # # Check if required commands have been implemented and overridden
        # required_found = True
        # for command in [components.Buff]:
        #     name = command.__name__.lower()
        #     if name not in new_cb:
        #         required_found = False
        #         new_cb[name] = command
        #         print(f" !  Error: Must implement required command '{name}'.")
        #
        # # Look for overridden movement commands
        # movement_found = True
        # for command in (components.Move, components.Adjust):
        #     name = command.__name__.lower()
        #     if name not in new_cb:
        #         movement_found = False
        #         new_cb[name] = command
        #
        # if not step_found and not movement_found:
        #     print(f" !  Error: Must either implement both 'Move' and 'Adjust' commands, "
        #           f"or the function 'step'")
        # if required_found and (step_found or movement_found):
        #     self.module_name = module_name
        #     self.command_book = new_cb
        #     self.buff = new_cb['buff']()
        #     components.step = new_step
        #     config.gui.menu.file.enable_routine_state()
        #     config.gui.view.status.set_cb(basename(file))
        #     config.routine.clear()
        #     print(f" ~  Successfully loaded command book '{module_name}'")
        # else:
        #     print(f" !  Command book '{module_name}' was not loaded")
