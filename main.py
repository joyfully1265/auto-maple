"""The central program that ties all the modules together."""

import argparse
import time
from src.common import log
from src.modules.bot import Bot
from src.modules.capture import Capture
from src.modules.notifier import Notifier
from src.modules.listener import Listener
from src.modules.gui import GUI


parser = argparse.ArgumentParser()
parser.add_argument('--debug', action='store_true',
                    help='Show what the bot decides, presses and sees in the console and in the '
                         'Log tab, and save it to automaple.log in the debug folder, with the long '
                         'timers in timers.log')
args = parser.parse_args()

if args.debug:
    log.start()

bot = Bot()
capture = Capture()
notifier = Notifier()
listener = Listener()

bot.start()
while not bot.ready:
    time.sleep(0.01)

capture.start()
while not capture.ready:
    time.sleep(0.01)

notifier.start()
while not notifier.ready:
    time.sleep(0.01)

listener.start()
while not listener.ready:
    time.sleep(0.01)

print('[~] Successfully initialized Auto Maple')

gui = GUI()
gui.start()
