import time
import cv2
import tkinter as tk
from src.gui.interfaces import LabelFrame
from src.common import config, utils
from src.routine.components import Point
try:
    from PIL import ImageTk, Image
except ImportError:
    Image = None                # Not installed: the minimap is drawn as a PPM picture instead


class Minimap(LabelFrame):
    PREVIEW_FPS = 10                # How often the minimap picture is redrawn
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Minimap', **kwargs)

        self.WIDTH = 400
        self.HEIGHT = 300
        buttons = tk.Frame(self)
        buttons.pack(fill='x', padx=5, pady=(5, 0))
        self.refresh_button = tk.Button(buttons, text='\u21bb', width=3, command=self._refresh,
                                        font=('Segoe UI Symbol', 9))
        self.refresh_button.pack(side=tk.RIGHT)

        self.canvas = tk.Canvas(self, bg='black',
                                width=self.WIDTH, height=self.HEIGHT,
                                borderwidth=0, highlightthickness=0)
        self.canvas.pack(expand=True, fill='both', padx=5, pady=5)

        self.position = tk.StringVar(value='Player: -')
        tk.Label(self, textvariable=self.position, anchor='w', font=('Consolas', 10)).pack(
            fill='x', padx=5, pady=(0, 5))
        self.container = None
        self.last_draw = 0          # time.time() of the last redraw

    def _refresh(self):
        """Finds the game window and minimap again, as at startup."""

        if config.capture is None or not self.refresh_button.winfo_exists():
            return
        self.refresh_button.config(state=tk.DISABLED)

        config.capture.calibrated = False
        self.after(50, self._check_refreshed)

    def _check_refreshed(self):
        """Polls, on the GUI thread, until the capture has found the minimap again."""

        if not config.capture.calibrated:
            self.after(50, self._check_refreshed)
            return
        self.refresh_button.config(state=tk.NORMAL)

    def display_minimap(self):
        """Updates the Main page with the current minimap."""

        minimap = config.capture.minimap
        if minimap:
            rune_active = minimap['rune_active']
            rune_pos = minimap['rune_pos']
            path = minimap['path']
            player_pos = minimap['player_pos']

            # Same x, y as routine Points: fractions of the minimap's width, (0, 0) top-left
            pos = 'x={:.3f}  y={:.3f}'.format(*player_pos)
            if minimap.get('player_found', True):
                self.position.set(f'Player: {pos}')
            else:
                self.position.set(f'Player: not found (last {pos})')
            now = time.time()
            if now - self.last_draw < 1 / Minimap.PREVIEW_FPS:
                return
            self.last_draw = now

            img = cv2.cvtColor(minimap['minimap'], cv2.COLOR_BGR2RGB)
            height, width, _ = img.shape

            # Resize minimap to fit the Canvas
            ratio = min(self.WIDTH / width, self.HEIGHT / height)
            new_width = int(width * ratio)
            new_height = int(height * ratio)
            if new_height * new_width > 0:
                img = cv2.resize(img, (new_width, new_height), interpolation=cv2.INTER_AREA)

            # Mark the position of the active rune
            if rune_active:
                cv2.circle(img,
                           utils.convert_to_absolute(rune_pos, img),
                           3,
                           (128, 0, 128),
                           -1)

            # Draw the current path that the program is taking
            if config.enabled and len(path) > 1:
                for i in range(len(path) - 1):
                    start = utils.convert_to_absolute(path[i], img)
                    end = utils.convert_to_absolute(path[i + 1], img)
                    cv2.line(img, start, end, (0, 255, 255), 1)

            # Draw each Point in the routine as a rectangle
            for p in config.routine.sequence:
                if isinstance(p, Point):
                    utils.draw_location(img,
                                        p.location,
                                        (0, 255, 0) if config.enabled else (255, 0, 0))

            # And the one that is selected on top of the others
            selected = config.gui.view.tree.selected
            if selected is not None and isinstance(selected.component, Point):
                utils.draw_location(img, selected.component.location, (255, 215, 0))

            # Display the current Layout
            if config.layout:
                config.layout.draw(img)

            # Draw the player's position on top of everything
            cv2.circle(img,
                       utils.convert_to_absolute(player_pos, img),
                       3,
                       (0, 0, 255),
                       -1)

            # Display the minimap in the Canvas
            if Image is not None:
                img = ImageTk.PhotoImage(Image.fromarray(img))
            else:
                ppm = cv2.imencode('.ppm', cv2.cvtColor(img, cv2.COLOR_RGB2BGR))[1]
                img = tk.PhotoImage(data=ppm.tobytes())
            if self.container is None:
                self.container = self.canvas.create_image(self.WIDTH // 2,
                                                          self.HEIGHT // 2,
                                                          image=img, anchor=tk.CENTER)
            else:
                self.canvas.itemconfig(self.container, image=img)
            self._img = img                 # Prevent garbage collection
