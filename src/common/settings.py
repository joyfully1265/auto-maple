"""
A list of user-defined settings that can be changed by routines. Also contains a collection
of validator functions that can be used to enforce parameter types.
"""


#################################
#      Validator Functions      #
#################################
def validate_nonnegative_int(value):
    """
    Checks whether VALUE can be a valid non-negative integer.
    :param value:   The string to check.
    :return:        VALUE as an integer.
    """

    if int(value) >= 1:
        return int(value)
    raise ValueError(f"'{value}' is not a valid non-negative integer.")


def validate_seconds(value):
    """
    Checks whether VALUE is a number of seconds that is zero or more.
    :param value:   The string to check.
    :return:        VALUE as a float.
    """

    if 0 <= float(value) < float('inf'):
        return float(value)
    raise ValueError(f"'{value}' is not a valid number of seconds.")


def validate_boolean(value):
    """
    Checks whether VALUE is a valid Python boolean.
    :param value:   The string to check.
    :return:        VALUE as a boolean
    """

    value = value.lower()
    if value in {'true', 'false'}:
        return True if value == 'true' else False
    elif int(value) in {0, 1}:
        return bool(int(value))
    raise ValueError(f"'{value}' is not a valid boolean.")


def validate_arrows(key):
    """
    Checks whether string KEY is an arrow key.
    :param key:     The key to check.
    :return:        KEY in lowercase if it is a valid arrow key.
    """

    if isinstance(key, str):
        key = key.lower()
        if key in ['up', 'down', 'left', 'right']:
            return key
    raise ValueError(f"'{key}' is not a valid arrow key.")


def validate_horizontal_arrows(key):
    """
    Checks whether string KEY is either a left or right arrow key.
    :param key:     The key to check.
    :return:        KEY in lowercase if it is a valid horizontal arrow key.
    """

    if isinstance(key, str):
        key = key.lower()
        if key in ['left', 'right']:
            return key
    raise ValueError(f"'{key}' is not a valid horizontal arrow key.")


def validate_tolerance(value):
    """
    Checks whether VALUE is one number, or two such as '0.1x0.05': sideways, then up and down.
    :param value:   The string to check.
    :return:        VALUE as a float, or as a tuple of two floats.
    """

    numbers = [float(n) for n in str(value).lower().split('x')]
    if len(numbers) > 2:
        raise ValueError(f"'{value}' is not a valid tolerance.")
    return numbers[0] if len(numbers) == 1 else tuple(numbers)


#########################
#       Settings        #
#########################
# A dictionary that maps each setting to its validator function
SETTING_VALIDATORS = {
    'move_tolerance': validate_tolerance,
    'adjust_tolerance': float,
    'record_layout': validate_boolean,
    'buff_cooldown': validate_nonnegative_int
}


def reset():
    """Resets all settings to their default values."""

    global move_tolerance, adjust_tolerance, record_layout, buff_cooldown
    move_tolerance = 0.1
    adjust_tolerance = 0.01
    record_layout = False
    buff_cooldown = 180


def move_reach():
    """
    Returns how far the player may be from the destination when moving towards a Point.
    :return:    The allowed horizontal and vertical error: half the rectangle's width and height.
    """

    if isinstance(move_tolerance, tuple):
        return move_tolerance
    return move_tolerance, move_tolerance


# The allowed error from the destination when moving towards a Point: one number for all sides,
# or a tuple of the error sideways and the error up or down
move_tolerance = 0.1

# The allowed error from a specific location while adjusting to that location
adjust_tolerance = 0.01

# Whether the bot should save new player positions to the current layout
record_layout = False

# The amount of time (in seconds) to wait between each call to the 'buff' command
buff_cooldown = 180

reset()
