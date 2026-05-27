import tkinter as tk
from tkinter import ttk

from champion_data import get_champion_icon, search_champions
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


class PriorityList:
    """Bir öncelik listesi widgeti (Pick veya Ban için)."""

    def __init__(self, parent, app, title: str):
        self.app = app
        self.items: list = []  # list of champion dicts
        self._icon_refs: list = []

        outer = tk.Frame(parent, bg=COLORS["bg_secondary"], bd=0)
        outer.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=6, pady=6)

        tk.Label(
            outer,
            text=title,
            bg=COLORS["bg_secondary"],
            fg=COLORS["accent"],
            font=("Segoe UI", 10, "bold"),
        ).pack(pady=(10, 6))

        list_container = tk.Frame(outer, bg=COLORS["bg_secondary"])
        list_container.pack(fill=tk.BOTH, expand=True, padx=6)

        # Scrollable list area
        self.canvas = tk.Canvas(
            list_container,
            bg=COLORS["bg_secondary"],
            highlightthickness=0,
            height=300,
        )
        sb = ttk.Scrollbar(
            list_container, orient="vertical", command=self.canvas.yview
        )
        self.inner = tk.Frame(self.canvas, bg=COLORS["bg_secondary"])
        self.inner.bind(
            "<Configure>",
            lambda e: self.canvas.configure(
                scrollregion=self.canvas.bbox("all")
            ),
        )
        self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=sb.set)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Mousewheel binding
        self.canvas.bind(
            "<MouseWheel>",
            lambda e: self.canvas.yview_scroll(-1 * (e.delta // 120), "units"),
        )

        btn_row = tk.Frame(outer, bg=COLORS["bg_secondary"])
        btn_row.pack(fill=tk.X, padx=6, pady=(6, 10))

        tk.Button(
            btn_row,
            text="+ Şampiyon Ekle",
            bg=COLORS["accent"],
            fg="#0d1117",
            activebackground=COLORS["accent_hover"],
            activeforeground="#0d1117",
            font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT,
            cursor="hand2",
            command=self._open_popup,
        ).pack(fill=tk.X)

        # Reference stored so popup knows which list to add to
        self._parent_window = parent.winfo_toplevel()

    def _open_popup(self):
        ChampionSelectPopup(self._parent_window, self.app, self._add_champion)

    def _add_champion(self, champ: dict):
        if any(c["key"] == champ["key"] for c in self.items):
            return
        self.items.append(champ)
        self._rebuild()

    def _rebuild(self):
        for w in self.inner.winfo_children():
            w.destroy()
        self._icon_refs.clear()

        for i, champ in enumerate(self.items):
            self._build_row(i, champ)

        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _build_row(self, idx: int, champ: dict):
        row = tk.Frame(
            self.inner, bg=COLORS["bg_card"], pady=3, cursor="arrow"
        )
        row.pack(fill=tk.X, padx=2, pady=2)

        # Hover effect
        row.bind("<Enter>", lambda e, r=row: r.config(bg="#252d38"))
        row.bind("<Leave>", lambda e, r=row: r.config(bg=COLORS["bg_card"]))

        tk.Label(
            row,
            text=f"{idx + 1}.",
            bg=COLORS["bg_card"],
            fg=COLORS["text_muted"],
            font=("Segoe UI", 9),
            width=3,
        ).pack(side=tk.LEFT, padx=(6, 2))

        icon = get_champion_icon(champ["id"], 32)
        if icon:
            self._icon_refs.append(icon)
            tk.Label(row, image=icon, bg=COLORS["bg_card"]).pack(
                side=tk.LEFT, padx=(0, 4)
            )
        else:
            tk.Label(
                row,
                text="[?]",
                bg=COLORS["bg_card"],
                fg=COLORS["text_muted"],
                width=4,
            ).pack(side=tk.LEFT, padx=(0, 4))

        tk.Label(
            row,
            text=champ["name"],
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            font=("Segoe UI", 9),
            anchor="w",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        for text, color, cmd in [
            ("↑", COLORS["text_muted"], lambda i=idx: self._move(i, -1)),
            ("↓", COLORS["text_muted"], lambda i=idx: self._move(i, 1)),
            ("✕", COLORS["danger"], lambda i=idx: self._remove(i)),
        ]:
            tk.Button(
                row,
                text=text,
                bg=COLORS["bg_card"],
                fg=color,
                activebackground=COLORS["bg_secondary"],
                activeforeground=color,
                relief=tk.FLAT,
                font=("Segoe UI", 9, "bold"),
                width=2,
                cursor="hand2",
                command=cmd,
            ).pack(side=tk.RIGHT, padx=2)

    def _move(self, idx: int, direction: int):
        new_idx = idx + direction
        if 0 <= new_idx < len(self.items):
            self.items[idx], self.items[new_idx] = (
                self.items[new_idx],
                self.items[idx],
            )
            self._rebuild()

    def _remove(self, idx: int):
        self.items.pop(idx)
        self._rebuild()

    def get_keys(self) -> list:
        return [c["key"] for c in self.items]

    def load_from_keys(self, keys: list, champions: list):
        champ_map = {c["key"]: c for c in champions}
        self.items = [champ_map[k] for k in keys if k in champ_map]
        self._rebuild()


class ChampTab:
    def __init__(self, notebook, app):
        self.app = app
        self.frame = tk.Frame(notebook, bg=COLORS["bg"])
        self._build_ui()

    def _build_ui(self):
        header = tk.Frame(self.frame, bg=COLORS["bg"])
        header.pack(fill=tk.X, padx=12, pady=(12, 4))

        tk.Label(
            header,
            text="ŞAMPİYON SEÇİMİ",
            bg=COLORS["bg"],
            fg=COLORS["accent"],
            font=("Segoe UI", 12, "bold"),
        ).pack(side=tk.LEFT)

        body = tk.Frame(self.frame, bg=COLORS["bg"])
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=4)

        self.pick_list = PriorityList(body, self.app, "PICK ÖNCELİK LİSTESİ")
        self.ban_list = PriorityList(body, self.app, "BAN ÖNCELİK LİSTESİ")

        footer = tk.Frame(self.frame, bg=COLORS["bg"])
        footer.pack(fill=tk.X, padx=12, pady=(4, 12))

        tk.Button(
            footer,
            text="💾  Kaydet",
            bg=COLORS["success"],
            fg=COLORS["text"],
            activebackground="#2ecc71",
            activeforeground=COLORS["text"],
            font=("Segoe UI", 10, "bold"),
            relief=tk.FLAT,
            width=16,
            height=2,
            cursor="hand2",
            command=self._save,
        ).pack()

    def _save(self):
        self.app.config["pick_priority"] = self.pick_list.get_keys()
        self.app.config["ban_priority"] = self.ban_list.get_keys()
        save_config(self.app.config)

    def on_champions_loaded(self):
        champions = self.app.champions
        self.pick_list.load_from_keys(
            self.app.config.get("pick_priority", []), champions
        )
        self.ban_list.load_from_keys(
            self.app.config.get("ban_priority", []), champions
        )


class ChampionSelectPopup(tk.Toplevel):
    def __init__(self, parent, app, on_select):
        super().__init__(parent)
        self.app = app
        self.on_select = on_select
        self._icon_refs: list = []

        self.title("Şampiyon Seç")
        self.geometry("620x520")
        self.configure(bg=COLORS["bg"])
        self.resizable(False, True)
        self.transient(parent)
        self.grab_set()

        self._build_ui()
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(50, self._search_entry.focus_set)
        if app.champions:
            self._build_grid(app.champions)
        else:
            self._show_loading()
            self.after(200, self._poll_champions)

    def _build_ui(self):
        search_frame = tk.Frame(self, bg=COLORS["bg_secondary"], pady=6)
        search_frame.pack(fill=tk.X, padx=10, pady=(10, 4))

        tk.Label(
            search_frame,
            text="🔍",
            bg=COLORS["bg_secondary"],
            fg=COLORS["text_muted"],
            font=("Segoe UI", 11),
        ).pack(side=tk.LEFT, padx=(8, 4))

        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", self._on_search)

        self._search_entry = tk.Entry(
            search_frame,
            textvariable=self.search_var,
            bg=COLORS["bg_card"],
            fg=COLORS["text"],
            insertbackground=COLORS["text"],
            relief=tk.FLAT,
            font=("Segoe UI", 10),
            bd=4,
        )
        self._search_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))

        container = tk.Frame(self, bg=COLORS["bg"])
        container.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

        self.canvas = tk.Canvas(container, bg=COLORS["bg"], highlightthickness=0)
        sb = ttk.Scrollbar(container, orient="vertical", command=self.canvas.yview)
        self.grid_frame = tk.Frame(self.canvas, bg=COLORS["bg"])
        self.grid_frame.bind(
            "<Configure>",
            lambda e: self.canvas.configure(
                scrollregion=self.canvas.bbox("all")
            ),
        )
        self._window_id = self.canvas.create_window(
            (0, 0), window=self.grid_frame, anchor="nw"
        )
        self.canvas.configure(yscrollcommand=sb.set)
        # Keep grid_frame width in sync with canvas so grid fills the full width
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfig(self._window_id, width=e.width),
        )
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.canvas.bind(
            "<MouseWheel>",
            lambda e: self.canvas.yview_scroll(-1 * (e.delta // 120), "units"),
        )

    def _show_loading(self):
        for w in self.grid_frame.winfo_children():
            w.destroy()
        tk.Label(
            self.grid_frame,
            text="Şampiyon verisi yükleniyor...",
            bg=COLORS["bg"],
            fg=COLORS["text_muted"],
            font=("Segoe UI", 10),
        ).grid(row=0, column=0, padx=20, pady=40)
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _poll_champions(self):
        if not self.winfo_exists():
            return
        if self.app.champions:
            self._build_grid(self.app.champions)
        else:
            self.after(200, self._poll_champions)

    def _on_search(self, *_):
        query = self.search_var.get()
        filtered = search_champions(query, self.app.champions)
        self._build_grid(filtered)

    def _build_grid(self, champions: list):
        for w in self.grid_frame.winfo_children():
            w.destroy()
        self._icon_refs.clear()

        cols = 5
        # Equal-weight columns so the grid fills the full frame width
        for c in range(cols):
            self.grid_frame.columnconfigure(c, weight=1, uniform="champ_col")

        for i, champ in enumerate(champions):
            row, col = divmod(i, cols)
            icon = get_champion_icon(champ["id"], 48)

            cell = tk.Frame(self.grid_frame, bg=COLORS["bg_card"], padx=4, pady=4)
            # sticky="ew" makes each cell expand to fill its column
            cell.grid(row=row, column=col, padx=3, pady=3, sticky="ew")

            btn_kwargs = dict(
                bg=COLORS["bg_card"],
                fg=COLORS["text"],
                activebackground=COLORS["bg_secondary"],
                activeforeground=COLORS["accent"],
                relief=tk.FLAT,
                cursor="hand2",
                font=("Segoe UI", 7),
                command=lambda c=champ: self._select(c),
                wraplength=80,
            )
            if icon:
                self._icon_refs.append(icon)
                btn = tk.Button(cell, image=icon, text=champ["name"],
                                compound=tk.TOP, **btn_kwargs)
            else:
                btn = tk.Button(cell, text=champ["name"],
                                height=4, **btn_kwargs)

            # fill=tk.BOTH so button stretches to fill the cell
            btn.pack(fill=tk.BOTH, expand=True)

        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _select(self, champ: dict):
        self.on_select(champ)
        self.destroy()
