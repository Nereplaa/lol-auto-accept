import asyncio
import base64
import time
import json
import os
import queue
import ssl
import threading
import warnings
from datetime import datetime

import psutil
import requests
import urllib3
import websockets

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
warnings.filterwarnings("ignore")

LOL_PROCESS_NAME = "LeagueClientUx.exe"
LOCKFILE_FALLBACK = r"C:\Riot Games\League of Legends\lockfile"
DEBUG_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "debug_log.txt")

log_queue: queue.Queue = queue.Queue()
counter_queue: queue.Queue = queue.Queue()
stop_event: threading.Event = threading.Event()

_app = None
_completed_actions: set = set()
_loop_id: int = 0
_debug_lock = threading.Lock()

# Ban/pick state tracking
_ban_state = "idle"        # idle | locking | locked | no_target
_pick_state = "idle"       # idle | locking | locked | no_target
_current_ban_hover = 0
_current_pick_hover = 0
_pick_hover_time = 0.0
_last_phase = ""           # son faz (faz geçiş tespiti için)
_last_logged_phase = ""    # PLANNING / FINALIZATION log spam koruması
_planning_hover_done = False  # PLANNING fazında hover atıldı mı

# Background tasks — WebSocket döngüsünü bloke etmemek için
_ban_task: asyncio.Task | None = None
_pick_task: asyncio.Task | None = None


def _debug(msg: str) -> None:
    """Dosyaya detaylı debug log yazar. GUI'ye gitmez."""
    ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    line = f"[{ts}] {msg}\n"
    with _debug_lock:
        try:
            with open(DEBUG_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line)
        except Exception:
            pass


def log(msg: str) -> None:
    """GUI log kuyruğu + debug dosyasına yaz."""
    log_queue.put(msg)
    _debug(msg)


def find_lol_process():
    for proc in psutil.process_iter(["name", "exe"]):
        try:
            if proc.info["name"] == LOL_PROCESS_NAME:
                return proc
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return None


def get_lockfile_path(proc) -> str:
    try:
        return proc.exe().replace(LOL_PROCESS_NAME, "") + "lockfile"
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return LOCKFILE_FALLBACK


def read_lockfile(path: str):
    try:
        with open(path, "r") as f:
            parts = f.read().strip().split(":")
        return parts[2], parts[3]
    except Exception as e:
        log(f"[HATA] Lockfile okunamadı: {e}")
        return None, None


def make_auth_header(password: str) -> dict:
    creds = base64.b64encode(f"riot:{password}".encode()).decode()
    return {"Authorization": f"Basic {creds}"}


def accept_match(port: str, password: str) -> None:
    url = f"https://127.0.0.1:{port}/lol-matchmaking/v1/ready-check/accept"
    try:
        r = requests.post(
            url, headers=make_auth_header(password), json={}, verify=False
        )
        if r.status_code in (200, 204):
            log("[BAŞARILI] Maç kabul edildi!")
            counter_queue.put(1)
        else:
            log(f"[UYARI] Accept isteği: HTTP {r.status_code}")
    except Exception as e:
        log(f"[HATA] Maç kabul hatası: {e}")


def _get_champ_name(key: int) -> str:
    if _app and _app.champions:
        for c in _app.champions:
            if c["key"] == key:
                return c["name"]
    return str(key)


def _find_available(priority_list: list, unavailable: set):
    for key in priority_list:
        if key not in unavailable:
            return key
    return None


# ─── LCU API (non-blocking, executor ile) ─────────────────────────────────────

def _sync_patch(url: str, headers: dict, body: dict) -> int:
    """Senkron PATCH — executor'da çalışır."""
    try:
        r = requests.patch(url, headers=headers, json=body, verify=False, timeout=5)
        return r.status_code
    except Exception:
        return 0


def _sync_post(url: str, headers: dict, body: dict) -> int:
    """Senkron POST — executor'da çalışır."""
    try:
        r = requests.post(url, headers=headers, json=body, verify=False, timeout=5)
        return r.status_code
    except Exception:
        return 0


async def hover_champion(port: str, password: str, action_id: int, champion_id: int) -> int:
    """
    PATCH /actions/{id} → {"championId": X}
    Şampiyonu hover eder, KİLİTLEMEZ.
    Non-blocking: executor'da çalışır.
    """
    url = f"https://127.0.0.1:{port}/lol-champ-select/v1/session/actions/{action_id}"
    headers = make_auth_header(password)
    loop = asyncio.get_running_loop()
    status = await loop.run_in_executor(
        None, _sync_patch, url, headers, {"championId": champion_id}
    )
    return status


async def complete_action(port: str, password: str, action_id: int, champion_id: int = 0) -> int:
    """
    PATCH /actions/{id} → {"championId": X, "completed": true}
    Seçimi kilitler (ban veya pick kesinleşir).
    Non-blocking: executor'da çalışır.
    """
    url = f"https://127.0.0.1:{port}/lol-champ-select/v1/session/actions/{action_id}"
    headers = make_auth_header(password)
    body: dict = {"completed": True}
    if champion_id:
        body["championId"] = champion_id
    loop = asyncio.get_running_loop()
    status = await loop.run_in_executor(None, _sync_patch, url, headers, body)
    return status


def _sync_get_json(url: str, headers: dict):
    """Senkron GET JSON — executor'da çalışır."""
    try:
        r = requests.get(url, headers=headers, verify=False, timeout=5)
        if r.status_code == 200:
            return r.json()
        return {}
    except Exception:
        return {}


async def get_session(port: str, password: str) -> dict:
    """GET /lol-champ-select/v1/session — doğrulama için güncel session."""
    url = f"https://127.0.0.1:{port}/lol-champ-select/v1/session"
    headers = make_auth_header(password)
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _sync_get_json, url, headers)


def _find_my_action_by_id(session: dict, action_id: int):
    """Session içinden action_id'ye göre action bul."""
    for phase in session.get("actions", []):
        for action in phase:
            if action.get("id") == action_id:
                return action
    return None


async def _do_hover_and_lock(
    port: str, password: str, action_id: int, champion_id: int,
    action_type: str, delay_before_lock: float = 1.5,
    startup_delay: float = 2.0
) -> bool:
    """
    [startup] -> Hover+Dogrula (3 deneme) -> bekle -> Lock+Dogrula (2 deneme)
    """
    champ_name = _get_champ_name(champion_id)
    tag = "BAN" if action_type == "ban" else "PICK"

    # Adim 0: LCU hazirlansin
    if startup_delay > 0:
        _debug(f"{tag} STARTUP: {startup_delay:.1f}sn bekleniyor (LCU hazirlanmasi)")
        await asyncio.sleep(startup_delay)

    # Adim 1: Hover + dogrula (max 3 deneme)
    hover_ok = False
    for attempt in range(1, 4):
        _debug(f"{tag} HOVER PATCH ({attempt}/3): action_id={action_id} champion_id={champion_id}")
        hover_status = await hover_champion(port, password, action_id, champion_id)
        _debug(f"{tag} HOVER RESPONSE: HTTP {hover_status}")

        if hover_status not in (200, 204):
            log(f"[{tag}] Hover HTTP hatasi ({hover_status}), {attempt}/3")
            await asyncio.sleep(0.5)
            continue

        # Hover dogrulama: session'da championId guncellendi mi?
        await asyncio.sleep(0.5)
        vsession = await get_session(port, password)
        vaction = _find_my_action_by_id(vsession, action_id)
        if vaction and vaction.get("championId") == champion_id:
            _debug(f"{tag} HOVER VERIFIED: championId={champion_id}")
            hover_ok = True
            break

        actual = vaction.get("championId", "?") if vaction else "session_bos"
        _debug(f"{tag} HOVER VERIFY FAIL ({attempt}/3): got={actual} expected={champion_id}")
        log(f"[{tag}] Hover dogrulanamadi ({attempt}/3), tekrar...")
        await asyncio.sleep(0.5)

    if not hover_ok:
        log(f"[{tag}] {champ_name} hover 3 denemede basarisiz!")
        return False

    log(f"[{tag}] {champ_name} hover edildi ✓, {delay_before_lock:.1f}sn bekleniyor...")

    # Adim 2: Bekle
    await asyncio.sleep(delay_before_lock)

    # Adim 3: Lock + dogrula (max 2 deneme)
    for attempt in range(1, 3):
        _debug(f"{tag} LOCK PATCH ({attempt}/2): action_id={action_id} champion_id={champion_id}")
        lock_status = await complete_action(port, password, action_id, champion_id)
        _debug(f"{tag} LOCK RESPONSE: HTTP {lock_status}")

        if lock_status not in (200, 204):
            log(f"[{tag}] Kilitleme HTTP hatasi ({lock_status}), {attempt}/2")
            await asyncio.sleep(0.5)
            continue

        await asyncio.sleep(1.0)
        vsession = await get_session(port, password)
        vaction = _find_my_action_by_id(vsession, action_id)
        if vaction and vaction.get("completed") is True:
            log(f"[{tag}] {champ_name} {'banlandi' if action_type == 'ban' else 'secildi'} ve DOGRULANDI ✓")
            _debug(f"{tag} LOCK VERIFIED: completed=True")
            return True

        _debug(f"{tag} LOCK VERIFY FAIL ({attempt}/2)")
        log(f"[{tag}] Kilitleme dogrulanamadi ({attempt}/2), tekrar...")
        await asyncio.sleep(0.5)

    log(f"[{tag}] {champ_name} kilitleme 2 denemede basarisiz!")
    return False


# ─── FAZ İŞLEYİCİLERİ ─────────────────────────────────────────────────────────

async def _handle_ban_phase(
    session: dict, port: str, password: str, my_cell_id: int, time_left: float
) -> None:
    """Ban: hover gönder (HTTP 204 = başarılı) -> bekle -> ban kilitle."""
    global _ban_state, _current_ban_hover

    if not _app or not _app.config.get("auto_ban_enabled", True):
        return

    ban_priority = _app.config.get("ban_priority", [])
    if not ban_priority:
        _debug("BAN: ban_priority bos, atlaniyor")
        return

    if _ban_state in ("locked", "locking"):
        return

    # Benim ban action'ımı bul — isInProgress kontrolü YOK
    my_ban_action = None
    all_ban_actions = []
    for phase_actions in session.get("actions", []):
        for action in phase_actions:
            if action.get("type") == "ban":
                all_ban_actions.append(action)
            if (
                action.get("actorCellId") == my_cell_id
                and action.get("type") == "ban"
                and not action.get("completed", False)
            ):
                my_ban_action = action

    _debug(
        f"BAN FAZI: state={_ban_state} time_left={time_left:.1f}s "
        f"my_cell={my_cell_id} ban_priority={ban_priority} "
        f"my_action={'BULUNDU id='+str(my_ban_action['id']) if my_ban_action else 'YOK'} "
        f"isInProgress={my_ban_action.get('isInProgress') if my_ban_action else 'N/A'}"
    )
    _debug(f"BAN ACTIONS: {json.dumps(all_ban_actions, ensure_ascii=False)}")

    if not my_ban_action:
        _debug("BAN: Benim ban action'im bulunamadi")
        return

    action_id = my_ban_action["id"]
    if action_id in _completed_actions:
        _debug(f"BAN: action_id={action_id} zaten tamamlandi")
        return

    # Kesinleşmiş banlar
    unavailable = set()
    for b in session.get("bans", {}).get("myTeamBans", []):
        if b != 0:
            unavailable.add(b)
    for b in session.get("bans", {}).get("theirTeamBans", []):
        if b != 0:
            unavailable.add(b)

    best_ban = _find_available(ban_priority, unavailable)

    if not best_ban:
        if _ban_state != "no_target":
            log("[UYARI] Ban listesindeki tüm şampiyonlar uygun değil!")
            _ban_state = "no_target"
        return

    _ban_state = "locking"
    _current_ban_hover = best_ban
    champ_name = _get_champ_name(best_ban)
    ban_delay = _app.config.get("ban_delay_seconds", 5)

    _debug(
        f"BAN: best={best_ban}({champ_name}) ban_delay={ban_delay}s "
        f"unavailable={unavailable}"
    )

    # ── Adım 1: Hover (sadece HTTP 204 kontrolü, GET doğrulama yok) ──
    log(f"[BAN] {champ_name} hover ediliyor...")
    hover_ok = False
    for attempt in range(1, 4):
        _debug(f"BAN HOVER ({attempt}/3): action_id={action_id} champion_id={best_ban}")
        status = await hover_champion(port, password, action_id, best_ban)
        _debug(f"BAN HOVER RESPONSE: HTTP {status}")
        if status in (200, 204):
            hover_ok = True
            break
        log(f"[BAN] Hover HTTP {status} ({attempt}/3), tekrar deneniyor...")
        await asyncio.sleep(0.5)

    if not hover_ok:
        log(f"[BAN] {champ_name} hover başarısız (3 deneme), ban atlanamadı")
        _ban_state = "idle"
        return

    # Ban süresi kalan ban fazını aşmamalı — erken biten ban fazlarında sleep
    # aşılırsa LCU action'ı reddeder ve WebSocket döngüsü bloke kalır.
    safe_delay = min(ban_delay, max(0.5, time_left - 2.0))
    log(f"[BAN] {champ_name} hover edildi ✓ — {safe_delay:.1f}sn bekleniyor...")

    # ── Adım 2: Bekle ──
    await asyncio.sleep(safe_delay)

    # ── Adım 3: Ban kilitle (sadece HTTP 204 kontrolü) ──
    for attempt in range(1, 3):
        _debug(f"BAN COMPLETE ({attempt}/2): action_id={action_id} champion_id={best_ban}")
        status = await complete_action(port, password, action_id, best_ban)
        _debug(f"BAN COMPLETE RESPONSE: HTTP {status}")
        if status in (200, 204):
            log(f"[BAN] {champ_name} banlandı ✓")
            _completed_actions.add(action_id)
            _ban_state = "locked"
            _current_ban_hover = best_ban
            return
        log(f"[BAN] Banlanamadı HTTP {status} ({attempt}/2), tekrar deneniyor...")
        await asyncio.sleep(0.5)

    log(f"[BAN] {champ_name} banlanamadı (2 deneme başarısız)")
    _ban_state = "idle"


async def _handle_ban_pick_sequence(
    session: dict, port: str, password: str, my_cell_id: int, time_left: float
) -> None:
    """
    BAN_PICK modu için sıralı sekans:
      1. Ban yap   (hover → bekle → kilitle)
      2. Animasyon gecikmesi
      3. LCU polling  → her saniye session çek, sıramız gelene kadar bekle
      4. Pick yap  (hover → bekle → kilitle)

    Sıra tespiti:
      - isInProgress=True  → kesinlikle bizim sıramız (sequential draft)
      - Hiçbir pick action'ında isInProgress=True yoksa (blind/ARAM modu):
        tüm ban action'ları completed=True olduğunda sıra başladı kabul edilir
    """
    # Erken çıkış: bu oturum için pick zaten yapıldıysa hiçbir şey yapma.
    # Bu sekans aynı BAN_PICK fazındaki sonraki WebSocket olayları nedeniyle
    # tekrar tetiklenirse sonsuz log spam oluşmaz.
    if _pick_state == "locked":
        _debug("BAN_PICK SEQ: pick zaten tamamlandı, sekans atlanıyor")
        return

    # ── Adım 1: Ban ──
    await _handle_ban_phase(session, port, password, my_cell_id, time_left)

    # ── Adım 2: Animasyon gecikmesi ──
    if _ban_state == "locked":
        log("[BİLGİ] Ban tamamlandı — 2.5sn animasyon bekleniyor...")
        await asyncio.sleep(2.5)
    else:
        await asyncio.sleep(1.5)

    # ── Adım 3: Pick sırası için LCU polling ──
    # KURAL: SADECE action.isInProgress=True olduğunda pick yap.
    # "Tüm banlar bitti → hemen pick" fallback'i kullanma —
    # ban bitmesiyle isInProgress=True gelmesi arasında gecikme olabilir.
    # Bu gecikmede erken pick yapılırsa LCU 200/204 döner ama oyun kaydetmez,
    # sonra action completed_actions'a eklenir ve gerçek sırada bir daha
    # denenmez → karakter seçilmeden süre dolabilir.
    log("[BİLGİ] Pick sırası bekleniyor...")
    _debug(f"BAN_PICK SEQ: polling başlıyor my_cell_id={my_cell_id}")

    MAX_WAIT   = 120.0  # saniye
    POLL_EVERY = 0.5    # 500ms — sıra geçişini hızlı yakala
    elapsed    = 0.0

    while elapsed < MAX_WAIT:
        if stop_event.is_set():
            _debug("BAN_PICK SEQ: stop_event, çıkılıyor")
            return
        if _pick_state in ("locked", "locking"):
            _debug("BAN_PICK SEQ: pick zaten işleniyor, çıkılıyor")
            return

        poll_session = await get_session(port, password)
        if not poll_session:
            await asyncio.sleep(POLL_EVERY)
            elapsed += POLL_EVERY
            continue

        # Benim tamamlanmamış pick action'ımı bul
        my_pick = None
        for phase_actions in poll_session.get("actions", []):
            for a in phase_actions:
                if (
                    a.get("actorCellId") == my_cell_id
                    and a.get("type") == "pick"
                    and not a.get("completed", False)
                ):
                    my_pick = a
                    break
            if my_pick:
                break

        if not my_pick:
            # Action bulunamadı → session kapandı ya da pick zaten tamamlandı
            _debug("BAN_PICK SEQ: pick action yok, çıkılıyor")
            return

        _debug(
            f"BAN_PICK SEQ POLL [{elapsed:.1f}s]: "
            f"action_id={my_pick['id']} isInProgress={my_pick.get('isInProgress', False)}"
        )

        if my_pick.get("isInProgress", False):
            # Sıra kesinlikle bizde — şimdi pick yap
            log("[BİLGİ] Pick sırası geldi — şampiyon seçiliyor...")
            await _handle_pick_phase(
                poll_session, port, password, my_cell_id,
                time_left=60.0,
                skip_startup_delay=True
            )
            return

        await asyncio.sleep(POLL_EVERY)
        elapsed += POLL_EVERY

    log("[UYARI] Pick sırası bekleme zaman aşımına uğradı (120sn)")


async def _handle_planning_phase(
    session: dict, port: str, password: str, my_cell_id: int
) -> None:
    """Planning: pick niyetini göster (hover at, kilitleme). Pick delay uygulanmaz."""
    global _planning_hover_done

    if _planning_hover_done:
        return
    if not _app or not _app.config.get("auto_pick_enabled", True):
        return

    pick_priority = _app.config.get("pick_priority", [])
    if not pick_priority:
        return

    # Pick action'ı bul — isInProgress şartı yok (planning'de henüz aktif olmayabilir)
    my_pick_action = None
    for phase_actions in session.get("actions", []):
        for action in phase_actions:
            if (
                action.get("actorCellId") == my_cell_id
                and action.get("type") == "pick"
                and not action.get("completed", False)
            ):
                my_pick_action = action
                break
        if my_pick_action:
            break

    _debug(
        f"PLANNING: my_cell={my_cell_id} "
        f"my_action={'BULUNDU id='+str(my_pick_action['id']) if my_pick_action else 'YOK'}"
    )

    if not my_pick_action:
        return

    action_id = my_pick_action["id"]

    # Uygun olmayan şampiyonları hesapla
    unavailable = set()
    for b in session.get("bans", {}).get("myTeamBans", []):
        if b != 0:
            unavailable.add(b)
    for b in session.get("bans", {}).get("theirTeamBans", []):
        if b != 0:
            unavailable.add(b)

    best_pick = _find_available(pick_priority, unavailable)
    if not best_pick:
        log("[PLAN] Pick listesindeki tüm şampiyonlar ban yedi!")
        return

    champ_name = _get_champ_name(best_pick)
    log(f"[PLAN] {champ_name} pick niyeti gösteriliyor...")

    # Hover (sadece HTTP 204 kontrolü — GET doğrulama yok)
    for attempt in range(1, 4):
        _debug(f"PLANNING HOVER ({attempt}/3): action_id={action_id} champion_id={best_pick}")
        status = await hover_champion(port, password, action_id, best_pick)
        _debug(f"PLANNING HOVER RESPONSE: HTTP {status}")
        if status in (200, 204):
            log(f"[PLAN] {champ_name} pick niyeti gösterildi ✓")
            _planning_hover_done = True
            return
        log(f"[PLAN] Hover HTTP {status} ({attempt}/3), tekrar deneniyor...")
        await asyncio.sleep(0.5)

    log(f"[PLAN] {champ_name} pick niyeti gösterilemedi (3 deneme başarısız)")


async def _handle_pick_phase(
    session: dict, port: str, password: str, my_cell_id: int, time_left: float,
    skip_startup_delay: bool = False
) -> None:
    """Pick: hover gönder (HTTP 204 = başarılı) -> bekle -> kilitle."""
    global _pick_state, _current_pick_hover

    if not _app or not _app.config.get("auto_pick_enabled", True):
        return
    pick_priority = _app.config.get("pick_priority", [])
    if not pick_priority:
        return
    if _pick_state in ("locked", "locking"):
        return

    # BAN_PICK modunda isInProgress her zaman false — kontrol etmiyoruz.
    # PICKING (draft) modunda sıra beklemek için isInProgress kontrolü yapıyoruz.
    current_phase = session.get("timer", {}).get("phase", "")
    ban_pick_mode = (current_phase == "BAN_PICK")

    my_pick_action = None
    all_pick_actions = []
    for phase_actions in session.get("actions", []):
        for action in phase_actions:
            if action.get("type") == "pick":
                all_pick_actions.append(action)
            if (
                action.get("actorCellId") == my_cell_id
                and action.get("type") == "pick"
                and not action.get("completed", False)
                and (ban_pick_mode or action.get("isInProgress", False))
            ):
                my_pick_action = action

    _debug(
        f"PICK FAZI: state={_pick_state} phase={current_phase} time_left={time_left:.1f}s "
        f"my_cell={my_cell_id} my_action={'id='+str(my_pick_action['id']) if my_pick_action else 'YOK'}"
    )
    _debug(f"PICK ACTIONS: {json.dumps(all_pick_actions, ensure_ascii=False)}")

    if not my_pick_action:
        _debug("PICK: Benim pick action'im yok")
        return
    action_id = my_pick_action["id"]
    if action_id in _completed_actions:
        return

    # Unavailable set: banlanmış + seçilmiş şampiyonlar
    unavailable = set()

    # 1) bans field'dan (standart kaynak)
    for b in session.get("bans", {}).get("myTeamBans", []):
        if b != 0:
            unavailable.add(b)
    for b in session.get("bans", {}).get("theirTeamBans", []):
        if b != 0:
            unavailable.add(b)

    # 2) actions array'deki tamamlanmış ban action'larından (fallback — bans field
    #    bazı durumlarda geç güncellenir; bu kaynak her zaman günceldir)
    for phase_actions in session.get("actions", []):
        for a in phase_actions:
            if a.get("type") == "ban" and a.get("completed", False):
                cid = a.get("championId", 0)
                if cid != 0:
                    unavailable.add(cid)

    # 3) myTeam + theirTeam'den seçilmiş şampiyonlar
    for member in session.get("myTeam", []) + session.get("theirTeam", []):
        cid = member.get("championId", 0)
        if cid != 0:
            unavailable.add(cid)

    best_pick = _find_available(pick_priority, unavailable)
    _debug(
        f"PICK SECIM: priority={[_get_champ_name(k) for k in pick_priority]} "
        f"unavailable={sorted(unavailable)} best={best_pick}({_get_champ_name(best_pick) if best_pick else 'YOK'})"
    )
    if not best_pick:
        if _pick_state != "no_target":
            log("[UYARI] Pick listesindeki tum sampiyonlar uygun degil!")
            _pick_state = "no_target"
        return

    _pick_state = "locking"
    champ_name = _get_champ_name(best_pick)
    pick_delay = max(_app.config.get("pick_delay_seconds", 2), 1.5)

    _debug(f"PICK: best={best_pick}({champ_name}) delay={pick_delay}s")

    # Sıra geçiş animasyonu için startup gecikmesi — BAN_PICK modunda dışarıdan
    # bekleme yapıldığı için atlanır; PICKING modunda (ranked draft) gereklidir.
    if not skip_startup_delay:
        await asyncio.sleep(1.5)

    # ── Adım 1: Hover (sadece HTTP 204 kontrolü, GET doğrulama yok) ──
    log(f"[PICK] {champ_name} hover ediliyor...")
    hover_ok = False
    for attempt in range(1, 4):
        _debug(f"PICK HOVER ({attempt}/3): action_id={action_id} champion_id={best_pick}")
        status = await hover_champion(port, password, action_id, best_pick)
        _debug(f"PICK HOVER RESPONSE: HTTP {status}")
        if status in (200, 204):
            hover_ok = True
            break
        log(f"[PICK] Hover HTTP {status} ({attempt}/3), tekrar deneniyor...")
        await asyncio.sleep(0.5)

    if not hover_ok:
        log(f"[PICK] {champ_name} hover başarısız (3 deneme)")
        _pick_state = "idle"
        return

    log(f"[PICK] {champ_name} hover edildi ✓ — {pick_delay:.0f}sn bekleniyor...")
    _current_pick_hover = best_pick

    # ── Adım 2: Bekle ──
    await asyncio.sleep(pick_delay)

    # ── Adım 3: Kilitle (sadece HTTP 204 kontrolü, GET doğrulama yok) ──
    for attempt in range(1, 3):
        _debug(f"PICK COMPLETE ({attempt}/2): action_id={action_id} champion_id={best_pick}")
        status = await complete_action(port, password, action_id, best_pick)
        _debug(f"PICK COMPLETE RESPONSE: HTTP {status}")
        if status in (200, 204):
            log(f"[PICK] {champ_name} seçildi ✓")
            _completed_actions.add(action_id)
            _pick_state = "locked"
            _current_pick_hover = best_pick
            return
        log(f"[PICK] Kilitleme HTTP {status} ({attempt}/2), tekrar deneniyor...")
        await asyncio.sleep(0.5)

    log(f"[PICK] {champ_name} kilitleme 2 denemede başarısız!")
    _pick_state = "idle"


async def handle_champ_select(session: dict, port: str, password: str) -> None:
    global _last_logged_phase, _last_phase
    global _ban_state, _pick_state, _current_ban_hover, _current_pick_hover
    global _ban_task, _pick_task

    timer = session.get("timer", {})
    phase = timer.get("phase", "")

    # Kalan süreyi al (saniye cinsinden)
    time_left = timer.get("adjustedTimeLeftInPhaseInSec")
    if time_left is None:
        time_left = timer.get("adjustedTimeLeftInPhase", 30000) / 1000
    time_left = float(time_left)

    total_time = timer.get("totalTimeInPhase", 0)
    my_cell_id = session.get("localPlayerCellId", -1)

    # Tüm action tiplerini debug'a yaz (ban + pick karışık modlar için kritik)
    all_actions_flat = [a for phase in session.get("actions", []) for a in phase]
    _debug(
        f"CHAMP_SELECT: phase={phase} time_left={time_left:.1f}s "
        f"totalTimeInPhase={total_time}ms my_cell_id={my_cell_id} "
        f"ban_state={_ban_state} pick_state={_pick_state} "
        f"actions_count={len(all_actions_flat)} "
        f"action_types={list({a.get('type') for a in all_actions_flat})}"
    )
    _debug(f"ALL ACTIONS: {json.dumps(all_actions_flat, ensure_ascii=False)}")

    # ─── FAZ DEĞİŞİM TESPİTİ ───────────────────────────────────
    if phase != _last_phase:
        old_phase = _last_phase
        _last_phase = phase
        _debug(f"FAZ DEGISIMI: {old_phase} -> {phase}")
        log(f"[BİLGİ] Faz degisti: {old_phase or '(yok)'} -> {phase}")

        if old_phase in ("BAN_SELECT", "BAN_PICK") and phase not in ("BAN_SELECT", "BAN_PICK"):
            _ban_state = "idle"
            _current_ban_hover = 0
            _debug("BAN STATE RESET (faz degisimi)")

        if phase in ("PICKING", "BAN_PICK") and old_phase != phase:
            _pick_state = "idle"
            _current_pick_hover = 0
            _debug("PICK STATE RESET (faz degisimi)")

    # ─── FAZ İŞLEYİCİLERİ ───────────────────────────────────────
    # Handlers background task olarak çalışır — WebSocket döngüsü bloke olmaz.
    # Her fazda yalnızca tek bir görev aktif olur (_ban_task / _pick_task).

    if phase == "BAN_SELECT":
        # Ranked Draft ban fazı — sadece ban, pick yok
        if _ban_task is None or _ban_task.done():
            _ban_task = asyncio.create_task(
                _handle_ban_phase(session, port, password, my_cell_id, time_left)
            )
    elif phase == "BAN_PICK":
        # ARAM / Körü Seç / Normal Draft: ban ve pick aynı fazda ama sıralı yapılmalı.
        # _handle_ban_pick_sequence: önce ban, animasyon bekle, sonra pick.
        # _ban_task tüm sekansı tutar — pick tamamlanana kadar done() olmaz.
        # Pick zaten kilitliyse (locked/locking) yeni sekans BAŞLATILMAZ —
        # aksi hâlde her WebSocket olayında duplicate sequence oluşur.
        if (
            (_ban_task is None or _ban_task.done())
            and _pick_state not in ("locked", "locking")
        ):
            _ban_task = asyncio.create_task(
                _handle_ban_pick_sequence(session, port, password, my_cell_id, time_left)
            )
    elif phase == "PICKING":
        # Ranked Draft sıralı pick fazı — sadece pick, ban zaten bitti
        # isInProgress=True olduğunda sıramızın geldiğini anlıyoruz
        if _pick_task is None or _pick_task.done():
            _pick_task = asyncio.create_task(
                _handle_pick_phase(session, port, password, my_cell_id, time_left)
            )
    elif phase == "PLANNING":
        if _last_logged_phase != "PLANNING":
            _last_logged_phase = "PLANNING"
            log("[BİLGİ] Planlama fazı — pick niyeti gösteriliyor")
            _debug(f"PLANNING: timer={json.dumps(timer)}")
        await _handle_planning_phase(session, port, password, my_cell_id)
    elif phase == "FINALIZATION":
        if _last_logged_phase != "FINALIZATION":
            _last_logged_phase = "FINALIZATION"
            log("[BİLGİ] Final fazı — oyun basliyor")


# ─── WEBSOCKET DÖNGÜSÜ ────────────────────────────────────────────────────────

async def listen_for_match(port: str, password: str, my_id: int) -> None:
    global _completed_actions
    global _ban_state, _pick_state, _current_ban_hover, _current_pick_hover
    global _last_logged_phase, _last_phase, _pick_hover_time, _planning_hover_done
    global _ban_task, _pick_task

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
            max_size=None,
        ) as ws:
            log("[BAĞLANDI] LCU bağlantısı kuruldu. Maç bekleniyor...")
            await ws.send(json.dumps([5, "OnJsonApiEvent"]))

            is_accepting = False

            while not stop_event.is_set() and _loop_id == my_id:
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
                    event_type = event_data.get("eventType", "")

                    if uri == "/lol-matchmaking/v1/ready-check":
                        state = event_data.get("data", {}).get("state", "")
                        log(f"[BİLGİ] Ready-Check durumu: {state}")

                        if state == "InProgress" and not is_accepting:
                            is_accepting = True
                            delay = _app.delay_var.get() if _app else 5
                            import winsound
                            winsound.MessageBeep(winsound.MB_ICONASTERISK)
                            log(
                                f"[MAÇ BULUNDU] {delay} saniye içinde kabul edilecek..."
                            )
                            await asyncio.sleep(delay)
                            if not stop_event.is_set():
                                accept_match(port, password)
                        elif state != "InProgress":
                            if is_accepting:
                                log("[BİLGİ] Ready-check sona erdi, kilit sıfırlandı.")
                            is_accepting = False

                    elif uri == "/lol-champ-select/v1/session":
                        if event_type in ("Create", "Delete"):
                            _debug(f"\n{'='*60}\nCHAMP SELECT EVENT: {event_type}\n{'='*60}")
                            # Çalışan arka plan görevlerini iptal et
                            if _ban_task and not _ban_task.done():
                                _ban_task.cancel()
                            if _pick_task and not _pick_task.done():
                                _pick_task.cancel()
                            _completed_actions.clear()
                            _ban_state = "idle"
                            _pick_state = "idle"
                            _current_ban_hover = 0
                            _current_pick_hover = 0
                            _pick_hover_time = 0.0
                            _last_logged_phase = ""
                            _last_phase = ""
                            _planning_hover_done = False
                            if event_type == "Create":
                                log("[BİLGİ] Sampiyon secimi basladi!")
                            elif event_type == "Delete":
                                log("[BİLGİ] Sampiyon secimi sona erdi.")
                        if event_type in ("Create", "Update"):
                            session_data = event_data.get("data", {})
                            await handle_champ_select(session_data, port, password)

                except (json.JSONDecodeError, AttributeError, KeyError):
                    continue

    except (
        websockets.exceptions.ConnectionClosed,
        ConnectionRefusedError,
        OSError,
    ) as e:
        log(f"[BAĞLANTI KESİLDİ] {e}")


async def main_loop() -> None:
    my_id = _loop_id
    log("[BAŞLATILDI] LoL Auto-Accept çalışıyor...")
    while not stop_event.is_set() and _loop_id == my_id:
        log("[BEKLİYOR] League of Legends istemcisi aranıyor...")
        while not stop_event.is_set() and _loop_id == my_id:
            proc = find_lol_process()
            if proc:
                await asyncio.sleep(2)
                port, password = read_lockfile(get_lockfile_path(proc))
                if port and password:
                    log(f"[HAZIR] İstemci bulundu. Port: {port}")
                    break
            await asyncio.sleep(3)

        if stop_event.is_set() or _loop_id != my_id:
            break

        await listen_for_match(port, password, my_id)

        if not stop_event.is_set() and _loop_id == my_id:
            log("[YENİDEN BAŞLATILIYOR] 5 saniye bekleniyor...\n")
            await asyncio.sleep(5)

    log("[DURDURULDU] Sistem durduruldu.")


def run_asyncio_loop() -> None:
    asyncio.run(main_loop())
