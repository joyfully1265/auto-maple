"""Shows the newest lines of the log (--debug): what the bot decides, presses and sees."""

import tkinter as tk
from src.common import log
from src.gui.interfaces import LabelFrame, Tab


class Log(Tab):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, 'Log', **kwargs)

        for name in (log.DECISIONS, log.KEYS, log.MOBS, log.TIMERS):
            Lines(self, name).pack(side=tk.TOP, expand=True, fill='both', padx=5, pady=5)


class Lines(LabelFrame):
    """The lines of the part NAME. Follows the newest one, unless the user scrolls up or selects."""

    INTERVAL = 250      # Milliseconds between two updates, which only happen while this is visible

    def __init__(self, parent, name, **kwargs):
        super().__init__(parent, name, **kwargs)

        self.name = name
        self.count = 0          # How many lines the log had at the last update
        scroll = tk.Scrollbar(self)
        scroll.pack(side=tk.RIGHT, fill='y')
        self.text = tk.Text(self, width=80, height=5 if name == log.TIMERS else 11, wrap=tk.WORD,
                            font=('Consolas', 9), state=tk.DISABLED, takefocus=False,
                            yscrollcommand=scroll.set)
        self.text.pack(side=tk.LEFT, expand=True, fill='both')
        self.text.tag_configure('line', lmargin2=20)    # Where a wrapped line goes on
        scroll.config(command=self.text.yview)
        self._update()

    def _update(self):
        if self.winfo_viewable():
            lines, self.count = log.lines(self.name, self.count)
            if lines:
                self._append(lines)
        self.after(self.INTERVAL, self._update)

    def _append(self, lines):
        follow = self.text.yview()[1] >= 1 and not self.text.tag_ranges(tk.SEL)
        self.text.config(state=tk.NORMAL)
        self.text.insert(tk.END, ''.join(line + '\n' for line in lines), 'line')
        extra = int(self.text.index('end-1c').split('.')[0]) - 1 - log.TAB_SIZES[self.name]
        if extra > 0:
            self.text.delete('1.0', f'{extra + 1}.0')
        self.text.config(state=tk.DISABLED)
        if follow:
            self.text.see(tk.END)
