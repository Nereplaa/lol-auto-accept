import threading
import tkinter as tk
from tkinter.scrolledtext import ScrolledText

import lcu
from config import save_config

COLORS = {
    "bg": "#0d1117",
    "bg_secondary": "#161b22",
    "bg_card": "#1c2128",
    "accent": "#c89b3c",
    "accent_hover": "#f0c04e",
    "danger": "#c0392b",
    "success": "#27ae60",
    "text": "#e6edf3",
    "text_muted": "#8b949e",
    "border": "#30363d",
}


class MainTab:
    def __init__(self, notebook, app):
        self.app = app
        self.frame = tk.Frame(notebook, bg=COLORS["bg"])
        self.match_count = 0
        self._running = False
        self._build_ui()

    def _build_ui(self):
        # Sol: log alanı
        left = tk.Frame(self.frame, bg=COLORS["bg"])
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(12, 6), pady=12)

        tk.Label(
            left,
            text="Log Ekranı",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=("Segoe UI", 9),
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 4))

        self.log_box = ScrolledText(
            left,
            state=tk.DISABLED,
            wrap=tk.WORD,
            font=("Courier New", 9),
            bg=COLORS["bg_secondary"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief=tk.FLAT,
            bd=0,
            selectbackground=COLORS["accent"],
        )
        self.log_box.pack(fill=tk.BOTH, expand=True)

        # Sağ: kontrol paneli
        right = tk.Frame(self.frame, bg=COLORS["bg_card"], width=190)
        right.pack(side=tk.RIGHT, fill=tk.Y, padx=(6, 12), pady=12)
        right.pack_propagate(False)

        tk.Label(
            right,
            text="KONTROL",
            bg=COLORS["bg_card"],
            fg=COLORS["accent"],
            font=("Segoe UI", 10, "bold"),
        ).pack(pady=(16, 8))

        self.toggle_btn = tk.Button(
            right,
            text="Başlat",
            bg=COLORS["success"],
            fg=COLORS["text"],
            activebackground="#2ecc71",
            activeforeground=COLORS["text"],
            font=("Segoe UI", 13, "bold"),
            relief=tk.FLAT,
            width=12,
            height=3,
            cursor="hand2",
            command=self._toggle,
        )
        self.toggle_btn.pack(pady=(0, 6))

        self.status_label = tk.Label(
            right,
            text="Durum: Durduruldu",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=("Segoe UI", 9),
            wraplength=160,
        )
        self.status_label.pack(pady=(0, 10))

        self._sep(right)

        tk.Label(
            right,
            text="Kabul Gecikmesi (sn)",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=("Segoe UI", 8),
        ).pack()

        self.delay_scale = tk.Scale(
            right,
            from_=0,
            to=10,
            orient=tk.HORIZONTAL,
            variable=self.app.delay_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            highlightthickness=0,
            troughcolor=COLORS["bg_secondary"],
            activebackground=COLORS["accent"],
            length=160,
            tickinterval=5,
        )
        self.delay_scale.pack(pady=(0, 10))

        self._sep(right)

        self.topmost_var = tk.BooleanVar(value=self.app.config.get("topmost", False))
        tk.Checkbutton(
            right,
            text="Her Zaman Üstte",
            variable=self.topmost_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            activebackground=COLORS["bg_card"],
            activeforeground=COLORS["text"],
            selectcolor=COLORS["bg_secondary"],
            font=("Segoe UI", 9),
            cursor="hand2",
            command=self._toggle_topmost,
        ).pack(pady=(8, 4))

        self._sep(right)

        self.auto_ban_var = tk.BooleanVar(
            value=self.app.config.get("auto_ban_enabled", True)
        )
        tk.Checkbutton(
            right,
            text="Otomatik Ban",
            variable=self.auto_ban_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            activebackground=COLORS["bg_card"],
            activeforeground=COLORS["text"],
            selectcolor=COLORS["bg_secondary"],
            font=("Segoe UI", 9),
            cursor="hand2",
            command=lambda: self._save_checkbox("auto_ban_enabled", self.auto_ban_var),
        ).pack(pady=(8, 2))

        self.auto_pick_var = tk.BooleanVar(
            value=self.app.config.get("auto_pick_enabled", True)
        )
        tk.Checkbutton(
            right,
            text="Otomatik Pick",
            variable=self.auto_pick_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            activebackground=COLORS["bg_card"],
            activeforeground=COLORS["text"],
            selectcolor=COLORS["bg_secondary"],
            font=("Segoe UI", 9),
            cursor="hand2",
            command=lambda: self._save_checkbox("auto_pick_enabled", self.auto_pick_var),
        ).pack(pady=(2, 4))

        self._sep(right)

        self.smart_ban_var = tk.BooleanVar(
            value=self.app.config.get("smart_ban_enabled", True)
        )
        tk.Checkbutton(
            right,
            text="Akıllı Ban",
            variable=self.smart_ban_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            activebackground=COLORS["bg_card"],
            activeforeground=COLORS["text"],
            selectcolor=COLORS["bg_secondary"],
            font=("Segoe UI", 9),
            cursor="hand2",
            command=lambda: self._save_checkbox("smart_ban_enabled", self.smart_ban_var),
        ).pack(pady=(8, 4))

        tk.Label(
            right,
            text="Ban Gecikmesi (sn)",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=("Segoe UI", 8),
        ).pack()

        self.ban_delay_var = tk.IntVar(value=self.app.config.get("ban_delay_seconds", 5))
        tk.Scale(
            right,
            from_=3,
            to=15,
            orient=tk.HORIZONTAL,
            variable=self.ban_delay_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            highlightthickness=0,
            troughcolor=COLORS["bg_secondary"],
            activebackground=COLORS["accent"],
            length=160,
            tickinterval=6,
            command=lambda _: self._save_ban_delay(),
        ).pack(pady=(0, 4))

        tk.Label(
            right,
            text="Pick Gecikmesi (sn)",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=("Segoe UI", 8),
        ).pack()

        self.pick_delay_var = tk.IntVar(value=self.app.config.get("pick_delay_seconds", 2))
        tk.Scale(
            right,
            from_=0,
            to=10,
            orient=tk.HORIZONTAL,
            variable=self.pick_delay_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            highlightthickness=0,
            troughcolor=COLORS["bg_secondary"],
            activebackground=COLORS["accent"],
            length=160,
            tickinterval=5,
            command=lambda _: self._save_pick_delay(),
        ).pack(pady=(0, 8))

        self.counter_label = tk.Label(
            right,
            text="Kabul Edilen Maç: 0",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=("Segoe UI", 9),
            wraplength=160,
        )
        self.counter_label.pack(side=tk.BOTTOM, pady=(0, 14))

    def _sep(self, parent):
        tk.Frame(parent, bg=COLORS["border"], height=1).pack(
            fill=tk.X, padx=8, pady=4
        )

    def _toggle(self):
        if self._running:
            self._stop()
        else:
            self._start()

    def _start(self):
        lcu._loop_id += 1
        lcu.stop_event.clear()
        self._running = True
        self.toggle_btn.config(text="Durdur", bg=COLORS["danger"])
        self.status_label.config(text="Durum: Çalışıyor", fg=COLORS["success"])
        threading.Thread(target=lcu.run_asyncio_loop, daemon=True).start()

    def _stop(self):
        lcu.stop_event.set()
        self._running = False
        self.toggle_btn.config(text="Başlat", bg=COLORS["success"])
        self.status_label.config(text="Durum: Durduruldu", fg=COLORS["text_muted"])

    def _toggle_topmost(self):
        val = self.topmost_var.get()
        self.app.root.attributes("-topmost", val)
        self.app.config["topmost"] = val
        save_config(self.app.config)

    def _save_checkbox(self, key: str, var: tk.BooleanVar):
        self.app.config[key] = var.get()
        save_config(self.app.config)

    def _save_ban_delay(self):
        self.app.config["ban_delay_seconds"] = self.ban_delay_var.get()
        save_config(self.app.config)

    def _save_pick_delay(self):
        self.app.config["pick_delay_seconds"] = self.pick_delay_var.get()
        save_config(self.app.config)

    def append_log(self, msg: str):
        self.log_box.config(state=tk.NORMAL)
        self.log_box.insert(tk.END, msg + "\n")
        self.log_box.see(tk.END)
        self.log_box.config(state=tk.DISABLED)

    def increment_counter(self):
        self.match_count += 1
        self.counter_label.config(text=f"Kabul Edilen Maç: {self.match_count}")
