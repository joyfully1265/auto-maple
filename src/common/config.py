"""A collection of variables shared across multiple modules."""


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

# Describes whether the main bot loop is currently running or not
enabled = False

# When the user last started the bot, as in time.time()
started_at = None

# Represents the current shortest path that the bot is taking
path = []

# How to solve runes (--rune). 0: skip them, 1: TensorFlow model, 2: rune_solver package
rune = 1

# Whether the character is in Quanah world (Quanah tab). The bot then goes back into the map when
# the "Time Left" timer runs out
quanah_world = False

# The id of the map with monsters that the bot goes to (Quanah tab). 693106701 is 'Basic 3'
quanah_map = 693106701

# Press the potion key when HP is at or below this percentage, or None: do not (Settings tab)
potion_threshold = None


# Whether the notifier plays the siren in dangerous events (Settings tab)
alarm_sound = True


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
