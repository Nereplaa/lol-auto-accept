import threading
import tkinter as tk
from tkinter import ttk

import lcu
from champion_data import load_champion_data
from config import load_config, save_config
from gui_champ_tab import ChampTab
from gui_main_tab import COLORS, MainTab

try:
    from ctypes import windll
    windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("LoL Auto-Accept")
        self.root.geometry("920x600")
        self.root.resizable(False, False)
        self.root.configure(bg=COLORS["bg"])

        self.config = load_config()
        self.champions: list = []
        self.delay_var = tk.IntVar(value=self.config.get("delay", 5))

        lcu._app = self

        self._apply_theme()

        self.notebook = ttk.Notebook(root, style="Dark.TNotebook")
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=0, pady=0)

        self.main_tab = MainTab(self.notebook, self)
        self.champ_tab = ChampTab(self.notebook, self)

        self.notebook.add(self.main_tab.frame, text="  🏠 Ana Ekran  ")
        self.notebook.add(self.champ_tab.frame, text="  ⚔️ Şampiyon Seçimi  ")

        if self.config.get("topmost", False):
            self.root.attributes("-topmost", True)

        # Save delay changes
        self.delay_var.trace_add("write", self._on_delay_change)

        threading.Thread(target=self._load_champions, daemon=True).start()
        self.root.after(100, self._poll_queues)

    def _apply_theme(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Dark.TNotebook",
            background=COLORS["bg"],
            borderwidth=0,
            tabmargins=[0, 0, 0, 0],
        )
        style.configure(
            "Dark.TNotebook.Tab",
            background=COLORS["bg_secondary"],
            foreground=COLORS["text_muted"],
            padding=[14, 6],
            font=("Segoe UI", 10),
            borderwidth=0,
        )
        style.map(
            "Dark.TNotebook.Tab",
            background=[("selected", COLORS["bg_card"]), ("active", COLORS["bg_card"])],
            foreground=[("selected", COLORS["accent"]), ("active", COLORS["text"])],
        )
        style.configure(
            "TScrollbar",
            background=COLORS["bg_secondary"],
            troughcolor=COLORS["bg"],
            arrowcolor=COLORS["text_muted"],
            borderwidth=0,
        )

    def _on_delay_change(self, *_):
        self.config["delay"] = self.delay_var.get()
        save_config(self.config)

    def _load_champions(self):
        self.champions = load_champion_data()
        self.root.after(0, self.champ_tab.on_champions_loaded)

    def _poll_queues(self):
        while not lcu.log_queue.empty():
            msg = lcu.log_queue.get_nowait()
            self.main_tab.append_log(msg)

        while not lcu.counter_queue.empty():
            lcu.counter_queue.get_nowait()
            self.main_tab.increment_counter()

        self.root.after(100, self._poll_queues)


if __name__ == "__main__":
    root = tk.Tk()
    app = App(root)
    root.mainloop()
