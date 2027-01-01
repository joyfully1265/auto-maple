<h1 align="center">
  Auto Maple
</h1>

The original README can be found at https://github.com/tanjeffreyz/auto-maple/blob/main/README.md.

The work on the fork was inspired by the following goals:

1. How to solve rune and follow-figure*?
2. How to automate Quanah world features?

*note naming to avoid certain llm checks

While most of the work are improvements to the original work, significant independently developed features such at these will be found in separate repos.
- The solutions to #1
- QW boss rushing and infinite dungeon
- Mob detection
- Extract using a set solver

This project was unabashedly vibe-coded -- for better or worse.

<h2 align="center">
  Changes
</h2>

### Installation

Follow the original README, with two commands changed:

| Original | Now |
|---|---|
| `python -m pip install -r requirements.txt` | `python -m pip install .` |
| `python setup.py` | `python make_shortcut.py` |

### Routines

- **Nested routines:** a routine can run other routines, or pick one at random by weight.
- **Timers:** a point or an inner routine can run again every few seconds or minutes, or repeat for a set time.
- **Commands without a point:** commands such as `Wait` and `Buff` run wherever the player is.

### GUI

GUI should be self-explained. In summary:
- Replace menus with tabs and buttons where possible
- Logs for debug
- Improved the routine editor to represent a tree. Also some usability improvements.
- More options. Less clicking.

### Bot

- Various improvements to player detection and pathfinding.
- Option to detect mobs and attack those in range, so a routine only has to move the character (depends on `mob_detector`).

### Quanah
- Goes back into the chosen map when its time is over
- Extract equipment (depends on `qwinventory`)

### Options

Add these to the run command. Options generally need a package installed first, for example `python -m pip install ".[d3dshot]"`.

| Option | What it does | Package |
|---|---|---|
| `--rune 0` | Skips runes | |
| `--rune 1` | Solves runes with the TensorFlow model (default) | |
| `--rune 2` | Solves runes with OpenCV | `rune-solver` |
| `--follow-figure` | Solves follow figures on the GPU, or on the CPU with `--follow-figure cpu` | `follow-figure` |
| `--2pc` | Sends keys and mouse input through a second PC` | `usbloopback` |
| `--d3dshot` | Captures the screen with d3dshot, at the rate set with `--fps` | `d3dshot` |
| `--dry-run` | Prints keys and mouse input instead of sending them | |
| `--debug` | Shows what the bot decides, presses and sees, and saves it to the `debug` folder | |
