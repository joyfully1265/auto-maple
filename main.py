"""The central program that ties all the modules together."""

import argparse
import time
from src.common import config, log, vkeys
from src.modules.bot import Bot
from src.modules.capture import Capture
from src.modules.monsters import Monsters
from src.modules.notifier import Notifier
from src.modules.listener import Listener
from src.modules.gui import GUI


parser = argparse.ArgumentParser()
parser.add_argument('--d3dshot', action='store_true',
                    help='Capture the screen with d3dshot instead of mss')
parser.add_argument('--fps', type=int, default=Capture.MAX_FPS, metavar='FPS',
                    help='With --d3dshot: capture at FPS (default: %(default)s), at '
                         f'{Capture.MAX_FPS} while solving a rune or while a follow figure is on '
                         f'screen, and at {Capture.IDLE_FPS} while the bot is off')
parser.add_argument('--2pc', dest='two_pc', action='store_true',
                    help="Send keyboard and mouse input through usb_loopback (two PC's)")
parser.add_argument('--hid-host', default=vkeys.HOST,
                    help='usb_loopback HID server address for --2pc (default: %(default)s)')
parser.add_argument('--hid-port', type=int, default=vkeys.PORT,
                    help='usb_loopback HID server port for --2pc (default: %(default)s)')
parser.add_argument('--dry-run', action='store_true',
                    help='Print input instead of sending it')
parser.add_argument('--debug', action='store_true',
                    help='Show what the bot decides, presses and sees in the console and in the '
                         'Log tab, and save it to automaple.log in the debug folder, with the long '
                         'timers in timers.log')
parser.add_argument('--hooks', action='store_true',
                    help='Let a test program that runs the bot see its commands, keys and '
                         'routine steps')
parser.add_argument('--rune', type=int, choices=(0, 1, 2), default=1,
                    help='0: skip runes, 1: solve them with the TensorFlow model (default), '
                         '2: solve them with the rune_solver package')
parser.add_argument('--follow-figure', nargs='?', const='gpu', choices=('gpu', 'cpu'),
                    help='Solve follow figures with the follow_figure package while repeating the last '
                         'commands, then continue the routine, or play an alert if that fails. '
                         'Detects on the GPU (default) or the CPU')
args = parser.parse_args()

if args.debug:
    log.start()

if args.dry_run:
    if args.two_pc:
        raise ValueError('Cannot use --2pc with --dry-run')
    vkeys.set_backend(vkeys.DryRunBackend(verbose=True))
elif args.two_pc:
    vkeys.use_socket(args.hid_host, args.hid_port)

config.rune = args.rune
config.hooks = args.hooks
config.follow_figure = args.follow_figure

bot = Bot()
capture = Capture(use_d3dshot=args.d3dshot, fps=args.fps)
monsters = Monsters()
notifier = Notifier()
listener = Listener()

bot.start()
while not bot.ready:
    time.sleep(0.01)

capture.start()
while not capture.ready:
    time.sleep(0.01)

monsters.start()

notifier.start()
while not notifier.ready:
    time.sleep(0.01)

listener.start()
while not listener.ready:
    time.sleep(0.01)

print('[~] Successfully initialized Auto Maple')

gui = GUI()
gui.start()
