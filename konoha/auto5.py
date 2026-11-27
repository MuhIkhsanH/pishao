import os
import sys
import time
import threading
import tkinter as tk
import cv2
import numpy as np
import mss
import pyautogui
from PIL import Image, ImageTk
import signal
from pynput import keyboard

# =========================
# KONFIGURASI
# =========================

# Koordinat area game
X1, Y1 = 512, 450
X2, Y2 = 853, 526

WIDTH = X2 - X1
HEIGHT = Y2 - Y1

# Ukuran tampilan
SCALE = 2

# Warna target (RGB)
WARNA_HIJAU = (118, 186, 123)   # #76BA7B - zona target
WARNA_KUNING = (229, 194, 103)  # #E5C267 - garis penanda

TOL_HIJAU = 25
TOL_KUNING = 25

MIN_AREA_HIJAU = 30
MIN_AREA_KUNING = 4

KERNEL_HIJAU = (11, 3)

# --- Kontrol otomatis ---
TOMBOL = "e"          # tahan = kuning ke kanan, lepas = ke kiri
VK_TOMBOL = 0x45      # virtual key code huruf E
SCAN_TOMBOL = 0x12    # scan code huruf E (keyboard QWERTY)
TARGET_OFFSET = 0     # 0 = pusat zona hijau (negatif geser ke kiri, positif ke kanan)
DEADZONE = 3          # px, area "tidak ngapa-ngapain" supaya tidak getar
LOOKAHEAD = 3         # prediksi posisi kuning N frame ke depan (0 = matikan)
SMOOTH_VEL = 0.5      # 0..1, makin besar makin responsif terhadap kecepatan

# --- Fase AWAL (tahan E dulu sampai kuning ke kanan) ---
HIJAU_STABIL = 3      # hijau harus terdeteksi N frame berturut-turut sebelum mulai
INIT_KANAN_PX = 15    # kuning harus melewati (pusat + N px) baru fase AWAL selesai
INIT_MAX = 8.0        # detik maksimal fase AWAL (pengaman)

# --- Kuning hilang saat fase KONTROL ---
WARMUP_MAX = 5.0      # detik maksimal menahan E saat kuning hilang di kiri

# --- Tes tombol ---
TES_DURASI = 1.5      # detik tahan E saat menekan F9

# --- Konfigurasi Siklus PNG (PyAutoGUI) ---
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IMG_LEMPAR = os.path.join(BASE_DIR, "lempar.png")
IMG_DAPAT = os.path.join(BASE_DIR, "dapat_ikan.png")
IMG_SIMPAN = os.path.join(BASE_DIR, "simpan.png")

CONFIDENCE_PNG = 0.8        # tingkat kemiripan gambar (0.7 - 0.9)
REGION_PNG = None           # None = seluruh layar, atau (x, y, w, h) agar lebih cepat
SCAN_INTERVAL = 0.08        # jeda cek gambar PNG (detik)

SPAM_DAPAT_KALI = 3         # cukup spam E 3x saat dapat_ikan.png muncul
SPAM_TEKAN_JEDA = 0.04      # durasi E ditahan per tekan (detik)
SPAM_LEPAS_JEDA = 0.05      # jeda lepas antar tekan (detik)

HIJAU_HILANG_BATAS = 6      # jumlah frame hijau hilang untuk menandai minigame selesai
TIMEOUT_TUNGGU_DAPAT = 30.0 # pengaman jika umpan tidak disambar terlalu lama
TIMEOUT_TUNGGU_SIMPAN = 8.0 # pengaman jika gagal dapat ikan (simpan.png tidak muncul)

VK_ESC = 0x1B               # virtual key code ESC
SCAN_ESC = 0x01             # scan code ESC

# Hotkey global (jalan walau window game yang aktif)
HOTKEY_TOGGLE = keyboard.Key.f8    # ON/OFF auto
HOTKEY_TES = keyboard.Key.f9       # tes tahan E sebentar
HOTKEY_QUIT = keyboard.Key.f10     # keluar

pyautogui.FAILSAFE = False


# =========================
# PENGIRIM TOMBOL (SendInput scan code di Windows)
# =========================

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_SCANCODE = 0x0008
    INPUT_KEYBOARD = 1

    ULONG_PTR = (
        ctypes.c_ulonglong
        if ctypes.sizeof(ctypes.c_void_p) == 8
        else ctypes.c_ulong
    )

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("u",)
        _fields_ = [
            ("type", wintypes.DWORD),
            ("u", _INPUTUNION),
        ]

    def kirim_tombol_kode(vk, scan, down):
        flags = KEYEVENTF_SCANCODE
        if not down:
            flags |= KEYEVENTF_KEYUP

        inp = INPUT(
            type=INPUT_KEYBOARD,
            ki=KEYBDINPUT(
                wVk=vk,
                wScan=scan,
                dwFlags=flags,
                time=0,
                dwExtraInfo=0
            )
        )
        ctypes.windll.user32.SendInput(
            1, ctypes.byref(inp), ctypes.sizeof(INPUT)
        )

    def kirim_tombol(down):
        kirim_tombol_kode(VK_TOMBOL, SCAN_TOMBOL, down)

    def tekan_sekali(vk, scan, key_fallback, durasi=0.05):
        kirim_tombol_kode(vk, scan, True)
        time.sleep(durasi)
        kirim_tombol_kode(vk, scan, False)

else:
    _kb_fallback = keyboard.Controller()

    def kirim_tombol(down):
        if down:
            _kb_fallback.press(TOMBOL)
        else:
            _kb_fallback.release(TOMBOL)

    def tekan_sekali(vk, scan, key_fallback, durasi=0.05):
        _kb_fallback.press(key_fallback)
        time.sleep(durasi)
        _kb_fallback.release(key_fallback)


# =========================
# WINDOW
# =========================

root = tk.Tk()
root.title("Auto Warna")

# Hilangkan seluruh dekorasi window
root.overrideredirect(True)

# Always on Top
root.attributes("-topmost", True)

# Ukuran dan posisi awal
root.geometry(f"{WIDTH*SCALE}x{HEIGHT*SCALE}+100+100")

# Hanya gambar, tanpa UI tambahan
display = tk.Label(root, bd=0, highlightthickness=0)
display.pack(fill="both", expand=True)

sct = mss.mss()

monitor = {
    "left": X1,
    "top": Y1,
    "width": WIDTH,
    "height": HEIGHT
}

photo = None
running = True
show_mask = False
last_frame = None
last_report = None

# State auto (kode asli)
auto_on = False          # default MATI, nyalakan dengan F8
key_down = False         # apakah tombol E sedang ditahan
want_quit = False        # diset dari thread hotkey
prev_cx = None           # posisi kuning frame sebelumnya
velocity = 0.0           # kecepatan kuning (px/frame, dihaluskan)
last_kuning_cx = None    # posisi kuning terakhir yang valid
hilang_sejak = None      # waktu kuning mulai hilang (fase KONTROL)
mode_status = "-"        # teks status untuk overlay

fase = "TUNGGU"          # TUNGGU -> AWAL -> KONTROL
hijau_count = 0          # hitung frame hijau stabil
awal_mulai = None        # waktu fase AWAL dimulai

test_until = 0.0         # waktu akhir tes tombol (F9)

# State siklus mancing penuh (PNG -> Spam 3x -> Tahan & Auto Sinkron -> PNG)
# Tahapan: CARI_LEMPAR -> TUNGGU_DAPAT -> SPAM_DAPAT -> AUTO_MINIGAME -> TUNGGU_SIMPAN
siklus_tahap = "CARI_LEMPAR"
siklus_mulai = 0.0
hijau_terlihat = False
minigame_pernah_aktif = False
hijau_hilang_count = 0

# Geser window dengan mouse
drag = {"x": 0, "y": 0}


def start_drag(event):
    drag["x"] = event.x_root - root.winfo_x()
    drag["y"] = event.y_root - root.winfo_y()


def move_window(event):
    x = event.x_root - drag["x"]
    y = event.y_root - drag["y"]
    root.geometry(f"+{x}+{y}")


display.bind("<ButtonPress-1>", start_drag)
display.bind("<B1-Motion>", move_window)


def pick_color(event):
    """Klik kanan: cetak warna RGB + koordinat piksel di bawah kursor."""
    if last_frame is None:
        return

    x = int(event.x / SCALE)
    y = int(event.y / SCALE)

    if 0 <= x < WIDTH and 0 <= y < HEIGHT:
        r, g, b = last_frame[y, x]
        print(
            f"[PICK] rel=({x},{y}) abs=({X1 + x},{Y1 + y}) "
            f"RGB=({r},{g},{b}) HEX=#{r:02X}{g:02X}{b:02X}"
        )


display.bind("<ButtonPress-3>", pick_color)


# =========================
# KONTROL TOMBOL
# =========================

def tahan_tombol():
    global key_down
    if not key_down:
        kirim_tombol(True)
        key_down = True


def lepas_tombol():
    global key_down
    if key_down:
        kirim_tombol(False)
        key_down = False


def tahan_paksa():
    """Lepas dulu lalu tekan lagi supaya game dapat event tekan baru."""
    global key_down
    try:
        kirim_tombol(False)
    except Exception:
        pass
    time.sleep(0.03)
    kirim_tombol(True)
    key_down = True


def reset_state():
    global prev_cx, velocity, last_kuning_cx, hilang_sejak, mode_status
    global fase, hijau_count, awal_mulai
    prev_cx = None
    velocity = 0.0
    last_kuning_cx = None
    hilang_sejak = None
    mode_status = "-"
    fase = "TUNGGU"
    hijau_count = 0
    awal_mulai = None


def reset_siklus():
    global siklus_tahap, siklus_mulai
    global minigame_pernah_aktif, hijau_hilang_count
    siklus_tahap = "CARI_LEMPAR"
    siklus_mulai = time.time()
    minigame_pernah_aktif = False
    hijau_hilang_count = 0


def toggle_auto():
    global auto_on
    auto_on = not auto_on
    reset_state()
    reset_siklus()
    if not auto_on:
        lepas_tombol()
    print("[AUTO]", "ON" if auto_on else "OFF")


def mulai_tes():
    global test_until
    test_until = time.time() + TES_DURASI
    print(f"[TES] tahan {TOMBOL.upper()} selama {TES_DURASI}s")


def toggle_mask(event=None):
    global show_mask
    show_mask = not show_mask
    print("[MASK]", "ON" if show_mask else "OFF")


def close(event=None):
    global running

    if not running:
        return

    running = False

    # Pastikan tombol tidak nyangkut
    try:
        lepas_tombol()
    except Exception:
        pass

    try:
        sct.close()
    except Exception:
        pass

    root.destroy()


# Shortcut (kalau window ini yang fokus)
root.bind_all("<KeyPress-q>", close)
root.bind_all("<KeyPress-Escape>", close)
root.bind_all("<Control-c>", close)
root.bind_all("<KeyPress-m>", toggle_mask)


# Hotkey global
def on_press(key):
    global want_quit
    if key == HOTKEY_TOGGLE:
        toggle_auto()
    elif key == HOTKEY_TES:
        mulai_tes()
    elif key == HOTKEY_QUIT:
        want_quit = True


listener = keyboard.Listener(on_press=on_press)
listener.daemon = True
listener.start()


# =========================
# DETEKSI GAMBAR PNG (PYAUTOGUI THREAD)
# =========================

def cek_gambar_png(path_gambar):
    """Cek apakah gambar PNG ada di layar menggunakan pyautogui."""
    if not os.path.exists(path_gambar):
        return False
    try:
        lokasi = pyautogui.locateOnScreen(
            path_gambar,
            confidence=CONFIDENCE_PNG,
            region=REGION_PNG
        )
        return lokasi is not None
    except Exception:
        return False


def worker_siklus_png():
    """Thread terpisah untuk mendeteksi PNG dan spam E 3x saat ikan menyambar."""
    global siklus_tahap, siklus_mulai
    global minigame_pernah_aktif, hijau_hilang_count, key_down

    while running:
        if not auto_on or test_until > 0:
            time.sleep(0.1)
            continue

        now = time.time()

        # 1. Cari lempar.png -> tekan E
        if siklus_tahap == "CARI_LEMPAR":
            if cek_gambar_png(IMG_LEMPAR):
                print("[SIKLUS] lempar.png terdeteksi -> tekan E")
                lepas_tombol()
                tekan_sekali(VK_TOMBOL, SCAN_TOMBOL, TOMBOL)
                siklus_tahap = "TUNGGU_DAPAT"
                siklus_mulai = time.time()
                time.sleep(0.4)
                continue

        # 2. Tunggu sampai dapat_ikan.png muncul -> masuk ke SPAM_DAPAT (3x)
        elif siklus_tahap == "TUNGGU_DAPAT":
            if cek_gambar_png(IMG_DAPAT):
                print(f"[SIKLUS] dapat_ikan.png muncul -> SPAM E {SPAM_DAPAT_KALI}x")
                reset_state()
                minigame_pernah_aktif = False
                hijau_hilang_count = 0
                siklus_tahap = "SPAM_DAPAT"
                continue

            # Pengaman jika terlalu lama menunggu ikan menyambar
            if now - siklus_mulai > TIMEOUT_TUNGGU_DAPAT:
                print("[SIKLUS] timeout tunggu dapat_ikan.png -> ulang cari lempar.png")
                siklus_tahap = "CARI_LEMPAR"
                siklus_mulai = time.time()

        # 3. Spam E 3x saja, lalu langsung serahkan ke AUTO_MINIGAME (tahan sampai sinkron)
        elif siklus_tahap == "SPAM_DAPAT":
            for i in range(SPAM_DAPAT_KALI):
                if not (running and auto_on and test_until <= 0 and siklus_tahap == "SPAM_DAPAT"):
                    break
                # Jika bar hijau sudah langsung muncul di tengah spam, hentikan spam klik
                if hijau_terlihat:
                    break

                kirim_tombol(True)
                key_down = True
                time.sleep(SPAM_TEKAN_JEDA)

                kirim_tombol(False)
                key_down = False
                if i < SPAM_DAPAT_KALI - 1 and not hijau_terlihat:
                    time.sleep(SPAM_LEPAS_JEDA)

            if auto_on and siklus_tahap == "SPAM_DAPAT":
                print("[SIKLUS] spam 3x selesai -> siap tahan E & auto sinkron")
                reset_state()
                siklus_tahap = "AUTO_MINIGAME"
                siklus_mulai = time.time()
            continue

        # 4. Saat AUTO_MINIGAME berjalan, thread PNG istirahat agar CPU fokus ke bar
        elif siklus_tahap == "AUTO_MINIGAME":
            time.sleep(0.05)
            continue

        # 5. Tunggu simpan.png muncul -> tekan ESC -> kembali ke lempar.png
        elif siklus_tahap == "TUNGGU_SIMPAN":
            if cek_gambar_png(IMG_SIMPAN):
                print("[SIKLUS] simpan.png muncul -> tekan ESC")
                time.sleep(0.15)
                tekan_sekali(VK_ESC, SCAN_ESC, keyboard.Key.esc)
                time.sleep(0.5)
                reset_siklus()
                print("[SIKLUS] kembali mencari lempar.png")
                continue

            # Pengaman: jika ikan lepas (simpan.png tidak muncul dan lempar.png sudah balik)
            if (now - siklus_mulai > 1.5 and cek_gambar_png(IMG_LEMPAR)) or (
                now - siklus_mulai > TIMEOUT_TUNGGU_SIMPAN
            ):
                print("[SIKLUS] simpan.png tidak muncul -> kembali ke lempar.png")
                reset_siklus()
                continue

        time.sleep(SCAN_INTERVAL)


png_thread = threading.Thread(target=worker_siklus_png, daemon=True)
png_thread.start()


# =========================
# ANALISIS WARNA (ORIGINAL)
# =========================

def buat_mask(frame_rgb, warna, tol):
    lower = np.clip(np.array(warna) - tol, 0, 255).astype(np.uint8)
    upper = np.clip(np.array(warna) + tol, 0, 255).astype(np.uint8)
    return cv2.inRange(frame_rgb, lower, upper)


def cari_terbesar(mask, min_area):
    """Cari objek terbesar di mask, return (x, y, w, h) atau None."""
    contours, _ = cv2.findContours(
        mask,
        cv2.RETR_EXTERNAL,
        cv2.CHAIN_APPROX_SIMPLE
    )

    best = None
    best_area = 0

    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        area = w * h
        if area >= min_area and area > best_area:
            best = (x, y, w, h)
            best_area = area

    return best


def analisis(frame_rgb):
    mask_hijau = buat_mask(frame_rgb, WARNA_HIJAU, TOL_HIJAU)
    mask_kuning = buat_mask(frame_rgb, WARNA_KUNING, TOL_KUNING)

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, KERNEL_HIJAU)
    mask_hijau_closed = cv2.morphologyEx(mask_hijau, cv2.MORPH_CLOSE, kernel)

    hijau = cari_terbesar(mask_hijau_closed, MIN_AREA_HIJAU)
    kuning = cari_terbesar(mask_kuning, MIN_AREA_KUNING)

    hasil = {
        "hijau": None,
        "kuning": None,
        "di_dalam": None,
        "offset": None,
        "valid": False,   # kuning valid = ada di band vertikal hijau
    }

    if hijau:
        x, y, w, h = hijau
        hasil["hijau"] = {
            "x1": x,
            "x2": x + w - 1,
            "cx": x + w // 2,
            "cy": y + h // 2,
            "w": w,
            "h": h,
            "rect": hijau,
        }

    if kuning:
        x, y, w, h = kuning
        hasil["kuning"] = {
            "cx": x + w // 2,
            "cy": y + h // 2,
            "w": w,
            "h": h,
            "rect": kuning,
        }

    if hasil["hijau"] and hasil["kuning"]:
        g = hasil["hijau"]
        k = hasil["kuning"]
        gy = g["rect"][1]

        hasil["di_dalam"] = g["x1"] <= k["cx"] <= g["x2"]
        hasil["offset"] = k["cx"] - g["cx"]

        # Abaikan kuning palsu yang jauh di luar band vertikal hijau
        hasil["valid"] = gy <= k["cy"] <= gy + g["h"]

    return hasil, mask_hijau, mask_kuning


# =========================
# KEPUTUSAN AUTO (ORIGINAL)
# =========================

def kontrol_auto(hasil):
    """
    TUNGGU  : menunggu hijau stabil (E dilepas)
    AWAL    : tahan E terus sampai kuning melewati pusat ke kanan
    KONTROL : tahan E kalau kuning (prediksi) di kiri target, lepas kalau di kanan
    """
    global prev_cx, velocity, last_kuning_cx, hilang_sejak, mode_status
    global fase, hijau_count, awal_mulai, test_until

    now = time.time()

    # Mode tes tombol (F9) punya prioritas
    if test_until > 0:
        if now < test_until:
            tahan_tombol()
            mode_status = "TES TOMBOL"
            return
        else:
            test_until = 0.0
            if not auto_on:
                lepas_tombol()

    if not auto_on:
        mode_status = "-"
        return

    g = hasil["hijau"]

    # Hijau hilang -> ronde selesai / belum mulai, reset ke TUNGGU
    if g is None:
        if fase != "TUNGGU" or key_down:
            lepas_tombol()
        reset_state()
        mode_status = "MENUNGGU HIJAU"
        return

    target = g["cx"] + TARGET_OFFSET

    # ---------- TUNGGU: hijau harus stabil dulu ----------
    if fase == "TUNGGU":
        hijau_count += 1
        mode_status = f"HIJAU TERDETEKSI ({hijau_count}/{HIJAU_STABIL})"
        if hijau_count >= HIJAU_STABIL:
            fase = "AWAL"
            awal_mulai = now
            tahan_paksa()   # tekan ulang supaya game dapat event baru
        return

    # ---------- AWAL: tahan E sampai kuning ke kanan ----------
    if fase == "AWAL":
        lama = now - awal_mulai

        k = hasil["kuning"] if hasil["valid"] else None
        if k is not None:
            last_kuning_cx = k["cx"]

        sudah_kanan = (
            k is not None and k["cx"] >= target + INIT_KANAN_PX
        )

        if sudah_kanan:
            fase = "KONTROL"
            hilang_sejak = None
            prev_cx = None
            velocity = 0.0
            mode_status = "AWAL SELESAI"
            # lanjut ke KONTROL di bawah
        elif lama > INIT_MAX:
            fase = "KONTROL"
            hilang_sejak = None
            prev_cx = None
            velocity = 0.0
            mode_status = "AWAL TIMEOUT"
            lepas_tombol()
            return
        else:
            posisi = f"{k['cx']}" if k else "hilang"
            mode_status = f"AWAL: TAHAN E ({lama:.1f}s) kuning={posisi}"
            tahan_tombol()
            return

    # ---------- KONTROL ----------
    # Kuning hilang / tidak valid
    if not hasil["valid"]:
        prev_cx = None
        velocity = 0.0

        if hilang_sejak is None:
            hilang_sejak = now

        lama = now - hilang_sejak
        hilang_di_kanan = (
            last_kuning_cx is not None and last_kuning_cx > target
        )

        if hilang_di_kanan:
            mode_status = "KUNING HILANG DI KANAN -> LEPAS"
            lepas_tombol()
        elif lama > WARMUP_MAX:
            mode_status = "KUNING HILANG TIMEOUT"
            lepas_tombol()
        else:
            mode_status = f"KUNING HILANG DI KIRI -> TAHAN ({lama:.1f}s)"
            tahan_tombol()
        return

    # Kuning terlihat: kontrol normal
    hilang_sejak = None
    k = hasil["kuning"]
    last_kuning_cx = k["cx"]
    mode_status = "KONTROL"

    # Hitung kecepatan kuning (dihaluskan)
    if prev_cx is not None:
        v = k["cx"] - prev_cx
        velocity = SMOOTH_VEL * v + (1 - SMOOTH_VEL) * velocity
    prev_cx = k["cx"]

    prediksi = k["cx"] + velocity * LOOKAHEAD
    error = target - prediksi   # positif = kuning perlu ke kanan

    if error > DEADZONE:
        tahan_tombol()
    elif error < -DEADZONE:
        lepas_tombol()
    # di dalam deadzone: pertahankan state terakhir (hysteresis)


def kelola_siklus_dan_auto(hasil):
    """Menjembatani tahapan PNG dengan fungsi kontrol_auto() original."""
    global siklus_tahap, siklus_mulai, hijau_terlihat
    global minigame_pernah_aktif, hijau_hilang_count

    hijau_terlihat = hasil["hijau"] is not None

    # Tes F9 tetap bisa berjalan kapan saja
    if test_until > 0:
        kontrol_auto(hasil)
        return

    if not auto_on:
        kontrol_auto(hasil)
        return

    if siklus_tahap == "AUTO_MINIGAME":
        # Begitu hijau muncul, langsung tahan E dan serahkan ke kontrol_auto (AWAL -> KONTROL)
        if hasil["hijau"] is not None:
            if not minigame_pernah_aktif:
                tahan_tombol()
            minigame_pernah_aktif = True
            hijau_hilang_count = 0
            kontrol_auto(hasil)
        else:
            kontrol_auto(hasil)
            if minigame_pernah_aktif:
                hijau_hilang_count += 1
                if hijau_hilang_count >= HIJAU_HILANG_BATAS:
                    print("[SIKLUS] minigame selesai -> tunggu simpan.png")
                    lepas_tombol()
                    reset_state()
                    siklus_tahap = "TUNGGU_SIMPAN"
                    siklus_mulai = time.time()
            elif time.time() - siklus_mulai > 6.0:
                print("[SIKLUS] bar hijau tidak muncul -> tunggu simpan.png")
                lepas_tombol()
                reset_state()
                siklus_tahap = "TUNGGU_SIMPAN"
                siklus_mulai = time.time()


# =========================
# OVERLAY
# =========================

def teks_laporan(hasil):
    baris = []

    g = hasil["hijau"]
    k = hasil["kuning"]

    if g:
        baris.append((
            f"HIJAU  x:{g['x1']}-{g['x2']} (abs {X1 + g['x1']}-{X1 + g['x2']})"
            f"  c:({g['cx']},{g['cy']})",
            (118, 255, 123)
        ))
    else:
        baris.append(("HIJAU  tidak terdeteksi", (255, 120, 120)))

    if k:
        baris.append((
            f"KUNING x:{k['cx']} (abs {X1 + k['cx']}, {Y1 + k['cy']})",
            (255, 220, 100)
        ))
    else:
        baris.append(("KUNING tidak terdeteksi", (255, 120, 120)))

    if hasil["offset"] is not None:
        status = "DI DALAM" if hasil["di_dalam"] else "DI LUAR"
        baris.append((
            f"{status}  offset: {hasil['offset']:+d}px  vel: {velocity:+.1f}",
            (255, 255, 255)
        ))

    auto_txt = "AUTO ON" if auto_on else "AUTO OFF (F8)"
    key_txt = f"{TOMBOL.upper()} DITAHAN" if key_down else f"{TOMBOL.upper()} DILEPAS"
    baris.append((
        f"{auto_txt} | {key_txt} | F9=tes",
        (120, 255, 120) if auto_on else (200, 200, 200)
    ))

    if auto_on or test_until > 0:
        if auto_on and siklus_tahap != "AUTO_MINIGAME" and test_until <= 0:
            baris.append((f"SIKLUS: {siklus_tahap}", (120, 220, 255)))
        else:
            baris.append((f"FASE: {fase} | {mode_status}", (255, 200, 120)))

    return baris


def gambar_overlay(frame_scaled, hasil):
    g = hasil["hijau"]
    k = hasil["kuning"]

    if g:
        x, y, w, h = g["rect"]
        cv2.rectangle(
            frame_scaled,
            (x * SCALE, y * SCALE),
            ((x + w) * SCALE, (y + h) * SCALE),
            (0, 255, 0),
            1
        )
        # Garis target (pusat hijau + offset)
        tx = (g["cx"] + TARGET_OFFSET) * SCALE
        cv2.line(frame_scaled, (tx, 0), (tx, HEIGHT * SCALE), (255, 255, 255), 1)

        # Garis batas "sudah ke kanan" untuk fase AWAL
        bx = (g["cx"] + TARGET_OFFSET + INIT_KANAN_PX) * SCALE
        cv2.line(frame_scaled, (bx, 0), (bx, HEIGHT * SCALE), (0, 200, 255), 1)

    if k:
        x, y, w, h = k["rect"]
        cv2.rectangle(
            frame_scaled,
            (x * SCALE, y * SCALE),
            ((x + w) * SCALE, (y + h) * SCALE),
            (255, 0, 0),
            1
        )
        cx = k["cx"] * SCALE
        cv2.line(frame_scaled, (cx, 0), (cx, HEIGHT * SCALE), (255, 0, 0), 1)

    y_text = 14
    for teks, warna in teks_laporan(hasil):
        cv2.putText(
            frame_scaled, teks, (6, y_text),
            cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 0, 0), 2, cv2.LINE_AA
        )
        cv2.putText(
            frame_scaled, teks, (6, y_text),
            cv2.FONT_HERSHEY_SIMPLEX, 0.4, warna, 1, cv2.LINE_AA
        )
        y_text += 16


def cetak_terminal(hasil):
    """Cetak ke terminal hanya saat nilai berubah."""
    global last_report

    g = hasil["hijau"]
    k = hasil["kuning"]

    laporan = (
        (g["x1"], g["x2"], g["cx"], g["cy"]) if g else None,
        (k["cx"], k["cy"]) if k else None,
        hasil["di_dalam"],
    )

    if laporan == last_report:
        return

    last_report = laporan

    bagian = []

    if g:
        bagian.append(
            f"HIJAU x={X1 + g['x1']}..{X1 + g['x2']} "
            f"pusat=({X1 + g['cx']},{Y1 + g['cy']})"
        )
    else:
        bagian.append("HIJAU -")

    if k:
        bagian.append(f"KUNING=({X1 + k['cx']},{Y1 + k['cy']})")
    else:
        bagian.append("KUNING -")

    if hasil["offset"] is not None:
        bagian.append(
            f"{'DI DALAM' if hasil['di_dalam'] else 'DI LUAR'} "
            f"offset={hasil['offset']:+d}"
        )

    print(" | ".join(bagian))


# =========================
# LOOP UTAMA
# =========================

def update_frame():
    global photo, last_frame

    if not running:
        return

    if want_quit:
        close()
        return

    try:
        screenshot = sct.grab(monitor)

        frame = np.array(screenshot)
        frame = cv2.cvtColor(
            frame,
            cv2.COLOR_BGRA2RGB
        )

        last_frame = frame

        hasil, mask_hijau, mask_kuning = analisis(frame)

        # Keputusan tombol & siklus mancing
        kelola_siklus_dan_auto(hasil)

        if show_mask:
            tampil = np.zeros_like(frame)
            tampil[mask_hijau > 0] = WARNA_HIJAU
            tampil[mask_kuning > 0] = WARNA_KUNING
        else:
            tampil = frame

        tampil = cv2.resize(
            tampil,
            (WIDTH * SCALE, HEIGHT * SCALE),
            interpolation=cv2.INTER_NEAREST if show_mask else cv2.INTER_LINEAR
        )

        gambar_overlay(tampil, hasil)
        cetak_terminal(hasil)

        image = Image.fromarray(tampil)
        photo = ImageTk.PhotoImage(image)

        display.configure(image=photo)
        display.image = photo

        root.after(5, update_frame)

    except tk.TclError:
        close()

    except Exception as error:
        print("Monitor error:", error)
        close()


# Tangani Ctrl+C dari terminal
def terminal_interrupt(signum, frame):
    close()


signal.signal(signal.SIGINT, terminal_interrupt)

# Cek ketersediaan file PNG saat startup
for nama_file, path_file in [
    ("lempar.png", IMG_LEMPAR),
    ("dapat_ikan.png", IMG_DAPAT),
    ("simpan.png", IMG_SIMPAN),
]:
    if not os.path.exists(path_file):
        print(f"[PERINGATAN] File tidak ditemukan: {path_file}")

print("F8  = ON/OFF auto mancing penuh")
print("F9  = tes tahan E sebentar (cek apakah game merespons)")
print("F10 = keluar")
print("m   = tampilan mask (saat window ini fokus)")

root.focus_force()
update_frame()

try:
    root.mainloop()
except KeyboardInterrupt:
    close()
finally:
    try:
        lepas_tombol()
    except Exception:
        pass
    try:
        sct.close()
    except Exception:
        pass
    try:
        listener.stop()
    except Exception:
        pass
