"""Pure functions that locate the game window, the minimap and the player.

These have no threads or global state, so the capture loop, the movement
controller and outside tools can all share them.
"""

import ctypes
from ctypes import wintypes

import cv2
import numpy as np


# The distance between the top of the minimap and the top of the screen
MINIMAP_TOP_BORDER = 5

# The thickness of the other three borders of the minimap
MINIMAP_BOTTOM_BORDER = 9

WINDOW_TITLE = 'MapleStory'

# The top-left and bottom-right corners of the minimap
MM_TL_TEMPLATE = cv2.imread('assets/minimap_tl_template.png', 0)
MM_BR_TEMPLATE = cv2.imread('assets/minimap_br_template.png', 0)

MMT_HEIGHT = max(MM_TL_TEMPLATE.shape[0], MM_BR_TEMPLATE.shape[0])
MMT_WIDTH = max(MM_TL_TEMPLATE.shape[1], MM_BR_TEMPLATE.shape[1])

# The player's symbol on the minimap
PLAYER_TEMPLATE = cv2.imread('assets/player_template.png', 0)
PT_HEIGHT, PT_WIDTH = PLAYER_TEMPLATE.shape

PLAYER_THRESHOLD = 0.8

# The same marker in color, and a mask that leaves out its white ring and the map behind its corners
PLAYER_COLOR_TEMPLATE = cv2.imread('assets/player_template.png')
_y, _x = np.mgrid[:PT_HEIGHT, :PT_WIDTH]
PLAYER_MASK = cv2.merge([np.uint8(
    (_x - (PT_WIDTH - 1) / 2) ** 2 + (_y - (PT_HEIGHT - 1) / 2) ** 2 <= 4.3 ** 2) * 255] * 3)

# The darkest and brightest BGR color of the marker's yellow inside
PLAYER_YELLOW = (0, 180, 200), (120, 255, 255)

# How the game draws a nametag: the font, its height in pixels, the box's height, the space in
# the box to the left and right of the name, and the gray levels of the text and the box
NAMETAG_FONT = 'Arial'
NAMETAG_FONT_SIZE = 12
NAMETAG_HEIGHT = 16
NAMETAG_LEFT, NAMETAG_RIGHT = 2, 3
NAMETAG_TEXT, NAMETAG_BOX = 245, 50

# In recorded gameplay other text scored up to 0.68 for long names, but up to 0.89 for names
# whose nametag is narrower than NAMETAG_SHORT, which can be part of another word
NAMETAG_THRESHOLD = 0.75
NAMETAG_SHORT = 50
NAMETAG_SHORT_THRESHOLD = 0.9

# The distance between the character's feet and the top of the nametag
NAMETAG_GAP = 3

# How far around its last position the nametag is looked for first
NAMETAG_RADIUS = 60

# The buttons of the bar with the map's name, which are gray on maps that have no minimap. They scored
# at least 0.97 in screenshots
NO_MINIMAP_TEMPLATE = cv2.imread('assets/no_minimap_template.png')
NO_MINIMAP_THRESHOLD = 0.93
# The bar that the player can move says 'Quanah : <name>'. Both are drawn like nametags, and scored 1.0
# in screenshots. The name is this many pixels right of 'Quanah', which other places do not have
MAP_REGION, MAP_NAME_LEFT = 'Quanah', 54
MAP_NAME_THRESHOLD = 0.85

# The size of the game window that the positions of the timer and the HP bar below are for
UI_WIDTH, UI_HEIGHT = 1024, 768

# The thickness of the window's left border and title bar, if it has them
WINDOW_LEFT, WINDOW_TOP = 8, 31

# The "Time Left" timer of Quanah world, as (left, top, right, bottom), and the left edges of its
# digits (minutes, seconds) inside it
TIMER_BOX = (489, 69, 594, 99)
TIMER_DIGITS = (0, 20, 67, 88)

# The middle of each segment of a digit, as (left, top, right, bottom) inside the digit, and
# which segments are lit for 0 to 9: top, upper left, upper right, middle, lower left, lower
# right, bottom
TIMER_SEGMENTS = ((5, 1, 12, 3), (1, 5, 4, 12), (13, 5, 16, 12), (5, 14, 12, 16),
                  (1, 18, 4, 25), (13, 18, 16, 25), (5, 27, 12, 29))
TIMER_LIT = ('1110111', '0010010', '1011101', '1011011', '0111010', '1101011', '1101111',
             '1010010', '1111111', '1111011')

# The red levels above which a segment is lit, and below which it is not
TIMER_ON, TIMER_OFF = 170, 110

# The rows of the HP bar just below its numbers, as (left, top, right, bottom). The key slots can
# cover its right end, from about 75%
HP_BOX = (416, 725, 616, 728)

# How much a column of the filled part differs between its strongest and weakest color, and how
# much brighter the edge at the end of that part is, in green, and how red it is at least. Most
# things that cover the bar have no such edge, but a follow figure's window can read as 70%
HP_COLOR = 60
HP_EDGE = 25
HP_EDGE_RED = 215

# Normalized match scores below which a bottom-right corner is doubted, and above which
# another candidate replaces it
BR_BAD_SCORE = 0.55
BR_GOOD_SCORE = 0.6

# The gray level from which a pixel can belong to the minimap's white frame
FRAME_WHITE = 190

_user32 = ctypes.windll.user32


def _find_handle(name):
    """
    Finds the game window's handle: the window titled NAME (as Auto Maple always did),
    or else, like cube's window_pos.get_classname, a window class containing NAME.
    """

    import win32gui

    handle = win32gui.FindWindow(None, name)
    if handle:
        return handle
    classes = []

    def collect(hwnd, _):
        if win32gui.IsWindowVisible(hwnd):
            classes.append(win32gui.GetClassName(hwnd))

    win32gui.EnumWindows(collect, None)
    for cname in classes:
        if name in cname:
            handle = win32gui.FindWindow(cname, None)
            if handle:
                return handle
    return None


def find_window(name=WINDOW_TITLE):
    """
    Finds the game window on screen.
    :param name:    Text in the window's class name, or its exact title.
    :return:        (left, top, right, bottom) in physical pixels, or None if not found.
    """

    handle = _find_handle(name)
    if not handle:
        return None
    rect = wintypes.RECT()
    _user32.GetWindowRect(handle, ctypes.pointer(rect))
    left, top = max(0, rect.left), max(0, rect.top)
    right = max(left + MMT_WIDTH, rect.right)
    bottom = max(top + MMT_HEIGHT, rect.bottom)
    return left, top, right, bottom


def game_has_focus(name=WINDOW_TITLE):
    """Returns True if the game window is the foreground window."""

    handle = _find_handle(name)
    return bool(handle) and _user32.GetForegroundWindow() == handle


def to_gray(frame):
    """Converts a BGR or BGRA frame to grayscale."""

    if frame.ndim == 2:
        return frame
    if frame.shape[2] == 4:
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2GRAY)
    return cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)


def _check_bottom_right(gray, tl, guess):
    """
    TM_CCOEFF favours high-contrast areas, so on some maps it picks a spot in the scenery
    as the minimap's bottom-right corner. If GUESS barely resembles the corner and there is
    a clearly better match below and to the right of the top-left corner TL, returns that
    match. Otherwise returns GUESS unchanged.
    """

    scores = cv2.matchTemplate(gray, MM_BR_TEMPLATE, cv2.TM_CCOEFF_NORMED)
    if scores[guess[1], guess[0]] >= BR_BAD_SCORE:
        return guess
    region = scores[tl[1]:, tl[0]:]
    if region.size == 0:
        return guess
    _, best, _, loc = cv2.minMaxLoc(region)
    if best < BR_GOOD_SCORE:
        return guess
    return loc[0] + tl[0], loc[1] + tl[1]


def _best_corner(gray, template):
    """
    Returns the top-left of TEMPLATE's best match in GRAY. TM_CCOEFF alone favours
    high-contrast spots such as the buff icons, so among the places it rates at least half
    as high as its best, this picks the one whose normalized score is highest. Flat areas,
    where the normalized score means nothing, never reach that cut.
    """

    raw = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF)
    normed = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
    normed[raw < 0.5 * raw.max()] = -1
    _, _, _, loc = cv2.minMaxLoc(normed)
    return loc


def _follow_frame(gray, mm_tl):
    """
    Follows the minimap's white frame from its inner top-left corner MM_TL, along the top and
    the left side. Returns the inner bottom-right corner, or None if the other two sides are not
    where these end, for example because something covers the frame.
    """

    white = gray >= FRAME_WHITE
    left, top = mm_tl
    start = 3       # The corners are round
    row, column = white[top - 1, left + start:], white[top + start:, left - 1]
    if row.all() or column.all():
        return None
    right = left + start + int(np.argmin(row))
    bottom = top + start + int(np.argmin(column))
    if right - left <= PT_WIDTH or bottom - top <= PT_HEIGHT:
        return None
    sides = white[bottom, left + start:right - start], white[top + start:bottom - start, right]
    if min(side.mean() for side in sides) < 0.9:
        return None
    return right, bottom


def find_minimap(frame):
    """
    Finds the inner area of the minimap using its white frame, or else its corner templates.
    :param frame:   A BGR frame of the game window.
    :return:        ((left, top), (right, bottom)) of the minimap inside FRAME.
    """

    gray = to_gray(frame)
    tl = _best_corner(gray, MM_TL_TEMPLATE)
    mm_tl = (tl[0] + MINIMAP_BOTTOM_BORDER, tl[1] + MINIMAP_TOP_BORDER)
    mm_br = _follow_frame(gray, mm_tl)
    if mm_br:
        return mm_tl, mm_br

    result = cv2.matchTemplate(gray, MM_BR_TEMPLATE, cv2.TM_CCOEFF)
    _, _, _, br_tl = cv2.minMaxLoc(result)
    br_tl = _check_bottom_right(gray, tl, br_tl)
    br = (br_tl[0] + MM_BR_TEMPLATE.shape[1], br_tl[1] + MM_BR_TEMPLATE.shape[0])

    mm_br = (
        max(mm_tl[0] + PT_WIDTH, br[0] - MINIMAP_BOTTOM_BORDER),
        max(mm_tl[1] + PT_HEIGHT, br[1] - MINIMAP_BOTTOM_BORDER)
    )
    return mm_tl, mm_br


def shows_minimap_frame(frame):
    """
    Returns whether the minimap's white frame is fully visible. While the screen fades in after a
    map change it is still too dark, and find_minimap may take something else for the minimap.
    """

    gray = to_gray(frame)
    left, top = _best_corner(gray, MM_TL_TEMPLATE)
    return _follow_frame(gray, (left + MINIMAP_BOTTOM_BORDER, top + MINIMAP_TOP_BORDER)) is not None


def crop(frame, rect):
    """Crops FRAME to RECT, given as ((left, top), (right, bottom))."""

    (left, top), (right, bottom) = rect
    return frame[top:bottom, left:right]


def find_player(minimap, threshold=PLAYER_THRESHOLD):
    """
    Finds the player's marker on the minimap.
    :param minimap:     A BGR crop of the minimap.
    :param threshold:   The minimum template match score.
    :return:            The marker's centre in minimap pixels, or None.
    """

    if PLAYER_TEMPLATE.shape[0] > minimap.shape[0] or PLAYER_TEMPLATE.shape[1] > minimap.shape[1]:
        return None
    gray = to_gray(minimap)
    result = cv2.matchTemplate(gray, PLAYER_TEMPLATE, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(result)
    if score >= threshold:
        return (int(round(loc[0] + PT_WIDTH / 2)), int(round(loc[1] + PT_HEIGHT / 2)))
    return _find_player_at_edge(gray, threshold) or _find_player_in_crowd(minimap, threshold)


def _find_player_in_crowd(minimap, threshold):
    """
    Other markers that touch the player's change what is around it, which lowers the score of
    the whole square below the threshold although the marker itself is in full view. Compares
    colors, and only inside the marker. Returns the marker's centre in minimap pixels, or None.
    """

    # Comparing inside a mask is slow, so only the part of the minimap with yellow in it is
    minimap = minimap[:, :, :3]
    left, top, width, height = cv2.boundingRect(cv2.inRange(minimap, *PLAYER_YELLOW))
    if not width:
        return None
    x, y = max(0, left - PT_WIDTH), max(0, top - PT_HEIGHT)
    area = minimap[y:top + height + PT_HEIGHT, x:left + width + PT_WIDTH]
    result = cv2.matchTemplate(area, PLAYER_COLOR_TEMPLATE, cv2.TM_CCOEFF_NORMED, mask=PLAYER_MASK)
    # Flat areas give no number
    result = np.nan_to_num(result, nan=-1.0, posinf=-1.0, neginf=-1.0)
    _, score, _, loc = cv2.minMaxLoc(result)
    if score < threshold:
        return None
    return int(round(x + loc[0] + PT_WIDTH / 2)), int(round(y + loc[1] + PT_HEIGHT / 2))


# The fewest marker columns that must show for a marker cut off at a wall to count
PLAYER_MIN_VISIBLE = 5


def _find_player_at_edge(gray, threshold):
    """
    At the left and right walls the game cuts the player's marker off at the minimap's edge,
    so the whole template never matches there. Matches the part of the template that is
    still visible against the strip along each edge. Returns the marker's centre in minimap
    pixels, which can lie just outside the minimap, or None.
    """

    width = gray.shape[1]
    best, centre = threshold, None
    for visible in range(PLAYER_MIN_VISIBLE, PT_WIDTH):
        hidden = PT_WIDTH - visible
        # Right wall: the marker's left part shows in the last VISIBLE columns
        result = cv2.matchTemplate(gray[:, width - visible:], PLAYER_TEMPLATE[:, :visible],
                                   cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(result)
        if score >= best:
            best = score
            centre = (width - visible + PT_WIDTH / 2, loc[1] + PT_HEIGHT / 2)
        # Left wall: the marker's right part shows in the first VISIBLE columns
        result = cv2.matchTemplate(gray[:, :visible], PLAYER_TEMPLATE[:, hidden:],
                                   cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(result)
        if score >= best:
            best = score
            centre = (PT_WIDTH / 2 - hidden, loc[1] + PT_HEIGHT / 2)
    if centre is None:
        return None
    return int(round(centre[0])), int(round(centre[1]))


def draw_nametag(name):
    """
    Draws the nametag of the character called NAME like the game does.
    :param name:    The character's name.
    :return:        The template for find_nametag(), or None if NAME is empty.
    """

    import win32con
    import win32gui
    import win32ui

    if not name:
        return None
    screen = win32gui.GetDC(0)
    source = win32ui.CreateDCFromHandle(screen)
    dc = source.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    try:
        dc.SelectObject(win32ui.CreateFont({
            'name': NAMETAG_FONT,
            'height': -NAMETAG_FONT_SIZE,
            'weight': win32con.FW_NORMAL,
            'quality': win32con.NONANTIALIASED_QUALITY
        }))
        width = dc.GetTextExtent(name)[0] + NAMETAG_LEFT + NAMETAG_RIGHT
        bitmap.CreateCompatibleBitmap(source, width, NAMETAG_HEIGHT)
        dc.SelectObject(bitmap)
        dc.FillSolidRect((0, 0, width, NAMETAG_HEIGHT), 0)
        dc.SetTextColor(0xFFFFFF)
        dc.TextOut(NAMETAG_LEFT, 0, name)
        pixels = np.frombuffer(bitmap.GetBitmapBits(True), np.uint8)
    finally:
        dc.DeleteDC()
        win32gui.ReleaseDC(0, screen)
        if bitmap.GetHandle():
            win32gui.DeleteObject(bitmap.GetHandle())
    text = pixels.reshape(NAMETAG_HEIGHT, width, 4)[:, :, 0] > 0
    return np.where(text, NAMETAG_TEXT, NAMETAG_BOX).astype(np.uint8)


def has_no_minimap(frame):
    """Returns whether FRAME shows the bar of a map that has no minimap, wherever the player put it."""

    height, width = NO_MINIMAP_TEMPLATE.shape[:2]
    if frame.shape[0] < height or frame.shape[1] < width:
        return False
    scores = cv2.matchTemplate(frame[:, :, :3], NO_MINIMAP_TEMPLATE, cv2.TM_CCOEFF_NORMED)
    return bool(np.nan_to_num(scores, nan=-1.0, posinf=-1.0).max() >= NO_MINIMAP_THRESHOLD)


def find_map_name(frame, name):
    """
    Finds the bar that says 'Quanah : NAME', wherever the player has put it.
    :return:    The middle of NAME in FRAME's pixels, or None if the character is on another map.
    """

    for text in (name, MAP_REGION):
        if text not in _map_names:
            _map_names[text] = draw_nametag(text)
    template, region = _map_names[name], _map_names[MAP_REGION]
    height, width = template.shape
    gray = to_gray(frame)
    if gray.shape[0] < height or gray.shape[1] < width:
        return None
    scores = cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
    while True:
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if not score >= MAP_NAME_THRESHOLD:
            return None
        if _match_nametag(frame, region, x - MAP_NAME_LEFT, y, 2, MAP_NAME_THRESHOLD):
            return x + width // 2, y + height // 2
        scores[max(0, y - height):y + height, max(0, x - width):x + width] = -1


def shows_map_name(frame, name):
    """Returns whether the game says that the map is called NAME."""

    return find_map_name(frame, name) is not None


_map_names = {}     # The drawn names of maps


def find_nametag(frame, template, last=None):
    """
    Finds the character in the game window by the nametag under their feet.
    :param frame:       A BGR frame of the game window.
    :param template:    The character's nametag from draw_nametag(), or None.
    :param last:        Where the character was in the previous frame, if known. Looking
                        around there first is much faster than searching the whole frame.
    :return:            The position of the character's feet in FRAME's pixels, or None if
                        the nametag is hidden or not there.
    """

    if template is None:
        return None
    height, width = template.shape
    if height > frame.shape[0] or width > frame.shape[1]:
        return None
    threshold = NAMETAG_SHORT_THRESHOLD if width < NAMETAG_SHORT else NAMETAG_THRESHOLD

    tag = None
    if last is not None:
        tag = _match_nametag(frame, template, last[0] - width // 2, last[1] + NAMETAG_GAP,
                             NAMETAG_RADIUS, threshold)
    if tag is None:
        # At half the height the search takes about half the time and still ranks the nametag
        # among the best few spots, which are then compared at full size
        half = cv2.resize(to_gray(frame), None, fx=1, fy=0.5, interpolation=cv2.INTER_AREA)
        half_tag = cv2.resize(template, None, fx=1, fy=0.5, interpolation=cv2.INTER_AREA)
        result = cv2.matchTemplate(half, half_tag, cv2.TM_CCOEFF_NORMED)
        for _ in range(8):
            _, _, _, (x, y) = cv2.minMaxLoc(result)
            tag = _match_nametag(frame, template, x, y * 2, 3, threshold)
            if tag is not None:
                break
            result[max(0, y - 2):y + 3, max(0, x - 4):x + 5] = -1
    if tag is None:
        return None
    return tag[0] + width // 2, tag[1] - NAMETAG_GAP


def _match_nametag(frame, template, x, y, radius, threshold):
    """
    Returns the nametag's top-left corner in FRAME if it is at most RADIUS pixels from (X, Y),
    otherwise None.
    """

    height, width = template.shape
    left, top = max(0, x - radius), max(0, y - radius)
    area = frame[top:max(0, y + radius + height), left:max(0, x + radius + width)]
    if area.shape[0] < height or area.shape[1] < width:
        return None
    result = cv2.matchTemplate(to_gray(area), template, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(result)
    if score < threshold:
        return None
    return left + loc[0], top + loc[1]


def game_area(frame):
    """
    Returns where the game is in FRAME, as (left, top, width, height), which is without the title
    bar and the borders if the window has them.
    """

    height, width = frame.shape[:2]
    if 0 < height - UI_HEIGHT <= 2 * WINDOW_TOP:
        return WINDOW_LEFT, WINDOW_TOP, UI_WIDTH, UI_HEIGHT
    return 0, 0, width, height


def _ui_areas(frame, box):
    """
    Yields the areas of FRAME where BOX of a 1024x768 game window can be. In a stretched window
    everything is at the same ratio of its width and height. With a higher resolution set in the
    game, the timer and the HP bar keep their size, and their distance from the middle and from
    the top or the bottom of the window. A window with a title bar has the game inside its borders.
    """

    height, width = frame.shape[:2]
    left, top, right, bottom = box
    game_left, game_top, _, _ = game_area(frame)
    if game_top:
        yield frame[game_top + top:game_top + bottom, game_left + left:game_left + right, :3]
    x, y = width / UI_WIDTH, height / UI_HEIGHT
    yield frame[round(top * y):round(bottom * y), round(left * x):round(right * x), :3]
    if (width, height) != (UI_WIDTH, UI_HEIGHT):
        x = (width - UI_WIDTH) // 2
        y = height - UI_HEIGHT if top > UI_HEIGHT / 2 else 0
        if x + left >= 0 and y + top >= 0:
            yield frame[y + top:y + bottom, x + left:x + right, :3]


def read_hp(frame):
    """
    Reads the character's HP from how far its bar is filled.
    :param frame:   A BGR frame of the game window.
    :return:        The HP in percent, or None if the bar is full or something covers its end.
    """

    for area in _ui_areas(frame, HP_BOX):
        columns = area.mean(axis=0)
        scale = len(columns) / (HP_BOX[2] - HP_BOX[0])
        near, far = max(3, round(4 * scale)), max(6, round(7 * scale))
        filled = columns.max(axis=1) - columns.min(axis=1) >= HP_COLOR
        filled[:near] = filled[near]    # The bar has a round corner
        if not filled[0]:
            continue        # The bar is not here
        end = int(np.argmin(filled))
        if end <= far + 1:      # 0 if all are filled
            return None
        edge = columns[end - near // 2:end + 1]
        edge = edge[edge[:, 2] >= HP_EDGE_RED, 1]
        if len(edge) and edge.max() - columns[end - far:end - near + 1, 1].mean() >= HP_EDGE:
            return 100 * end / len(columns)
        return None
    return None


def read_timer(frame):
    """
    Reads the "Time Left" timer of Quanah world.
    :param frame:   A BGR frame of the game window.
    :return:        The seconds left, or None if the timer is not there or not clear.
    """

    size = TIMER_BOX[2] - TIMER_BOX[0], TIMER_BOX[3] - TIMER_BOX[1]
    for area in _ui_areas(frame, TIMER_BOX):
        if area.shape[1::-1] != size:
            area = cv2.resize(area, size, interpolation=cv2.INTER_LINEAR)
        seconds = _read_timer_digits(area)
        if seconds is not None:
            return seconds
    return None


def _read_timer_digits(area):
    """Returns the seconds that the timer in AREA shows, or None if it is not clear."""

    digits = []
    for i, x in enumerate(TIMER_DIGITS):
        lit = ''
        for left, top, right, bottom in TIMER_SEGMENTS:
            level = area[top:bottom, x + left:x + right, 2].mean()
            if TIMER_OFF <= level <= TIMER_ON:
                return None
            lit += '1' if level > TIMER_ON else '0'
        if i == 0 and '1' not in lit:
            lit = TIMER_LIT[0]      # Under 10 minutes the first digit is dark
        if lit not in TIMER_LIT:
            return None
        digits.append(TIMER_LIT.index(lit))
    minutes, seconds = digits[0] * 10 + digits[1], digits[2] * 10 + digits[3]
    return minutes * 60 + seconds if seconds < 60 else None


def is_black(frame):
    """Returns whether the screen is black, or nearly, such as when it fades out between two maps."""

    return np.count_nonzero(to_gray(frame) < 15) / (frame.shape[0] * frame.shape[1]) > 0.9


def to_relative(point, minimap):
    """
    Converts minimap pixels to the relative coordinates routines use. Both axes are
    divided by the minimap width, so x is in [0, 1] and one unit is the same distance
    on both axes (same as utils.convert_to_relative).
    """

    width = minimap.shape[1]
    return point[0] / width, point[1] / width


def to_pixels(point, minimap):
    """Converts relative coordinates back to minimap pixels."""

    width = minimap.shape[1]
    return int(round(point[0] * width)), int(round(point[1] * width))


def annotate(minimap, player=None, target=None, path=(), tolerance=None, scale=4):
    """
    Draws the player, an optional target and path onto an enlarged copy of MINIMAP.
    :param minimap:     A BGR crop of the minimap.
    :param player:      The player's relative position, or None.
    :param target:      A relative target position, or None.
    :param path:        A sequence of relative positions the player went through.
    :param tolerance:   If given, draws a square that reaches this far from TARGET on each side.
    :param scale:       How much to enlarge the minimap so it is readable.
    :return:            The annotated image.
    """

    image = cv2.resize(minimap[:, :, :3], None, fx=scale, fy=scale,
                       interpolation=cv2.INTER_NEAREST)
    image = np.ascontiguousarray(image)

    def px(p):
        x, y = to_pixels(p, minimap)
        return x * scale, y * scale

    if len(path) > 1:
        pts = np.array([px(p) for p in path], np.int32)
        cv2.polylines(image, [pts], False, (255, 255, 0), 1)
    if target is not None:
        cv2.drawMarker(image, px(target), (0, 0, 255), cv2.MARKER_CROSS, 12, 2)
        if tolerance:
            x, y = px(target)
            reach = int(round(tolerance * minimap.shape[1] * scale))
            cv2.rectangle(image, (x - reach, y - reach), (x + reach, y + reach), (0, 0, 255), 1)
    if player is not None:
        cv2.circle(image, px(player), 5, (0, 255, 0), 2)
        label = f'({player[0]:.3f}, {player[1]:.3f})'
        cv2.putText(image, label, (4, image.shape[0] - 6), cv2.FONT_HERSHEY_SIMPLEX,
                    0.45, (0, 255, 0), 1, cv2.LINE_AA)
    return image
