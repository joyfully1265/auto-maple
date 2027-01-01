"""An interpreter that reads and executes user-created routines."""

import os
import threading
import time
import cv2
import inspect
import importlib
import traceback
from os.path import splitext, basename
from src.common import config, log, utils, vision, vkeys
from src.modules.attacker import Attacker
from src.modules.hunter import Hunter
from src.routine import components
from src.routine.routine import MainRoutine
from src.command_book.command_book import CommandBook
from src.routine.components import Command, Point
from src.common.vkeys import press, click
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

    def __init__(self):
        """Loads a user-defined routine on start up and initializes this Bot's main thread."""

        super().__init__('keybindings')
        config.bot = self

        self.rune_active = False
        self.player_lost = None         # time.time() when the player's marker went missing
        self.holding = False            # Whether the routine waits for the player to be found
        self.rune_pos = (0, 0)
        self.rune_closest_pos = (0, 0)      # Location of the Point closest to rune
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

        self.ready = True
        config.listener.enabled = True
        while True:
            if self.hunter.interrupted:
                self.hunter.resume()
            elif config.enabled and len(config.routine) > 0:
                if config.quanah_world and not self.hunter.ready():
                    continue
                if not self._player_visible():
                    time.sleep(0.05)
                    continue

                # Buff
                self.command_book.buff.main()

                # A Routine or a Point whose interval is over goes first
                due = config.routine.hop_in()
                if due is not None:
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
