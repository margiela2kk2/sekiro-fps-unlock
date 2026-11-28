"""
Sekiro FPS Unlock — маленькая программа, которая снимает лимит 60 FPS в Sekiro.
Только FPS, больше ничего не трогает. Файлы игры не меняет: значение правится
в памяти запущенной игры и пропадает после её закрытия.

Работает на Windows, нужен Python 3.8+ (внешние библиотеки не требуются).
Лог для диагностики: %APPDATA%\\SekiroFpsUnlock\\log.txt
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import struct
import sys
import threading
import time
import tkinter as tk

APP_NAME = "Sekiro FPS Unlock"
PROCESS_NAME = "sekiro.exe"
STEAM_APP_ID = 814380
FPS_MIN, FPS_MAX = 30, 360
PRESETS = [60, 90, 120, 144, 165, 240]

# Игра хранит предел кадра как float 1/60 (3C888889h) прямо в инструкции
#   mov dword ptr [rbx+18h], 3C888889h ; mov [rbx+270h], r13
# Сигнатуры взяты из открытого проекта uberhalit/SekiroFpsUnlockAndMore.
# Первый байт числа бывает 88/89/90 (ошибка округления float).
RX_EXACT = re.compile(b"[\x88\x89\x90]\x88\x88\x3C\x4C\x89\xAB")           # адрес float = начало совпадения
RX_FUZZY = re.compile(b"\xC7\x43.....\x4C\x89\xAB", re.DOTALL)             # адрес float = начало + 3
FUZZY_OFFSET = 3

CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "SekiroFpsUnlock")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LOG_PATH = os.path.join(CONFIG_DIR, "log.txt")


def log(msg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 200_000:
            os.remove(LOG_PATH)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + msg + "\n")
    except Exception:
        pass


# ---------------------------------------------------------------- WinAPI ----
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
INVALID = ctypes.c_void_p(-1).value

TH32CS_SNAPPROCESS = 0x2
TH32CS_SNAPMODULE = 0x8
TH32CS_SNAPMODULE32 = 0x10
PROCESS_ACCESS = 0x0008 | 0x0010 | 0x0020 | 0x0400  # VM_OPERATION|READ|WRITE|QUERY_INFO
PAGE_EXECUTE_READWRITE = 0x40


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", wt.LONG), ("dwFlags", wt.DWORD), ("szExeFile", wt.WCHAR * 260),
    ]


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD), ("th32ModuleID", wt.DWORD), ("th32ProcessID", wt.DWORD),
        ("GlblcntUsage", wt.DWORD), ("ProccntUsage", wt.DWORD),
        ("modBaseAddr", ctypes.c_void_p), ("modBaseSize", wt.DWORD),
        ("hModule", wt.HMODULE), ("szModule", wt.WCHAR * 256), ("szExePath", wt.WCHAR * 260),
    ]


k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
for _fn in (k32.Process32FirstW, k32.Process32NextW):
    _fn.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    _fn.restype = wt.BOOL
for _fn in (k32.Module32FirstW, k32.Module32NextW):
    _fn.argtypes = [wt.HANDLE, ctypes.POINTER(MODULEENTRY32W)]
    _fn.restype = wt.BOOL
k32.OpenProcess.restype = wt.HANDLE
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.CloseHandle.argtypes = [wt.HANDLE]
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.ReadProcessMemory.restype = wt.BOOL
k32.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                   ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.WriteProcessMemory.restype = wt.BOOL
k32.VirtualProtectEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t,
                                 wt.DWORD, ctypes.POINTER(wt.DWORD)]
k32.VirtualProtectEx.restype = wt.BOOL
k32.FlushInstructionCache.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_size_t]


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


# ------------------------------------------------------------------ Game ----
class Game:
    """Подключение к процессу sekiro.exe и правка значения времени кадра."""

    def __init__(self):
        self.handle = None
        self.reset()

    def reset(self):
        if self.handle:
            k32.CloseHandle(self.handle)
        self.pid = None
        self.handle = None
        self.base = 0
        self.size = 0
        self.addr = None          # адрес float с временем кадра
        self.scanning = False
        self.scan_failed = False
        self.read_bytes = 0
        self.error = ""

    @staticmethod
    def find_pid():
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap in (None, INVALID):
            return None
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(entry)
            ok = k32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                if entry.szExeFile.lower() == PROCESS_NAME:
                    return entry.th32ProcessID
                ok = k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            k32.CloseHandle(snap)
        return None

    def open(self, pid):
        self.reset()
        handle = k32.OpenProcess(PROCESS_ACCESS, False, pid)
        if not handle:
            self.error = "нет доступа к игре — запусти программу от имени администратора"
            log(f"OpenProcess({pid}) failed, err={ctypes.get_last_error()}")
            return False
        snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid)
        if snap in (None, INVALID):
            k32.CloseHandle(handle)
            self.error = "не удалось прочитать модули игры (игра ещё стартует?)"
            log(f"module snapshot failed, err={ctypes.get_last_error()}")
            return False
        try:
            mod = MODULEENTRY32W()
            mod.dwSize = ctypes.sizeof(mod)
            if not k32.Module32FirstW(snap, ctypes.byref(mod)):
                k32.CloseHandle(handle)
                self.error = "не удалось найти sekiro.exe в памяти"
                log("Module32FirstW failed")
                return False
            self.base = mod.modBaseAddr or 0
            self.size = mod.modBaseSize
        finally:
            k32.CloseHandle(snap)
        self.pid = pid
        self.handle = handle
        log(f"attached pid={pid} base={hex(self.base)} size={self.size}")
        return True

    def _read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        k32.ReadProcessMemory(self.handle, ctypes.c_void_p(addr), buf, size, ctypes.byref(got))
        return buf.raw[:got.value]

    def scan(self):
        """Ищет инструкцию с 1/60 в образе игры. Запускается в отдельном потоке."""
        self.scanning = True
        self.scan_failed = False
        self.read_bytes = 0
        try:
            chunk, overlap = 1 << 16, 16      # маленькие куски: нечитаемая страница не губит весь поиск
            fuzzy = None
            tail = b""
            off = 0
            while off < self.size:
                n = min(chunk, self.size - off)
                data = self._read(self.base + off, n)
                self.read_bytes += len(data)
                blob = tail + data
                start = self.base + off - len(tail)
                m = RX_EXACT.search(blob)
                if m:
                    self.addr = start + m.start()
                    log(f"found exact at {hex(self.addr)} (module offset {hex(self.addr - self.base)})")
                    return
                if fuzzy is None:
                    f = RX_FUZZY.search(blob)
                    if f:
                        fuzzy = start + f.start() + FUZZY_OFFSET
                tail = blob[-overlap:] if len(data) == n else b""
                off += n
            if fuzzy is not None:
                self.addr = fuzzy
                log(f"found fuzzy at {hex(self.addr)} (module offset {hex(self.addr - self.base)})")
                return
            self.scan_failed = True
            log(f"scan failed: read {self.read_bytes} of {self.size} bytes, no signature")
        except Exception as exc:       # noqa: BLE001
            self.scan_failed = True
            self.error = str(exc)
            log(f"scan error: {exc!r}")
        finally:
            self.scanning = False

    def current_fps(self):
        if not self.handle or self.addr is None:
            return None
        raw = self._read(self.addr, 4)
        if len(raw) != 4:
            return None
        value = struct.unpack("<f", raw)[0]
        return 1.0 / value if value > 0 else None

    def set_fps(self, fps):
        if not self.handle or self.addr is None:
            return False
        data = struct.pack("<f", 1.0 / fps)
        old = wt.DWORD(0)
        if not k32.VirtualProtectEx(self.handle, ctypes.c_void_p(self.addr), 4,
                                    PAGE_EXECUTE_READWRITE, ctypes.byref(old)):
            log(f"VirtualProtectEx failed, err={ctypes.get_last_error()}")
            return False
        written = ctypes.c_size_t(0)
        ok = k32.WriteProcessMemory(self.handle, ctypes.c_void_p(self.addr), data, 4,
                                    ctypes.byref(written))
        if not ok:
            log(f"WriteProcessMemory failed, err={ctypes.get_last_error()}")
        k32.VirtualProtectEx(self.handle, ctypes.c_void_p(self.addr), 4, old.value,
                             ctypes.byref(wt.DWORD(0)))
        k32.FlushInstructionCache(self.handle, ctypes.c_void_p(self.addr), 4)
        if ok:
            log(f"limit set to {fps} FPS")
        return bool(ok)


# ---------------------------------------------------------- Окно игры ------
user32 = ctypes.WinDLL("user32", use_last_error=True)
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wt.UINT]
user32.MonitorFromWindow.argtypes = [wt.HWND, wt.DWORD]
user32.MonitorFromWindow.restype = wt.HANDLE


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT),
                ("dwFlags", wt.DWORD)]


user32.GetMonitorInfoW.argtypes = [wt.HANDLE, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = wt.BOOL

GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_SYSMENU = 0x00080000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED, SWP_SHOWWINDOW = 0x4, 0x10, 0x20, 0x40


def find_window(pid):
    """Главное окно процесса (видимое, с заголовком)."""
    found = []

    def callback(hwnd, _lparam):
        owner = wt.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd) \
                and user32.GetWindowTextLengthW(hwnd) > 0:
            found.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return found[0] if found else None


def make_borderless(hwnd):
    """Убирает заголовок и рамку, растягивает окно на весь монитор.
    Возвращает True, если что-то изменилось."""
    style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
    if not style & WS_CAPTION:
        return False                      # уже без рамки (или настоящий полный экран)
    style &= ~(WS_CAPTION | WS_THICKFRAME | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
    user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style)
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(info)
    mon = user32.MonitorFromWindow(hwnd, 2)          # MONITOR_DEFAULTTONEAREST
    user32.GetMonitorInfoW(mon, ctypes.byref(info))
    r = info.rcMonitor
    user32.SetWindowPos(hwnd, None, r.left, r.top, r.right - r.left, r.bottom - r.top,
                        SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_SHOWWINDOW)
    log(f"borderless applied: {r.right - r.left}x{r.bottom - r.top} at {r.left},{r.top}")
    return True


# ---------------------------------------------------------------- Config ----
def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(**values):
    try:
        cfg = load_config()
        cfg.update(values)
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
    except Exception:
        pass


def load_fps():
    try:
        return max(FPS_MIN, min(FPS_MAX, int(load_config().get("fps", 144))))
    except Exception:
        return 144


def save_fps(fps):
    save_config(fps=fps)


# ------------------------------------------------------------------- GUI ----
# Палитра: тушь и пепел, киноварь как акцент.
BG, PANEL, FG = "#0c0b0a", "#151310", "#ece7dc"
DIM, LINE = "#7d776c", "#2b2722"
RED, RED_HI = "#b8322a", "#e0503e"
SERIF, SANS, KANJI = "Georgia", "Segoe UI", "Yu Mincho"
SLIDER_W = 340


class Slider(tk.Canvas):
    """Тонкая дорожка, красная заливка, светлая ручка и засечки пресетов."""

    def __init__(self, parent, lo, hi, value, command, marks=()):
        super().__init__(parent, width=SLIDER_W, height=36, bg=BG,
                         highlightthickness=0, cursor="hand2")
        self.lo, self.hi, self.value, self.command, self.marks = lo, hi, value, command, marks
        self.pad = 12
        self.bind("<Button-1>", self._click)
        self.bind("<B1-Motion>", self._click)
        self.redraw()

    def _x(self, value):
        return self.pad + (SLIDER_W - 2 * self.pad) * (value - self.lo) / (self.hi - self.lo)

    def _click(self, event):
        frac = min(1.0, max(0.0, (event.x - self.pad) / (SLIDER_W - 2 * self.pad)))
        self.set(round(self.lo + frac * (self.hi - self.lo)))

    def set(self, value):
        self.value = max(self.lo, min(self.hi, int(value)))
        self.redraw()
        self.command(self.value)

    def redraw(self):
        self.delete("all")
        y, x = 16, self._x(self.value)
        self.create_line(self.pad, y, SLIDER_W - self.pad, y, fill=LINE, width=3)
        for m in self.marks:
            mx = self._x(m)
            self.create_line(mx, y + 9, mx, y + 14, fill=DIM if m <= self.value else LINE)
        self.create_line(self.pad, y, x, y, fill=RED, width=3)
        self.create_oval(x - 8, y - 8, x + 8, y + 8, fill=BG, outline=FG, width=2)
        self.create_oval(x - 3, y - 3, x + 3, y + 3, fill=RED_HI, outline=RED_HI)


class Chip(tk.Label):
    """Кнопка-пресет: контур, при выборе заливается красным."""

    def __init__(self, parent, value, command):
        super().__init__(parent, text=str(value), font=(SANS, 9), cursor="hand2",
                         padx=11, pady=5, bg=BG, fg=FG, bd=0,
                         highlightthickness=1, highlightbackground=LINE)
        self.value, self.active = value, False
        self.bind("<Button-1>", lambda e: command(value))
        self.bind("<Enter>", lambda e: self._paint(hover=True))
        self.bind("<Leave>", lambda e: self._paint())

    def set_active(self, active):
        self.active = active
        self._paint()

    def _paint(self, hover=False):
        if self.active:
            self.config(bg=RED, fg=FG, highlightbackground=RED)
        else:
            self.config(bg=BG, fg=FG, highlightbackground=DIM if hover else LINE)


class Toggle(tk.Canvas):
    """Переключатель вкл/выкл."""

    def __init__(self, parent, value, command):
        super().__init__(parent, width=46, height=24, bg=BG, highlightthickness=0, cursor="hand2")
        self.value, self.command = value, command
        self.bind("<Button-1>", lambda e: self.set(not self.value))
        self.redraw()

    def set(self, value):
        self.value = bool(value)
        self.redraw()
        self.command(self.value)

    def redraw(self):
        self.delete("all")
        track = RED if self.value else LINE
        self.create_oval(1, 2, 21, 22, fill=track, outline=track)
        self.create_oval(25, 2, 45, 22, fill=track, outline=track)
        self.create_rectangle(11, 2, 35, 22, fill=track, outline=track)
        x = 34 if self.value else 12
        self.create_oval(x - 8, 4, x + 8, 20, fill=FG, outline=FG)


class App:
    def __init__(self, root):
        self.root = root
        self.game = Game()
        self.target = load_fps()
        self.borderless = bool(load_config().get("borderless", True))
        self.retry_at = 0.0

        root.title(APP_NAME)
        root.configure(bg=BG)
        root.geometry("400x640")
        root.resizable(False, False)

        # --- шапка
        tk.Label(root, text="隻狼", bg=BG, fg=FG, font=(KANJI, 30)).pack(pady=(26, 0))
        tk.Label(root, text="F P S   U N L O C K", bg=BG, fg=DIM, font=(SANS, 9)).pack(pady=(2, 0))
        tk.Frame(root, bg=RED, width=36, height=2).pack(pady=(12, 0))

        # --- статус
        card = tk.Frame(root, bg=PANEL)
        card.pack(fill="x", padx=30, pady=(24, 0))
        self.bar = tk.Frame(card, bg=LINE, width=3)
        self.bar.pack(side="left", fill="y")
        self.dot = tk.Label(card, text="●", bg=PANEL, fg=DIM, font=(SANS, 11))
        self.dot.pack(side="left", padx=(14, 8), pady=14)
        self.status = tk.Label(card, text="Игра не запущена", bg=PANEL, fg=FG, font=(SANS, 10),
                               anchor="w", justify="left", wraplength=280)
        self.status.pack(side="left", fill="x", expand=True, pady=14, padx=(0, 10))

        # --- число
        self.big = tk.Label(root, text=str(self.target), bg=BG, fg=FG, font=(SERIF, 64, "bold"))
        self.big.pack(pady=(26, 0))
        tk.Label(root, text="КАДРОВ В СЕКУНДУ", bg=BG, fg=DIM, font=(SANS, 8)).pack()

        # --- ползунок
        self.slider = Slider(root, FPS_MIN, FPS_MAX, self.target, self.on_slide, marks=PRESETS)
        self.slider.pack(pady=(18, 0))
        scale = tk.Frame(root, bg=BG, width=SLIDER_W, height=16)
        scale.pack()
        scale.pack_propagate(False)       # держим ширину дорожки, подписи уходят к краям
        tk.Label(scale, text=str(FPS_MIN), bg=BG, fg=DIM, font=(SANS, 8)).pack(side="left", padx=4)
        tk.Label(scale, text=str(FPS_MAX), bg=BG, fg=DIM, font=(SANS, 8)).pack(side="right", padx=4)

        # --- пресеты
        row = tk.Frame(root, bg=BG)
        row.pack(pady=(12, 0))
        self.chips = []
        for value in PRESETS:
            chip = Chip(row, value, self.slider.set)
            chip.pack(side="left", padx=3)
            self.chips.append(chip)
        self.mark_chips()

        # --- рамка окна
        tk.Frame(root, bg=LINE, height=1).pack(fill="x", padx=30, pady=(26, 0))
        opt = tk.Frame(root, bg=BG)
        opt.pack(fill="x", padx=30, pady=(16, 0))
        tk.Label(opt, text="Убирать рамку окна игры", bg=BG, fg=FG, font=(SANS, 10)).pack(side="left")
        Toggle(opt, self.borderless, self.on_borderless).pack(side="right")

        # --- запуск
        self.launch = tk.Label(root, text="ЗАПУСТИТЬ SEKIRO", bg=BG, fg=FG, font=(SANS, 10, "bold"),
                               cursor="hand2", pady=11, highlightthickness=1, highlightbackground=RED)
        self.launch.pack(fill="x", padx=30, pady=(24, 0))
        self.launch.bind("<Button-1>", lambda e: self.launch_game())
        self.launch.bind("<Enter>", lambda e: self.launch.config(bg=RED))
        self.launch.bind("<Leave>", lambda e: self.launch.config(bg=BG))

        self.note = tk.Label(root, text="", bg=BG, fg=DIM, font=(SANS, 8),
                             wraplength=340, justify="center")
        self.note.pack(pady=(12, 0))

        log("app started, admin=%s" % is_admin())
        self.tick()

    # --- действия
    def mark_chips(self):
        for chip in self.chips:
            chip.set_active(chip.value == self.target)

    def on_slide(self, value):
        self.target = int(value)
        self.big.config(text=str(self.target))
        self.mark_chips()
        save_fps(self.target)

    def on_borderless(self, value):
        self.borderless = value
        save_config(borderless=value)
        if not value:
            self.note.config(text="Рамка вернётся при следующем запуске игры.")

    def launch_game(self):
        try:
            os.startfile(f"steam://rungameid/{STEAM_APP_ID}")
            self.note.config(text="Запускаю через Steam…")
        except Exception:
            self.note.config(text="Не удалось открыть Steam")

    def show(self, text, on, note=""):
        self.status.config(text=text)
        self.dot.config(fg=RED_HI if on else DIM)
        self.bar.config(bg=RED if on else LINE)
        self.note.config(text=note)

    # --- основной цикл, раз в секунду
    def tick(self):
        try:
            self._tick()
        except Exception as exc:       # noqa: BLE001  (окно не должно падать)
            log(f"tick error: {exc!r}")
        self.root.after(1000, self.tick)

    def _tick(self):
        g = self.game
        pid = Game.find_pid()

        if pid is None:
            if g.pid is not None:
                g.reset()
            self.show("Игра не запущена. Запусти Sekiro, и всё подключится само.", False)
        elif g.pid != pid:
            if g.open(pid):
                threading.Thread(target=g.scan, daemon=True).start()
                self.show("Игра найдена, подключаюсь…", False)
            else:
                self.show(g.error or "Не удалось подключиться", False)
        elif g.addr is None:
            if g.scanning:
                self.show("Ищу место в памяти игры…", False)
            elif g.scan_failed:
                self.show("Жду, пока игра загрузится…", False,
                          f"Прочитано {g.read_bytes // 1048576} из {g.size // 1048576} МБ, "
                          f"ничего не найдено.\nЛог: {LOG_PATH}")
                if time.time() >= self.retry_at:
                    self.retry_at = time.time() + 3
                    threading.Thread(target=g.scan, daemon=True).start()
            else:
                self.show("Подключаюсь…", False)
        else:
            cur = g.current_fps()
            if cur is None or abs(cur - self.target) > 0.5:
                if not g.set_fps(self.target):
                    self.show("Не удалось записать значение в игру", False, f"Лог: {LOG_PATH}")
                    return
            self.show(f"Подключено · лимит {self.target} FPS", True)
            if self.borderless:
                hwnd = find_window(g.pid)
                if hwnd:
                    make_borderless(hwnd)


def main():
    if os.name != "nt":
        print("Программа работает только в Windows.")
        return
    # нужны права администратора, чтобы менять память игры
    if not is_admin() and not getattr(sys, "frozen", False):
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, f'"{os.path.abspath(__file__)}"', None, 1)
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
