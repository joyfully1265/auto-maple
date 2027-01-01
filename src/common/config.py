"""A collection of variables shared across multiple modules."""

from collections import deque


#########################
#       Constants       #
#########################
RESOURCES_DIR = 'resources'

# Where recordings to find out afterwards what went wrong are saved, next to the project folder
DEBUG_DIR = '../debug'


#################################
#       Global Variables        #
#################################
# The player's position relative to the minimap
player_pos = (0, 0)

# The position of the player's feet in the game window in pixels, found by their nametag, or
# None while the nametag is hidden, no character name is set or the bot is not running. Routines
# use player_pos.
player_screen_pos = None

# The boxes of the monsters in the game window in pixels, as a list of (left, top, right, bottom),
# or None while the bot is not running or where there cannot be any. The list is empty if there are
# none.
monsters = None

# The picture with these monsters as a Sighting, which also has the character's place in it (see
# monsters.py), or None whenever MONSTERS is
sighting = None

# Describes whether the main bot loop is currently running or not
enabled = False

# When the user last started the bot, as in time.time()
started_at = None

# Represents the current shortest path that the bot is taking
path = []

# How to solve runes (--rune). 0: skip them, 1: TensorFlow model, 2: rune_solver package
rune = 1

# Whether to stop the routine and solve follow figures, or play an alert if that fails
# (--follow-figure). None: off, 'gpu' or 'cpu': on, and what the shapes are detected on
follow_figure = None

# Whether the character is in Quanah world (Quanah tab). The bot then goes back into the map when
# the "Time Left" timer runs out
quanah_world = False

# The id of the map with monsters that the bot goes to (Quanah tab). 693106701 is 'Basic 3'
quanah_map = 693106701

# Whether the qwinventory package is installed and could be imported
can_extract = False

# Whether to extract equipment each time the "Time Left" timer runs out, before going back into the
# map (Quanah tab)
extract = True

# Whether to go through the equipment without extracting it in the end (Quanah tab)
extract_dry_run = False

# Whether the 'Extract now' button started an extraction that has not ended yet
extracting = False

# Press the potion key when HP is at or below this percentage, or None: do not (Settings tab)
potion_threshold = None

# Whether the mob_detector package is installed and its model could be loaded
can_detect_monsters = False

# Whether the bot looks for monsters and attacks them (Settings tab)
detect_and_attack = True

# Whether the bot ignores a monster for a moment after attacking it, as if it was dead (Settings tab)
ignore_attacked = True

# How many attacks a monster takes before that (Settings tab)
attacks_to_ignore = 1

# Whether the notifier plays the siren in dangerous events (Settings tab)
alarm_sound = True

# Repeated during a follow figure, so that the character stays alive
recent_commands = deque(maxlen=10)

# Whether a test program can see commands, keys and routine steps (--hooks, see hooks.py)
hooks = False

# Whether the routine loop waits although the bot is enabled, as 'Extract now' is using it
routine_paused = False


#############################
#       Shared Modules      #
#############################
# The MainRoutine object of the routine that is loaded
routine = None

# Stores the Layout object associated with the current routine
layout = None

# Shares the main bot loop
bot = None

# Shares the video capture loop
capture = None

# Shares the keyboard listener
listener = None

# Shares the gui to all modules
gui = None
