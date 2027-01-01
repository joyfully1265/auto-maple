"""Routine and command book actions, used by the buttons in the View and Settings tabs."""

import os
from src.common import config, utils
from tkinter.filedialog import askopenfilename, asksaveasfilename
from tkinter.messagebox import askyesno


@utils.run_if_disabled('\n[!] Cannot create a new routine while Auto Maple is enabled')
def new_routine():
    if config.routine.dirty:
        if not askyesno(title='New Routine',
                        message='The current routine has unsaved changes. '
                                'Would you like to proceed anyways?',
                        icon='warning'):
            return
    config.routine.clear()


@utils.run_if_disabled('\n[!] Cannot save routines while Auto Maple is enabled')
def save_routine():
    file_path = asksaveasfilename(initialdir=get_routines_dir(),
                                  title='Save routine',
                                  filetypes=[('*.csv', '*.csv')],
                                  defaultextension='*.csv')
    if file_path:
        config.routine.save(file_path)


@utils.run_if_disabled('\n[!] Cannot load routines while Auto Maple is enabled')
def load_routine():
    if config.routine.dirty:
        if not askyesno(title='Load Routine',
                        message='The current routine has unsaved changes. '
                                'Would you like to proceed anyways?',
                        icon='warning'):
            return
    file_path = askopenfilename(initialdir=get_routines_dir(),
                                title='Select a routine',
                                filetypes=[('*.csv', '*.csv')])
    if file_path:
        config.routine.load(file_path)


@utils.run_if_disabled('\n[!] Cannot load command books while Auto Maple is enabled')
def load_commands():
    if config.routine.dirty:
        if not askyesno(title='Load Command Book',
                        message='Loading a new command book will discard the current routine, '
                                'which has unsaved changes. Would you like to proceed anyways?',
                        icon='warning'):
            return
    file_path = askopenfilename(initialdir=os.path.join(config.RESOURCES_DIR, 'command_books'),
                                title='Select a command book',
                                filetypes=[('*.py', '*.py')])
    if file_path:
        config.bot.load_commands(file_path)


def get_routines_dir():
    target = os.path.join(config.RESOURCES_DIR, 'routines', config.bot.command_book.name)
    if not os.path.exists(target):
        os.makedirs(target)
    return target
