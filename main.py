import asyncio
import base64
import json
import queue
import ssl
import threading
import tkinter as tk
import warnings
import winsound
from tkinter.scrolledtext import ScrolledText

import psutil
import requests
import websockets
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
warnings.filterwarnings("ignore")

LOL_PROCESS_NAME = "LeagueClientUx.exe"
LOCKFILE_FALLBACK = r"C:\Riot Games\League of Legends\lockfile"

# Ana thread ile asyncio thread arasındaki log mesajı kuyruğu
log_queue = queue.Queue()

# Maç sayacı güncellemesi için ayrı kuyruk (thread-safe)
counter_queue = queue.Queue()

# Sistemi durdurmak için event (thread-safe set edilir)
stop_event = threading.Event()

# GUI referansı — delay slider değerini okumak için
_app = None


# ---------------------------------------------------------------------------
# Yardımcı fonksiyonlar
# ---------------------------------------------------------------------------

def log(msg):
    log_queue.put(msg)


def find_lol_process():
    for proc in psutil.process_iter(["name", "exe"]):
        try:
            if proc.info["name"] == LOL_PROCESS_NAME:
                return proc
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return None


def get_lockfile_path(proc):
    try:
        return proc.exe().replace(LOL_PROCESS_NAME, "") + "lockfile"
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return LOCKFILE_FALLBACK


def read_lockfile(path):
    try:
        with open(path, "r") as f:
            parts = f.read().strip().split(":")
        return parts[2], parts[3]  # port, password
    except Exception as e:
        log(f"[HATA] Lockfile okunamadı: {e}")
        return None, None


def make_auth_header(password):
    creds = base64.b64encode(f"riot:{password}".encode()).decode()
    return {"Authorization": f"Basic {creds}"}


def accept_match(port, password):
    url = f"https://127.0.0.1:{port}/lol-matchmaking/v1/ready-check/accept"
    try:
        r = requests.post(url, headers=make_auth_header(password), json={}, verify=False)
        if r.status_code in (200, 204):
            log("[BAŞARILI] Maç kabul edildi!")
            counter_queue.put(1)  # sayacı artır
        else:
            log(f"[UYARI] Accept isteği: HTTP {r.status_code}")
    except Exception as e:
        log(f"[HATA] Maç kabul hatası: {e}")


# ---------------------------------------------------------------------------
# Asyncio döngüsü
# ---------------------------------------------------------------------------

async def listen_for_match(port, password):
    auth = base64.b64encode(f"riot:{password}".encode()).decode()
    wss_uri = f"wss://127.0.0.1:{port}/"

    ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE

    log(f"[BAĞLANTI] WebSocket bağlanılıyor: {wss_uri}")
    try:
        async with websockets.connect(
            wss_uri,
            additional_headers={"Authorization": f"Basic {auth}"},
            ssl=ssl_ctx,
            ping_interval=20,
            ping_timeout=20,
            max_size=None,  # "Message Too Big" (1009) hatasını engelle
        ) as ws:
            log("[BAĞLANDI] LCU bağlantısı kuruldu. Maç bekleniyor...")
            # Tüm JSON API eventlerine abone ol (spesifik abonelik bazen çalışmıyor)
            await ws.send(json.dumps([5, "OnJsonApiEvent"]))

            # Spam döngüsünü engellemek için kabul işlemi flag'i
            is_accepting = False

            while not stop_event.is_set():
                try:
                    message = await asyncio.wait_for(ws.recv(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue

                try:
                    data = json.loads(message)
                    if not isinstance(data, list) or len(data) < 3:
                        continue

                    event_data = data[2]
                    uri = event_data.get("uri", "")

                    if uri != "/lol-matchmaking/v1/ready-check":
                        continue

                    state = event_data.get("data", {}).get("state", "")
                    log(f"[BİLGİ] Ready-Check durumu: {state}")

                    if state == "InProgress" and not is_accepting:
                        is_accepting = True
                        delay = _app.delay_var.get() if _app else 5

                        # Sesli bildirim (Windows uyarı sesi)
                        winsound.MessageBeep(winsound.MB_ICONASTERISK)

                        log(f"[MAÇ BULUNDU] {delay} saniye içinde kabul edilecek...")
                        await asyncio.sleep(delay)

                        if not stop_event.is_set():
                            accept_match(port, password)

                    elif state != "InProgress":
                        # Ready-check bitti veya iptal edildi, kilidi sıfırla
                        if is_accepting:
                            log("[BİLGİ] Ready-check sona erdi, kilit sıfırlandı.")
                        is_accepting = False

                except (json.JSONDecodeError, AttributeError, KeyError):
                    continue

    except (websockets.exceptions.ConnectionClosed, ConnectionRefusedError, OSError) as e:
        log(f"[BAĞLANTI KESİLDİ] {e}")


async def main_loop():
    log("[BAŞLATILDI] LoL Auto-Accept çalışıyor...")
    while not stop_event.is_set():
        log("[BEKLİYOR] League of Legends istemcisi aranıyor...")
        while not stop_event.is_set():
            proc = find_lol_process()
            if proc:
                await asyncio.sleep(2)
                port, password = read_lockfile(get_lockfile_path(proc))
                if port and password:
                    log(f"[HAZIR] İstemci bulundu. Port: {port}")
                    break
            await asyncio.sleep(3)

        if stop_event.is_set():
            break

        await listen_for_match(port, password)

        if not stop_event.is_set():
            log("[YENİDEN BAŞLATILIYOR] 5 saniye bekleniyor...\n")
            await asyncio.sleep(5)

    log("[DURDURULDU] Sistem durduruldu.")


def run_asyncio_loop():
    asyncio.run(main_loop())


# ---------------------------------------------------------------------------
# Tkinter GUI
# ---------------------------------------------------------------------------

class App:
    def __init__(self, root):
        self.root = root
        self.root.title("LoL Auto-Accept")
        self.root.geometry("800x500")
        self.root.resizable(False, False)
        self.root.configure(bg="SystemButtonFace")

        self.match_count = 0
        self.delay_var = tk.IntVar(value=5)
        self.topmost_var = tk.BooleanVar(value=False)

        self._build_ui()
        self._worker_thread = None
        self._running = False

        self.root.after(100, self._poll_queues)

    def _build_ui(self):
        # Sol: log alanı
        left = tk.Frame(self.root, bg="SystemButtonFace")
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(10, 5), pady=10)

        tk.Label(left, text="Log Ekranı", bg="SystemButtonFace", anchor="w").pack(fill=tk.X)

        self.log_box = ScrolledText(
            left,
            state=tk.DISABLED,
            wrap=tk.WORD,
            font=("Courier New", 9),
            bg="#f0f0f0",
            relief=tk.SUNKEN,
            bd=2,
        )
        self.log_box.pack(fill=tk.BOTH, expand=True)

        # Sağ: kontrol paneli
        right = tk.Frame(self.root, bg="SystemButtonFace", width=170)
        right.pack(side=tk.RIGHT, fill=tk.Y, padx=(5, 10), pady=10)
        right.pack_propagate(False)

        tk.Label(right, text="Kontrol", bg="SystemButtonFace", font=("Arial", 10, "bold")).pack(pady=(10, 5))

        # Başlat / Durdur butonu
        self.toggle_btn = tk.Button(
            right,
            text="Başlat",
            bg="#4CAF50",
            fg="white",
            font=("Arial", 13, "bold"),
            relief=tk.RAISED,
            bd=3,
            width=12,
            height=3,
            command=self._toggle,
        )
        self.toggle_btn.pack(pady=(5, 5))

        # Durum etiketi
        self.status_label = tk.Label(
            right,
            text="Durum: Durduruldu",
            bg="SystemButtonFace",
            font=("Arial", 9),
            wraplength=150,
        )
        self.status_label.pack(pady=(0, 10))

        # Ayırıcı çizgi
        tk.Frame(right, bg="gray", height=1).pack(fill=tk.X, padx=5, pady=5)

        # Gecikmeli kabul kaydırıcısı
        tk.Label(right, text="Kabul Gecikmesi (sn)", bg="SystemButtonFace", font=("Arial", 8)).pack()

        self.delay_scale = tk.Scale(
            right,
            from_=0,
            to=10,
            orient=tk.HORIZONTAL,
            variable=self.delay_var,
            bg="SystemButtonFace",
            length=140,
            tickinterval=5,
        )
        self.delay_scale.pack(pady=(0, 10))

        # Ayırıcı çizgi
        tk.Frame(right, bg="gray", height=1).pack(fill=tk.X, padx=5, pady=5)

        # Her zaman üstte checkbox
        self.topmost_cb = tk.Checkbutton(
            right,
            text="Her Zaman Üstte",
            variable=self.topmost_var,
            bg="SystemButtonFace",
            font=("Arial", 9),
            command=self._toggle_topmost,
        )
        self.topmost_cb.pack(pady=(5, 5))

        # Maç sayacı (sağ alt)
        self.counter_label = tk.Label(
            right,
            text="Kabul Edilen Maç: 0",
            bg="SystemButtonFace",
            font=("Arial", 9),
            wraplength=150,
        )
        self.counter_label.pack(side=tk.BOTTOM, pady=(0, 10))

    def _toggle(self):
        if self._running:
            self._stop()
        else:
            self._start()

    def _start(self):
        stop_event.clear()
        self._running = True
        self.toggle_btn.config(text="Durdur", bg="#f44336")
        self.status_label.config(text="Durum: Çalışıyor")
        self._worker_thread = threading.Thread(target=run_asyncio_loop, daemon=True)
        self._worker_thread.start()

    def _stop(self):
        stop_event.set()
        self._running = False
        self.toggle_btn.config(text="Başlat", bg="#4CAF50")
        self.status_label.config(text="Durum: Durduruldu")

    def _toggle_topmost(self):
        self.root.attributes("-topmost", self.topmost_var.get())

    def _poll_queues(self):
        # Log kuyruğunu işle
        while not log_queue.empty():
            msg = log_queue.get_nowait()
            self.log_box.config(state=tk.NORMAL)
            self.log_box.insert(tk.END, msg + "\n")
            self.log_box.see(tk.END)
            self.log_box.config(state=tk.DISABLED)

        # Sayaç kuyruğunu işle
        while not counter_queue.empty():
            counter_queue.get_nowait()
            self.match_count += 1
            self.counter_label.config(text=f"Kabul Edilen Maç: {self.match_count}")

        self.root.after(100, self._poll_queues)


# ---------------------------------------------------------------------------
# Giriş noktası
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    root = tk.Tk()
    _app = App(root)
    root.mainloop()
