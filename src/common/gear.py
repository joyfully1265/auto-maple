"""Decides which training equipment of Quanah to keep, from the text of its tooltip.

A finished 3L set has 3 each of 6 skill lines on 6 pieces, so every piece of it needs 3 of these lines.
All other pieces can be extracted. The tooltip is read with the qwinventory package.
"""

import re
import cv2


# UNCLEAR is what another look at the tooltip may change. OTHER_ITEM is nothing to extract
KEEP, EXTRACT, UNCLEAR, OTHER_ITEM = 'keep', 'extract', 'unclear', 'other'

# The equipment types that a 3L set consists of, as qwinventory calls them
SET_TYPES = ('Hat', 'Top', 'Bottom', 'Cape', 'Glove', 'Shoe')
FULL_LINES = 3

# What only training equipment has in its name
TRAINING_NAME = re.compile(r'super\s*charged', re.IGNORECASE)
# The training copies of boss accessories, such as '[Hologram] Commanding Force Earring'. The game has
# 17, none of them a part of the set. OCR can add text from behind the tooltip before it. Some skill
# lines of the other pieces say it, too
HOLOGRAM_NAME = re.compile(r'h[o0][l1i][o0]gram(?!.*(?:enhanc|skill))', re.IGNORECASE)

REQUIRED = re.compile(r'\W*required\s*(?:job|level)', re.IGNORECASE)     # Below the name

# The skill lines, the first match counts. The rows of all classes also say 'Attack', and those of
# boss and critical damage also say 'Damage Enhancement'
OTHER = 'other'
LINES = tuple((re.compile(pattern, re.IGNORECASE), line) for pattern, line in (
    (r'magician|bowman|warrior|thief|pirate|boss|ignore|defense', OTHER),
    (r'critical', 'Crit DMG'),
    (r'dimension|leap', 'Dimensional Leap'),
    (r'white|hole\b', 'White Hole'),
    (r'regist', 'Registry'),
    (r'attack\s*power|magic\s*att', 'ATK'),
    (r'damage\s*enh', 'DMG'),
))
# What the skill lines end with. OCR can add text from behind the tooltip after it
LEVEL = re.compile(r'\b(?:lvl?|level)\b\.?\s*[+-]\s*\d', re.IGNORECASE)
# The stats above the skill lines
STAT = re.compile(r'\W*(?:str|dex|int|luk|all\s*stats?|max\s*[hm]p|attack\s*power|magic\s*att|defense|speed'
                  r'|jump|boss\s*damage|damage|enemy\s*def|ignored?\s*enemy)\b', re.IGNORECASE)
# How the second row of a long skill line begins
SECOND_ROW = re.compile(r'\W*(?:enhancement\s*)?(?:skill\s*)?(?:lvl?|level)\b', re.IGNORECASE)
BELOW_LINES = re.compile(r'croll\s*enh', re.IGNORECASE)      # OCR can misread the first letter

# Rows of the tooltip are 16 pixels apart, or 20 between the stats and the skill lines. A larger
# distance means that OCR missed a row
MAX_ROW_DISTANCE = 26
# How far right of the tooltip's text other text starts, which is behind the tooltip
MAX_INDENT = 100


def prepare(tooltip):
    """
    Makes the text of TOOLTIP, a BGR picture, black on white like the cube project does. What shines
    through the tooltip is much darker than its text, so it is gone then. Otherwise OCR reads it, such
    as 'ort' from the inventory's Sort button. The scale and the borders are those of qwinventory.
    """

    from qwinventory import tooltip as qw

    image = cv2.resize(tooltip[:, qw._OCR_LEFT_OFFSET:], None, fx=qw._OCR_SCALE, fy=qw._OCR_SCALE,
                       interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(cv2.bitwise_not(image), cv2.COLOR_BGR2GRAY)
    _, image = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    image = cv2.copyMakeBorder(image, *[qw._OCR_PADDING] * 4, cv2.BORDER_REPLICATE)
    return cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)


def read_rows(reader, tooltip):
    """Returns the TooltipRows in TOOLTIP, like READER.read_rows() of qwinventory, but prepared."""

    from qwinventory import tooltip as qw

    result = reader._engine.predict(prepare(tooltip))[0]
    return qw._group_rows(result['rec_texts'], qw._to_tooltip_boxes(result['rec_boxes']))


def classify(row):
    """Returns the skill line in ROW, OTHER if the set does not need it, or None if not readable."""

    level = LEVEL.search(row)
    name = row[:level.start()] if level else row
    return next((line for pattern, line in LINES if pattern.search(name)), None)


def skill_lines(rows):
    """
    Returns the text of each skill line in ROWS, the tooltip's TooltipRows, or None if any part of them
    could be missing, as the mouse cursor covers some of the tooltip. From the row below them up to the
    last stat there must be no gap, and each line must be there up to its level, such as 'Lv. +1'.
    """

    rows = sorted(rows, key=lambda row: row.center_y)
    end = next((i for i, row in enumerate(rows) if BELOW_LINES.search(row.text.strip())), None)
    if end is None:
        return None
    texts, below = [], rows[end]
    for row in reversed(rows[:end]):
        if abs(row.box[0] - rows[end].box[0]) > MAX_INDENT:
            continue
        if below.center_y - row.center_y > MAX_ROW_DISTANCE:
            return None
        if STAT.match(row.text) and not LEVEL.search(row.text):
            break
        texts.insert(0, row.text)
        below = row
    else:
        return None

    lines, first_row = [], None
    for text in texts:
        if first_row is not None:
            if not SECOND_ROW.match(text):
                return None
            text, first_row = f'{first_row} {text}', None
        if LEVEL.search(text):
            lines.append(text)
        else:
            first_row = text
    return lines if first_row is None else None


def full_name(rows):
    """
    Returns the name of the training equipment whose tooltip has these ROWS, or None if it is something
    else. A long name goes on in a second row, such as '(Warrior)', and qwinventory only returns that.
    """

    rows = sorted(rows, key=lambda row: row.center_y)
    # Below this, other texts say 'Supercharged' and '[Hologram]', too
    end = next((i for i, row in enumerate(rows) if REQUIRED.match(row.text)), 0)
    for row, below in zip(rows[:end], rows[1:end + 1]):
        if TRAINING_NAME.search(row.text) or HOLOGRAM_NAME.search(row.text):
            second = below.text.strip()
            return f'{row.text.strip()} {second}' if second.startswith('(') else row.text.strip()
    return None


def judge(rows):
    """
    Decides about the equipment whose tooltip has these ROWS. Extracting cannot be undone, so anything
    that is not clear stays.
    :param rows:    TooltipRows from qwinventory's reader.
    :return:        (KEEP, EXTRACT, UNCLEAR or OTHER_ITEM, a description)
    """

    from qwinventory.solver import slot_for_type
    from qwinventory.tooltip import parse_tooltip_rows

    gear = parse_tooltip_rows(rows)
    name = full_name(rows) or gear.name or 'unknown item'
    if any(re.search(r'currently\s*equipped', row.text, re.IGNORECASE) for row in rows):
        return UNCLEAR, f'{name}: this is the tooltip of worn equipment'
    kind, named = slot_for_type(gear.equipment_type), slot_for_type(name)
    hologram = HOLOGRAM_NAME.search(name)
    if hologram and kind not in SET_TYPES:
        return EXTRACT, f'{name}: not a part of the set'
    if not hologram and not TRAINING_NAME.search(name):
        return OTHER_ITEM, f'{name}: not training equipment'
    if kind is None:
        return UNCLEAR, f'{name}: its type is not readable'
    if kind not in SET_TYPES:
        if named in SET_TYPES:
            return UNCLEAR, f"{name}: its type reads '{kind}'"
        return EXTRACT, f'{name}: not a part of the set'

    texts = skill_lines(rows)
    if texts is None:
        return UNCLEAR, f'{name}: a part of the skill lines is covered or not readable'
    lines = [classify(text) for text in texts]
    wanted = sorted({line for line in lines if line not in (None, OTHER)})
    description = f"{name}: {', '.join(wanted) or 'no wanted lines'}"
    if len(wanted) >= FULL_LINES:
        return KEEP, description
    if None in lines:
        return UNCLEAR, f'{description}, and a line that is not readable'
    return EXTRACT, description
