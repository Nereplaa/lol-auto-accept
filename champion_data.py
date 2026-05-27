import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import requests
from PIL import Image, ImageTk

CACHE_PATH = "champion_cache.json"
ICONS_DIR = "champion_icons"

_icon_cache: dict = {}
_icon_lock = threading.Lock()


def _get_latest_version() -> str:
    r = requests.get(
        "https://ddragon.leagueoflegends.com/api/versions.json", timeout=10
    )
    r.raise_for_status()
    return r.json()[0]


def _fetch_champions(version: str) -> list:
    for locale in ("tr_TR", "en_US"):
        try:
            url = (
                f"https://ddragon.leagueoflegends.com/cdn/"
                f"{version}/data/{locale}/champion.json"
            )
            r = requests.get(url, timeout=15)
            r.raise_for_status()
            data = r.json()["data"]
            champions = [
                {"id": c["id"], "key": int(c["key"]), "name": c["name"]}
                for c in data.values()
            ]
            champions.sort(key=lambda c: c["name"])
            return champions
        except Exception:
            continue
    return []


def _download_icon_file(champ_id: str, version: str) -> None:
    raw_path = os.path.join(ICONS_DIR, f"{champ_id}.png")
    if os.path.exists(raw_path):
        return
    try:
        url = (
            f"https://ddragon.leagueoflegends.com/cdn/"
            f"{version}/img/champion/{champ_id}.png"
        )
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        with open(raw_path, "wb") as f:
            f.write(r.content)
    except Exception:
        pass


def _preload_icons(champions: list, version: str) -> None:
    """Download raw PNG files only. Never creates ImageTk objects (background-safe)."""
    with ThreadPoolExecutor(max_workers=10) as pool:
        pool.map(lambda c: _download_icon_file(c["id"], version), champions)
    import lcu
    count = len([f for f in os.listdir(ICONS_DIR) if not ("_32" in f or "_48" in f)])
    lcu.log(f"[BİLGİ] İkon önbelleği hazır ({count} ikon)")


def load_champion_data() -> list:
    import lcu

    os.makedirs(ICONS_DIR, exist_ok=True)

    version = None
    if os.path.exists(CACHE_PATH):
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                cache = json.load(f)
            version = _get_latest_version()
            if cache.get("version") == version:
                lcu.log(f"[BİLGİ] Şampiyon önbelleği kullanılıyor (v{version})")
                # Preload in background — don't block returning the champion list
                threading.Thread(
                    target=_preload_icons,
                    args=(cache["champions"], version),
                    daemon=True,
                ).start()
                return cache["champions"]
        except Exception:
            pass

    lcu.log("[BİLGİ] Şampiyon verisi Data Dragon'dan indiriliyor...")
    try:
        if version is None:
            version = _get_latest_version()
        champions = _fetch_champions(version)
        if champions:
            with open(CACHE_PATH, "w", encoding="utf-8") as f:
                json.dump(
                    {"version": version, "champions": champions},
                    f,
                    ensure_ascii=False,
                    indent=2,
                )
            lcu.log(f"[BİLGİ] Şampiyon verisi yüklendi ({len(champions)} şampiyon)")
            threading.Thread(
                target=_preload_icons,
                args=(champions, version),
                daemon=True,
            ).start()
        return champions
    except Exception as e:
        lcu.log(f"[HATA] Şampiyon verisi yüklenemedi: {e}")
        return []


def get_champion_by_key(key: int, champions: list) -> dict | None:
    for c in champions:
        if c["key"] == key:
            return c
    return None


def get_champion_icon(champion_id: str, size: int = 32):
    """Must be called from the main (Tkinter) thread only."""
    cache_key = (champion_id, size)
    with _icon_lock:
        if cache_key in _icon_cache:
            return _icon_cache[cache_key]

    sized_path = os.path.join(ICONS_DIR, f"{champion_id}_{size}.png")
    raw_path = os.path.join(ICONS_DIR, f"{champion_id}.png")

    if not os.path.exists(sized_path):
        if not os.path.exists(raw_path):
            print(f"[DEBUG] İkon dosyası bulunamadı: {raw_path}")
            return None
        try:
            img = Image.open(raw_path).resize((size, size), Image.LANCZOS)
            img.save(sized_path)
        except Exception as e:
            print(f"[DEBUG] İkon boyutlandırma hatası ({champion_id}): {e}")
            return None

    try:
        img = Image.open(sized_path)
        photo = ImageTk.PhotoImage(img)
        with _icon_lock:
            _icon_cache[cache_key] = photo
        return photo
    except Exception as e:
        print(f"[DEBUG] PhotoImage oluşturma hatası ({champion_id}): {e}")
        return None


def search_champions(query: str, champions: list) -> list:
    if not query:
        return champions
    tr_map = str.maketrans("çğışöüÇĞİŞÖÜ", "cgisouCGISOU")
    q_norm = query.lower().translate(tr_map)
    result = []
    for c in champions:
        name_norm = c["name"].lower().translate(tr_map)
        if q_norm in name_norm:
            result.append(c)
    return result
