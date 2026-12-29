# ==========================================================
# ScreenTranslate - Professional Real-Time Screen Translator
# Version 2.0 - Complete Rewrite
# ==========================================================

# --- Splash Screen (must be first import) ---
try:
    import pyi_splash
    pyi_splash.update_text("Loading components...")
    splash_is_active = True
except Exception:
    # Catches ImportError (not frozen), RuntimeError (no IPC channel), KeyError
    pyi_splash = None
    splash_is_active = False

# --- Standard Library Imports ---
import tkinter as tk
from tkinter import scrolledtext, ttk, filedialog, messagebox
from collections import deque
from difflib import SequenceMatcher
import ctypes
import ctypes.wintypes
import os
import sys
import traceback
import time
import threading
import queue
import re
import platform
import subprocess

# --- Force CPU mode for ctranslate2 on all machines ---
# Must be set BEFORE ctranslate2 is ever imported. Prevents ctranslate2 from probing
# CUDA/cuDNN DLLs that crash on machines without an NVIDIA GPU.
# Users who want GPU acceleration can set CT2_FORCE_CPU=0 before launching.
os.environ.setdefault('CT2_FORCE_CPU', '1')
os.environ.setdefault('CUDA_VISIBLE_DEVICES', '-1')

# --- DLL search path fix for frozen EXE (Python 3.8+, Windows) ---
# ctranslate2 ships its own DLLs (cudnn, libiomp5md) inside its package subfolder.
# Without this, Windows can't resolve those DLLs when importing ctranslate2.
if getattr(sys, 'frozen', False) and hasattr(os, 'add_dll_directory'):
    _exe_dir = os.path.dirname(sys.executable)
    for _dll_sub in [os.path.join('_internal', 'ctranslate2'), '_internal', '']:
        _dll_path = os.path.join(_exe_dir, _dll_sub) if _dll_sub else _exe_dir
        if os.path.isdir(_dll_path):
            try:
                os.add_dll_directory(_dll_path)
            except Exception:
                pass
    # Also prepend to PATH as a fallback for older Windows DLL search
    _ct2_dll = os.path.join(_exe_dir, '_internal', 'ctranslate2')
    if os.path.isdir(_ct2_dll):
        os.environ['PATH'] = _ct2_dll + os.pathsep + os.environ.get('PATH', '')

# --- Third-Party Imports (with clear error if missing) ---
_missing_modules = []
try:
    import argostranslate.package
except Exception as _e:
    _missing_modules.append(f"argostranslate ({_e})")

# NOTE: argostranslate.translate is imported lazily inside TranslationManager
# to avoid a hard crash caused by ctranslate2 loading during the splash thread.

try:
    import pytesseract
except Exception as _e:
    _missing_modules.append(f"pytesseract ({_e})")

try:
    from PIL import Image, ImageOps, ImageFilter, ImageEnhance
except Exception as _e:
    _missing_modules.append(f"PIL/Pillow ({_e})")

try:
    import mss
except Exception as _e:
    _missing_modules.append(f"mss ({_e})")

if _missing_modules:
    import tempfile as _tmpf
    _log_dir = os.path.join(os.environ.get('LOCALAPPDATA', _tmpf.gettempdir()), 'VisualTranslate')
    os.makedirs(_log_dir, exist_ok=True)
    _msg = "Visual Translate cannot start.\n\nModuli mancanti:\n" + "\n".join(_missing_modules)
    with open(os.path.join(_log_dir, 'crash.log'), 'a', encoding='utf-8') as _f:
        _f.write(_msg + "\n")
    ctypes.windll.user32.MessageBoxW(0, _msg, "Visual Translate - Errore", 0x10)
    raise SystemExit(1)

# --- Optional: OpenCV for advanced preprocessing ---
try:
    import cv2
    import numpy as np
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False
    print("INFO: OpenCV not available. Using PIL-based preprocessing (install opencv-python-headless for better OCR).")

# ==========================================================
# CONFIGURATION & CONSTANTS
# ==========================================================

APP_NAME = "Visual Translate"
APP_VERSION = "2.0"

# --- Tesseract Path Detection ---
def _find_tesseract():
    """Find Tesseract executable in common locations."""
    candidates = []
    # Relative to script/exe (for bundled distribution)
    if getattr(sys, 'frozen', False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.join(base, '..', 'Tesseract-OCR', 'tesseract.exe'))
    candidates.append(os.path.join(base, 'Tesseract-OCR', 'tesseract.exe'))
    # Standard Windows locations
    candidates.append(r'C:\Program Files\Tesseract-OCR\tesseract.exe')
    candidates.append(r'C:\Program Files (x86)\Tesseract-OCR\tesseract.exe')
    # PATH
    for p in os.environ.get('PATH', '').split(os.pathsep):
        candidates.append(os.path.join(p, 'tesseract.exe'))
    for c in candidates:
        c = os.path.normpath(c)
        if os.path.isfile(c):
            return c
    return r'C:\Program Files\Tesseract-OCR\tesseract.exe'  # fallback

TESSERACT_PATH = _find_tesseract()

# --- OCR Configuration ---
# PSM modes: 6=uniform block, 7=single line, 11=sparse text
TESSERACT_CONFIG_BLOCK = r'--oem 3 --psm 6'      # For general screen text
TESSERACT_CONFIG_LINE = r'--oem 3 --psm 7'        # For single-line captions (Teams)
TESSERACT_CONFIG_SPARSE = r'--oem 3 --psm 11'     # For sparse text

# --- Display ---
MAX_HISTORY_DISPLAY = 20

# --- Language Defaults ---
INITIAL_SOURCE_LANG_ARGOS = 'en'
INITIAL_TARGET_LANG_ARGOS = 'it'

# --- OCR Cleanup ---
# Less aggressive: keep common punctuation, accented chars, unicode letters
OCR_CLEANUP_REGEX = r'[^\w\s.,!?;:\-\'"()\[\]%€$£@#*+/=&àèéìòùäöüßñçâêîôûëïüÿ\u00C0-\u024F]'

# --- Argos to Tesseract Language Map ---
ARGOS_TO_TESSERACT_MAP = {
    'ar': 'ara', 'az': 'aze', 'be': 'bel', 'bg': 'bul', 'bn': 'ben',
    'ca': 'cat', 'cs': 'ces', 'cy': 'cym', 'da': 'dan', 'de': 'deu',
    'el': 'ell', 'en': 'eng', 'eo': 'epo', 'es': 'spa', 'et': 'est',
    'fa': 'fas', 'fi': 'fin', 'fr': 'fra', 'ga': 'gle', 'gu': 'guj',
    'he': 'heb', 'hi': 'hin', 'hr': 'hrv', 'hu': 'hun', 'hy': 'hye',
    'id': 'ind', 'is': 'isl', 'it': 'ita', 'ja': 'jpn', 'ka': 'kat',
    'kk': 'kaz', 'km': 'khm', 'ko': 'kor', 'la': 'lat', 'lt': 'lit',
    'lv': 'lav', 'mk': 'mkd', 'mn': 'mon', 'ms': 'msa', 'mt': 'mlt',
    'nl': 'nld', 'no': 'nor', 'pl': 'pol', 'pt': 'por', 'ro': 'ron',
    'ru': 'rus', 'sk': 'slk', 'sl': 'slv', 'sq': 'sqi', 'sr': 'srp',
    'sv': 'swe', 'sw': 'swa', 'ta': 'tam', 'te': 'tel', 'th': 'tha',
    'tl': 'tgl', 'tr': 'tur', 'uk': 'ukr', 'ur': 'urd', 'uz': 'uzb',
    'vi': 'vie', 'zh': 'chi_sim',
}

# ==========================================================
# COLOR SCHEME & STYLING
# ==========================================================

class Colors:
    """Professional light theme color palette."""
    BG = '#F1F5F9'              # Main background (slate-100)
    CARD = '#FFFFFF'            # Card background
    PRIMARY = '#2563EB'         # Primary blue
    PRIMARY_HOVER = '#1D4ED8'   # Darker blue
    PRIMARY_LIGHT = '#DBEAFE'   # Light blue bg
    TEXT = '#1E293B'            # Main text (slate-800)
    TEXT_SECONDARY = '#64748B'  # Secondary text (slate-500)
    TEXT_MUTED = '#94A3B8'      # Muted text (slate-400)
    BORDER = '#E2E8F0'          # Border (slate-200)
    BORDER_FOCUS = '#93C5FD'    # Focus border
    SUCCESS = '#10B981'         # Green
    WARNING = '#F59E0B'         # Amber
    DANGER = '#EF4444'          # Red
    OCR_TEXT = '#6B7280'        # Gray for OCR label
    TRANSLATION_TEXT = '#1E40AF' # Dark blue for translation
    ACCENT = '#7C3AED'          # Purple accent
    SEPARATOR = '#CBD5E1'       # Separator line
    STATUS_BG = '#E2E8F0'       # Status bar bg


# ==========================================================
# INTERNATIONALIZATION (i18n)
# ==========================================================

ui_texts = {
    'it': {
        'window_title': f"{APP_NAME} — Traduzione ({{s_name}} → {{t_name}})",
        'loading_title': f"{APP_NAME} — Caricamento...",
        'select_lang_title': f"{APP_NAME} — Seleziona Lingue",

        # Mode Selection
        'input_mode_frame': "Sorgente di Cattura",
        'input_mode_manual': "Area Manuale",
        'input_mode_teams': "Microsoft Teams",
        'input_mode_manual_desc': "Seleziona un'area dello schermo da tradurre",
        'input_mode_teams_desc': "Rileva automaticamente i sottotitoli di Teams",

        # Language Settings
        'lang_frame': "Lingue",
        'source_lang_label': "Lingua sorgente:",
        'target_lang_label': "Traduci in:",
        'apply_lang_button': "Applica",
        'loading_lang_button': "Caricamento...",
        'install_missing_button': "Installa lingue mancanti",

        # Controls
        'save_button': "Salva",
        'change_area_button': "Cambia area",
        'pause_button': "Pausa",
        'resume_button': "Riprendi",
        'stop_button': "Chiudi",
        'clear_button': "Pulisci",

        # Settings
        'settings_frame': "Impostazioni",
        'accuracy_label': "Velocità OCR:",
        'accuracy_fast': "Veloce",
        'accuracy_accurate': "Preciso",
        'interface_language_label': "Lingua interfaccia:",

        # Status
        'status_ready': "Pronto",
        'status_paused': "In pausa",
        'status_capturing': "Cattura attiva — {mode}",
        'status_ocr_running': "Analisi testo in corso...",
        'status_translating': "Traduzione in corso...",
        'status_no_area': "Nessuna area selezionata",
        'status_teams_searching': "Ricerca finestra Teams...",
        'status_teams_found': "Finestra Teams rilevata",

        # History
        'history_original_label': "ORIGINALE ({ocr_lang})",
        'history_translation_label': "TRADUZIONE ({target_lang_name})",

        # Dialogs
        'confirm_stop_title': "Conferma chiusura",
        'confirm_stop_message': "Vuoi chiudere l'applicazione?",
        'save_history_prompt_title': "Salva cronologia",
        'save_history_prompt_message': "Salvare la cronologia prima di uscire?",
        'save_dialog_title': "Salva traduzioni",
        'text_file_filter': "File di testo",
        'all_files_filter': "Tutti i file",
        'history_empty_message': "Cronologia vuota.",
        'save_complete_title': "Salvataggio completato",
        'save_complete_message': "File salvato in:\n{filepath}",
        'save_error_title': "Errore salvataggio",
        'save_error_message': "Errore:\n{e}",
        'invalid_selection_title': "Selezione non valida",
        'invalid_selection_message': "L'area selezionata è troppo piccola.",
        'lang_error_title': "Errore lingue",
        'lang_error_message': "Selezionare lingue valide.",
        'ocr_lang_error_title': "Errore lingua OCR",
        'ocr_lang_error_message': "Lingua Tesseract '{tess_lang}' non installata.",
        'ocr_updated_title': "Lingua aggiornata",
        'ocr_updated_message': "Lingua OCR: {lang}",
        'pending_operation_title': "Operazione in corso",
        'pending_operation_message': "Attendere il completamento dell'operazione.",
        'argos_error_title': "Errore traduttore",
        'argos_critical_message': "Impossibile caricare traduttore: {s_code} → {t_code}",
        'tesseract_not_found_title': "Tesseract non trovato",
        'tesseract_not_found_message': "Tesseract non trovato in:\n{path}\n\nInstallare Tesseract OCR.",
        'tesseract_error_title': "Errore Tesseract",
        'tesseract_error_message': "Errore inizializzazione:\n{e}",
        'teams_error_title': "Errore Teams",
        'teams_not_found': "Nessuna riunione Teams attiva trovata.\n\nAssicurarsi che Teams sia aperto con una riunione attiva.\n\nPassare alla selezione manuale?",
        'critical_error_title': "Errore critico",
        'install_progress_title': "Installazione pacchetti",
        'initializing_status': "Inizializzazione...",
        'operation_complete': "Completato!",
        'install_complete_title': "Installazione completata",
        'ui_update_title': "Lingua interfaccia",
        'ui_update_message': "Lingua interfaccia aggiornata.",
    },
    'en': {
        'window_title': f"{APP_NAME} — Translation ({{s_name}} → {{t_name}})",
        'loading_title': f"{APP_NAME} — Loading...",
        'select_lang_title': f"{APP_NAME} — Select Languages",

        'input_mode_frame': "Capture Source",
        'input_mode_manual': "Manual Area",
        'input_mode_teams': "Microsoft Teams",
        'input_mode_manual_desc': "Select a screen area to translate",
        'input_mode_teams_desc': "Auto-detect Teams captions",

        'lang_frame': "Languages",
        'source_lang_label': "Source language:",
        'target_lang_label': "Translate to:",
        'apply_lang_button': "Apply",
        'loading_lang_button': "Loading...",
        'install_missing_button': "Install missing languages",

        'save_button': "Save",
        'change_area_button': "Change area",
        'pause_button': "Pause",
        'resume_button': "Resume",
        'stop_button': "Close",
        'clear_button': "Clear",

        'settings_frame': "Settings",
        'accuracy_label': "OCR Speed:",
        'accuracy_fast': "Fast",
        'accuracy_accurate': "Accurate",
        'interface_language_label': "Interface language:",

        'status_ready': "Ready",
        'status_paused': "Paused",
        'status_capturing': "Capturing — {mode}",
        'status_ocr_running': "Analyzing text...",
        'status_translating': "Translating...",
        'status_no_area': "No area selected",
        'status_teams_searching': "Searching Teams window...",
        'status_teams_found': "Teams window detected",

        'history_original_label': "ORIGINAL ({ocr_lang})",
        'history_translation_label': "TRANSLATION ({target_lang_name})",

        'confirm_stop_title': "Confirm close",
        'confirm_stop_message': "Close the application?",
        'save_history_prompt_title': "Save history",
        'save_history_prompt_message': "Save history before closing?",
        'save_dialog_title': "Save translations",
        'text_file_filter': "Text files",
        'all_files_filter': "All files",
        'history_empty_message': "History is empty.",
        'save_complete_title': "Save complete",
        'save_complete_message': "File saved to:\n{filepath}",
        'save_error_title': "Save error",
        'save_error_message': "Error:\n{e}",
        'invalid_selection_title': "Invalid selection",
        'invalid_selection_message': "Selected area is too small.",
        'lang_error_title': "Language error",
        'lang_error_message': "Please select valid languages.",
        'ocr_lang_error_title': "OCR language error",
        'ocr_lang_error_message': "Tesseract language '{tess_lang}' not installed.",
        'ocr_updated_title': "Language updated",
        'ocr_updated_message': "OCR language: {lang}",
        'pending_operation_title': "Operation in progress",
        'pending_operation_message': "Please wait for the current operation to complete.",
        'argos_error_title': "Translator error",
        'argos_critical_message': "Could not load translator: {s_code} → {t_code}",
        'tesseract_not_found_title': "Tesseract not found",
        'tesseract_not_found_message': "Tesseract not found at:\n{path}\n\nPlease install Tesseract OCR.",
        'tesseract_error_title': "Tesseract error",
        'tesseract_error_message': "Initialization error:\n{e}",
        'teams_error_title': "Teams error",
        'teams_not_found': "No active Teams meeting found.\n\nMake sure Teams is open with an active meeting.\n\nSwitch to manual selection?",
        'critical_error_title': "Critical error",
        'install_progress_title': "Installing packages",
        'initializing_status': "Initializing...",
        'operation_complete': "Complete!",
        'install_complete_title': "Installation complete",
        'ui_update_title': "Interface language",
        'ui_update_message': "Interface language updated.",
    }
}


# ==========================================================
# TEAMS WINDOW DETECTOR (using win32 API directly)
# ==========================================================

class TeamsDetector:
    """Detect Microsoft Teams meeting windows using Win32 API.
    Much faster and more reliable than pywinauto.
    Supports both classic Teams and new Teams (2024+)."""

    # Patterns that indicate a Teams meeting/call window (multilingual)
    MEETING_KEYWORDS = [
        'meeting', 'call', 'riunione', 'chiamata', 'condivisione',
        'réunion', 'appel', 'besprechung', 'anruf', 'reunión', 'llamada',
        'vergadering', 'gesprek',
        # New Teams sometimes only shows participant names or generic titles
        'microsoft teams',
    ]

    # Class names used by Teams windows
    TEAMS_CLASS_NAMES = [
        'TeamsWebView',           # New Teams (WebView2-based)
        'Chrome_WidgetWin_1',     # New Teams uses Chromium
    ]

    # Teams captions area parameters
    # New Teams (2024+): captions appear in a panel at the bottom,
    # typically occupying ~18% height, centered ~90% width.
    # The toolbar is ~48px from the bottom.
    CAPTIONS_HEIGHT_PCT = 0.20      # Bottom 20% of window
    CAPTIONS_WIDTH_PCT = 0.92       # Center 92% of width
    CAPTIONS_BOTTOM_OFFSET = 48     # Skip toolbar at bottom (px)
    CAPTIONS_MIN_HEIGHT = 60
    CAPTIONS_MAX_HEIGHT = 300
    CAPTIONS_MIN_WIDTH = 300

    @staticmethod
    def _get_window_class(hwnd, user32):
        """Get the window class name."""
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        return buf.value

    @staticmethod
    def _get_window_exe(hwnd):
        """Get the executable name of the window's process."""
        try:
            pid = ctypes.wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            # Open process to query name
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
            if handle:
                try:
                    buf = ctypes.create_unicode_buffer(512)
                    size = ctypes.wintypes.DWORD(512)
                    ctypes.windll.kernel32.QueryFullProcessImageNameW(
                        handle, 0, buf, ctypes.byref(size))
                    return os.path.basename(buf.value).lower()
                finally:
                    ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            pass
        return ""

    @staticmethod
    def find_teams_windows():
        """Find all Teams meeting/call windows. Returns list of dicts."""
        if platform.system() != "Windows":
            return []

        results = []
        user32 = ctypes.windll.user32

        def _enum_callback(hwnd, _):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return True

            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            title_lower = title.lower()

            # Method 1: Title contains "teams" + meeting keyword
            is_teams_title = 'teams' in title_lower
            is_meeting = any(kw in title_lower for kw in TeamsDetector.MEETING_KEYWORDS)

            # Method 2: Check if window belongs to ms-teams.exe or Teams.exe
            is_teams_exe = False
            if not (is_teams_title and is_meeting):
                exe_name = TeamsDetector._get_window_exe(hwnd)
                is_teams_exe = any(t in exe_name for t in ['ms-teams', 'teams.exe', 'msteams'])

            # Accept if: (title matches) OR (exe is teams AND window is large enough)
            if (is_teams_title and is_meeting) or (is_teams_exe and length > 2):
                rect = ctypes.wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                w = rect.right - rect.left
                h = rect.bottom - rect.top
                # Teams call windows are substantial in size
                if w > 400 and h > 300:
                    fg_hwnd = user32.GetForegroundWindow()
                    # Score: foreground=10, title match=5, exe match=3, size bonus
                    score = 0
                    if hwnd == fg_hwnd:
                        score += 10
                    if is_teams_title and is_meeting:
                        score += 5
                    if is_teams_exe:
                        score += 3
                    # Larger windows more likely to be the call
                    score += (w * h) / 1000000

                    results.append({
                        'hwnd': hwnd,
                        'title': title,
                        'left': rect.left,
                        'top': rect.top,
                        'right': rect.right,
                        'bottom': rect.bottom,
                        'width': w,
                        'height': h,
                        'is_foreground': hwnd == fg_hwnd,
                        'score': score,
                    })
            return True

        enum_func_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
        callback = enum_func_type(_enum_callback)
        user32.EnumWindows(callback, 0)

        # Sort by score (highest first)
        results.sort(key=lambda w: -w['score'])
        return results

    @staticmethod
    def get_captions_region(window_info):
        """Calculate the captions/subtitles region for a Teams window.

        Teams captions appear at the bottom of the call window, above the toolbar.
        They are centered and span most of the window width.
        """
        win_w = window_info['width']
        win_h = window_info['height']
        win_left = window_info['left']
        win_top = window_info['top']
        win_bottom = window_info['bottom']

        # DPI-aware toolbar offset (scale based on window size)
        toolbar_offset = TeamsDetector.CAPTIONS_BOTTOM_OFFSET
        if win_h > 1200:
            toolbar_offset = int(toolbar_offset * 1.5)  # HiDPI

        # Calculate captions area height
        cap_h = int(win_h * TeamsDetector.CAPTIONS_HEIGHT_PCT)
        cap_h = max(TeamsDetector.CAPTIONS_MIN_HEIGHT, min(TeamsDetector.CAPTIONS_MAX_HEIGHT, cap_h))

        # Calculate captions area width (centered)
        cap_w = int(win_w * TeamsDetector.CAPTIONS_WIDTH_PCT)
        cap_w = max(TeamsDetector.CAPTIONS_MIN_WIDTH, min(win_w, cap_w))

        # Position: bottom of window, offset up to skip toolbar
        cap_top = win_bottom - cap_h - toolbar_offset
        cap_top = max(win_top, cap_top)

        # Center horizontally
        side_padding = (win_w - cap_w) // 2
        cap_left = win_left + side_padding

        # Recalculate actual height after top clamping
        actual_h = win_bottom - toolbar_offset - cap_top
        actual_h = max(TeamsDetector.CAPTIONS_MIN_HEIGHT, actual_h)

        return {
            'top': cap_top,
            'left': cap_left,
            'width': cap_w,
            'height': actual_h,
        }

    @staticmethod
    def find_and_get_region():
        """Find Teams window and return captions region. Returns None if not found."""
        windows = TeamsDetector.find_teams_windows()
        if not windows:
            return None
        best = windows[0]
        region = TeamsDetector.get_captions_region(best)
        print(f"Teams window found: '{best['title']}' ({best['width']}x{best['height']}, score={best['score']:.1f})")
        print(f"Captions region: top={region['top']}, left={region['left']}, {region['width']}x{region['height']}")
        return region


# ==========================================================
# OCR ENGINE - Preprocessing & Text Extraction
# ==========================================================

class OCREngine:
    """Handles image preprocessing and Tesseract OCR."""

    @staticmethod
    def _detect_light_on_dark(gray_np):
        """Detect if image is light text on dark background.
        Uses overall mean brightness: if the image is mostly dark, it's light-on-dark."""
        overall_mean = np.mean(gray_np)
        # Dark images (mean < 127) are likely light text on dark bg
        # Also check: if more than 60% of pixels are dark (<100), it's light-on-dark
        dark_pixel_ratio = np.sum(gray_np < 100) / gray_np.size
        return overall_mean < 127 or dark_pixel_ratio > 0.60

    @staticmethod
    def preprocess_teams_cv2(img_pil, upscale_factor=3):
        """Optimized preprocessing for Teams captions (light text on dark/transparent bg).

        Teams captions are white/light text on a semi-transparent dark overlay.
        We need: upscale → grayscale → invert → threshold → clean.
        Aggressive denoising and adaptive threshold DESTROY caption text.
        """
        img = np.array(img_pil)

        # 1. Upscale 3x for small caption text
        if upscale_factor > 1:
            img = cv2.resize(img, None, fx=upscale_factor, fy=upscale_factor,
                           interpolation=cv2.INTER_CUBIC)

        # 2. Convert to grayscale
        if len(img.shape) == 3:
            gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        else:
            gray = img

        # 3. Detect if light-on-dark and invert if needed
        # Teams captions are white text on dark bg → Tesseract needs black-on-white
        if OCREngine._detect_light_on_dark(gray):
            gray = cv2.bitwise_not(gray)

        # 4. Fast bilateral filter (preserves edges, much faster than fastNlMeansDenoising)
        gray = cv2.bilateralFilter(gray, d=5, sigmaColor=40, sigmaSpace=40)

        # 5. Increase contrast with CLAHE (gentle)
        clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(4, 4))
        gray = clahe.apply(gray)

        # 6. Otsu threshold (much better than adaptive for uniform caption backgrounds)
        _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

        # 7. Light morphological cleanup — close tiny gaps in letters
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 1))
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

        # 8. Remove small noise blobs
        kernel_open = cv2.getStructuringElement(cv2.MORPH_RECT, (1, 1))
        binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, kernel_open)

        return Image.fromarray(binary)

    @staticmethod
    def preprocess_cv2(img_pil, upscale_factor=2):
        """General preprocessing using OpenCV for screen text."""
        img = np.array(img_pil)

        # 1. Upscale for better OCR (Tesseract needs ~300 DPI)
        if upscale_factor > 1:
            img = cv2.resize(img, None, fx=upscale_factor, fy=upscale_factor,
                           interpolation=cv2.INTER_CUBIC)

        # 2. Convert to grayscale
        if len(img.shape) == 3:
            gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        else:
            gray = img

        # 3. Auto-detect and invert if light text on dark bg
        if OCREngine._detect_light_on_dark(gray):
            gray = cv2.bitwise_not(gray)

        # 4. Mild denoise (reduced from h=12 to h=7)
        gray = cv2.fastNlMeansDenoising(gray, h=7, templateWindowSize=7, searchWindowSize=21)

        # 5. Increase contrast with CLAHE
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        gray = clahe.apply(gray)

        # 6. Adaptive threshold (for varied backgrounds in general screen text)
        binary = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY, 15, 4
        )

        # 7. Morphological cleanup - close small gaps in letters
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2))
        binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)

        return Image.fromarray(binary)

    @staticmethod
    def preprocess_pil(img_pil, upscale_factor=2, is_teams=False):
        """Preprocessing using PIL only (fallback when cv2 not available)."""
        # 1. Upscale
        factor = 3 if is_teams else upscale_factor
        if factor > 1:
            new_size = (img_pil.width * factor, img_pil.height * factor)
            img_pil = img_pil.resize(new_size, Image.LANCZOS)

        # 2. Convert to grayscale
        gray = img_pil.convert('L')

        # 3. Auto-detect and invert if light-on-dark
        from PIL import ImageStat
        stat = ImageStat.Stat(gray)
        mean_val = stat.mean[0] if stat.mean else 128
        if mean_val < 120:
            gray = ImageOps.invert(gray)
            stat = ImageStat.Stat(gray)
            mean_val = stat.mean[0] if stat.mean else 128

        # 4. Increase contrast
        enhancer = ImageEnhance.Contrast(gray)
        gray = enhancer.enhance(2.0 if is_teams else 1.8)

        # 5. Sharpen
        gray = gray.filter(ImageFilter.SHARPEN)

        # 6. Binarize
        threshold = int(mean_val * 0.75) if is_teams else int(mean_val * 0.85)
        binary = gray.point(lambda p: 255 if p > threshold else 0)

        return binary

    @staticmethod
    def preprocess(img_pil, upscale_factor=2, is_teams=False):
        """Preprocess image for OCR using best available method."""
        try:
            if CV2_AVAILABLE:
                if is_teams:
                    return OCREngine.preprocess_teams_cv2(img_pil, upscale_factor=3)
                else:
                    return OCREngine.preprocess_cv2(img_pil, upscale_factor)
            else:
                return OCREngine.preprocess_pil(img_pil, upscale_factor, is_teams=is_teams)
        except Exception as e:
            print(f"WARN: Preprocessing failed ({e}), using grayscale fallback")
            return img_pil.convert('L')

    @staticmethod
    def clean_text(text):
        """Clean raw OCR output."""
        if not text:
            return ""
        # Remove unwanted characters
        cleaned = re.sub(OCR_CLEANUP_REGEX, '', text, flags=re.UNICODE)
        # Normalize whitespace
        cleaned = " ".join(cleaned.split()).strip()
        return cleaned

    @staticmethod
    def extract_text(img_pil, lang='eng', mode='block', is_teams=False):
        """Run OCR on preprocessed image."""
        config = {
            'block': TESSERACT_CONFIG_BLOCK,
            'line': TESSERACT_CONFIG_LINE,
            'sparse': TESSERACT_CONFIG_SPARSE,
        }.get(mode, TESSERACT_CONFIG_BLOCK)

        # Teams captions: PSM 6 (block) works best for 1-3 lines of uniform text
        # Also disable dictionary to avoid auto-corrections on partial speech
        if is_teams:
            config = r'--oem 3 --psm 6'

        raw_text = pytesseract.image_to_string(img_pil, lang=lang, config=config)
        return OCREngine.clean_text(raw_text)


# ==========================================================
# INCREMENTAL TEXT TRACKER - Smart handling of dynamic text
# ==========================================================

class IncrementalTextTracker:
    """Tracks text changes for dynamic content like Teams captions.

    Handles four scenarios:
    1. Text growing (same speaker continues) -> update/consolidate translation
    2. Text stable (unchanged for N frames) -> skip (already displayed)
    3. Text completely different (new speaker) -> new entry
    4. Text disappeared (speaker stopped) -> finalize last entry
    5. OCR fluctuation (minor char changes) -> skip to avoid flicker

    Key insight: Teams captions are generated by speech-to-text,
    so text GROWS progressively as the speaker talks. OCR may
    also introduce minor variations between frames.
    """

    def __init__(self):
        self.buffer = ""                  # Current accumulated text
        self.stable_count = 0             # Frames with identical text
        self.last_change_time = time.time()
        self.last_action = 'skip'         # Track last action for deduplication
        self.empty_frame_count = 0        # Track consecutive empty frames

        # Tuning parameters
        self.STABILITY_FRAMES = 4         # Identical frames = already processed
        self.DISAPPEAR_FRAMES = 3         # Empty frames before finalizing
        self.SIMILARITY_THRESHOLD = 0.70  # Lower = accept more OCR variation as "same"
        self.EXTENSION_MIN_OVERLAP = 0.5  # Min % of old text that must appear in new

    def reset(self):
        self.buffer = ""
        self.stable_count = 0
        self.empty_frame_count = 0
        self.last_change_time = time.time()
        self.last_action = 'skip'

    def process(self, new_text):
        """Process new OCR text and return (action, text).

        Actions:
            'skip'        - ignore (empty, duplicate, or minor OCR noise)
            'update'      - text is growing/changing, update last translation in-place
            'new'         - completely new text, add new entry
            'final'       - text was stable and disappeared, finalize
        """
        now = time.time()

        # --- Handle empty text ---
        if not new_text:
            self.empty_frame_count += 1
            if self.buffer and self.empty_frame_count >= self.DISAPPEAR_FRAMES:
                # Text truly disappeared after several empty frames
                final_text = self.buffer
                self.buffer = ""
                self.stable_count = 0
                self.empty_frame_count = 0
                return ('final', final_text)
            return ('skip', '')

        # Got text - reset empty counter
        self.empty_frame_count = 0

        # --- Normalize for comparison ---
        new_clean = " ".join(new_text.split()).strip().lower()
        buf_clean = " ".join(self.buffer.split()).strip().lower() if self.buffer else ""

        # --- Exact same text (case-insensitive) ---
        if new_clean == buf_clean:
            self.stable_count += 1
            return ('skip', '')

        # --- Text changed ---
        if self.buffer:
            similarity = SequenceMatcher(None, buf_clean, new_clean).ratio()
            is_extension = self._is_text_extension(buf_clean, new_clean)
            is_growing = len(new_clean) > len(buf_clean)

            if is_extension:
                # Text is growing (speaker continues talking)
                self.buffer = new_text
                self.stable_count = 0
                self.last_change_time = now
                self.last_action = 'update'
                return ('update', new_text)

            elif similarity > 0.90:
                # Very minor OCR fluctuation — keep buffer, skip to avoid flicker
                # Don't update buffer to prevent drift
                self.stable_count += 1
                return ('skip', '')

            elif similarity > self.SIMILARITY_THRESHOLD:
                # Moderate similarity — text is being refined or growing
                # Update if text is longer (growing) or significantly different
                if is_growing or similarity < 0.80:
                    self.buffer = new_text
                    self.stable_count = 0
                    self.last_change_time = now
                    self.last_action = 'update'
                    return ('update', new_text)
                else:
                    # Similar length, high similarity = OCR noise
                    self.stable_count += 1
                    return ('skip', '')

            else:
                # Completely different text (new speaker or new sentence)
                self.buffer = new_text
                self.stable_count = 0
                self.last_change_time = now
                self.last_action = 'new'
                return ('new', new_text)
        else:
            # First text after empty buffer
            self.buffer = new_text
            self.stable_count = 0
            self.last_change_time = now
            self.last_action = 'new'
            return ('new', new_text)

    def _is_text_extension(self, old_text, new_text):
        """Check if new_text is old_text with more content appended.

        Handles OCR variation: the beginning of the text may have
        minor character differences between frames.
        """
        if len(new_text) <= len(old_text):
            return False

        # Direct check: new text starts with old text
        if new_text.startswith(old_text):
            return True

        # Check if old text is contained within new text
        if old_text in new_text:
            return True

        # Fuzzy check: first N chars of old text appear near start of new text
        # This handles OCR variation at the beginning
        check_len = max(5, int(len(old_text) * self.EXTENSION_MIN_OVERLAP))
        if check_len <= len(old_text):
            old_start = old_text[:check_len]
            # Check if this prefix appears in the first part of new text
            search_area = new_text[:check_len + 10]
            if old_start in search_area:
                return True

            # Even fuzzier: word-level check
            old_words = old_text.split()
            new_words = new_text.split()
            if len(new_words) > len(old_words) and len(old_words) >= 2:
                # Check if most old words appear at the start of new words
                match_count = 0
                for i, w in enumerate(old_words):
                    if i < len(new_words) and SequenceMatcher(None, w, new_words[i]).ratio() > 0.8:
                        match_count += 1
                if match_count >= len(old_words) * 0.6:
                    return True

        return False


# ==========================================================
# OCR WORKER THREAD
# ==========================================================

class OCRWorker(threading.Thread):
    """Background thread that captures screen, runs OCR, and translates."""

    def __init__(self, result_callback, status_callback):
        super().__init__(daemon=True)
        self.result_callback = result_callback   # Called with (original, translated, is_consolidation)
        self.status_callback = status_callback   # Called with status string
        self.running = True
        self.paused = True
        self.region = None
        self.tess_lang = 'eng'
        self.ocr_mode = 'block'  # 'block' or 'line'
        self.is_teams = False
        self.translator = None
        self.target_lang_code = 'it'
        self.min_text_length = 3
        self.capture_interval = 0.25  # seconds between captures
        self.text_tracker = IncrementalTextTracker()
        self._lock = threading.Lock()

    def configure(self, region=None, tess_lang=None, ocr_mode=None,
                  translator=None, target_lang=None, min_length=None,
                  interval=None, is_teams=None):
        with self._lock:
            if region is not None:
                self.region = region
            if tess_lang is not None:
                self.tess_lang = tess_lang
            if ocr_mode is not None:
                self.ocr_mode = ocr_mode
            if is_teams is not None:
                self.is_teams = is_teams
            if translator is not None:
                self.translator = translator
            if target_lang is not None:
                self.target_lang_code = target_lang
            if min_length is not None:
                self.min_text_length = min_length
            if interval is not None:
                self.capture_interval = interval

    def pause(self):
        self.paused = True

    def resume(self):
        self.paused = False

    def stop(self):
        self.running = False

    def reset_tracker(self):
        with self._lock:
            self.text_tracker.reset()

    def run(self):
        error_count = 0
        MAX_ERRORS = 15

        with mss.mss() as sct:
            while self.running:
                if self.paused or self.region is None:
                    time.sleep(0.1)
                    continue

                try:
                    # 1. Capture screenshot
                    with self._lock:
                        region = self.region
                        tess_lang = self.tess_lang
                        ocr_mode = self.ocr_mode
                        is_teams = self.is_teams
                        translator = self.translator
                        target_lang = self.target_lang_code
                        min_len = self.min_text_length
                        interval = self.capture_interval

                    if not region:
                        time.sleep(0.1)
                        continue

                    img_raw = sct.grab(region)
                    img_pil = Image.frombytes('RGB', img_raw.size, img_raw.rgb)

                    # 2. Preprocess (Teams uses specialized pipeline)
                    processed = OCREngine.preprocess(img_pil, upscale_factor=2, is_teams=is_teams)

                    # 3. OCR
                    text = OCREngine.extract_text(processed, lang=tess_lang, mode=ocr_mode, is_teams=is_teams)
                    error_count = 0

                    # Free image memory immediately (captures happen fast)
                    img_pil.close()
                    if hasattr(processed, 'close'):
                        processed.close()
                    del img_raw, img_pil, processed

                    # 4. Filter short text
                    if len(text) < min_len:
                        text = ""

                    # 5. Track changes (lock protects against reset_tracker from GUI thread)
                    with self._lock:
                        action, clean_text = self.text_tracker.process(text)

                    if action == 'skip':
                        time.sleep(interval)
                        continue

                    # 6. Translate
                    if translator and clean_text:
                        try:
                            translated = translator.translate(clean_text)
                            is_consolidation = (action == 'update')
                            # Callback to GUI thread
                            self.result_callback(
                                clean_text, translated,
                                tess_lang, target_lang,
                                is_consolidation
                            )
                        except Exception as te:
                            print(f"Translation error: {te}")

                    time.sleep(interval)

                except Exception as e:
                    error_count += 1
                    if error_count >= MAX_ERRORS:
                        print(f"FATAL: Too many OCR errors ({MAX_ERRORS}). Stopping worker.")
                        self.paused = True
                        self.status_callback("error_max_errors")
                    else:
                        print(f"OCR error ({error_count}/{MAX_ERRORS}): {e}")
                    time.sleep(1)


# ==========================================================
# ARGOS TRANSLATION MANAGEMENT
# ==========================================================

class TranslationManager:
    """Manages Argos Translate language packages and translation."""

    def __init__(self):
        self.code_to_name = {}
        self.name_to_code = {}
        self._cache_valid = False

    def load_languages(self):
        """Load all available languages (installed + online index).
        NOTE: Only uses argostranslate.package here — does NOT import argostranslate.translate
        (which loads ctranslate2). The translate module is loaded lazily in get_translator()
        AFTER the splash screen has been closed, to avoid the ctranslate2/splash thread crash.
        """
        import argostranslate.settings
        import argostranslate.package as _at_pkg

        source_codes = set()
        target_codes = set()
        found = {}
        seen = set()

        try:
            all_packages = []

            # Local packages
            try:
                installed = argostranslate.package.get_installed_packages()
                if installed:
                    all_packages.extend(installed)
            except Exception as e:
                print(f"WARN: Error loading local packages: {e}")

            # Online index
            try:
                argostranslate.package.update_package_index()
                available = argostranslate.package.get_available_packages()
                if available:
                    all_packages.extend(available)
            except ConnectionError:
                print("WARN: No internet - using local packages only.")
            except Exception as e:
                print(f"WARN: Error loading online index: {e}")

            # Extract languages
            for pkg in all_packages:
                try:
                    fc = fn = tc = tn = None
                    if hasattr(pkg, 'from_lang') and pkg.from_lang:
                        fc = getattr(pkg.from_lang, 'code', '').lower()
                        fn = getattr(pkg.from_lang, 'name', '')
                    elif hasattr(pkg, 'from_code'):
                        fc = pkg.from_code.lower()
                        fn = getattr(pkg, 'from_name', fc.upper())

                    if hasattr(pkg, 'to_lang') and pkg.to_lang:
                        tc = getattr(pkg.to_lang, 'code', '').lower()
                        tn = getattr(pkg.to_lang, 'name', '')
                    elif hasattr(pkg, 'to_code'):
                        tc = pkg.to_code.lower()
                        tn = getattr(pkg, 'to_name', tc.upper())

                    if fc and tc:
                        sig = (fc, tc)
                        if sig in seen:
                            continue
                        seen.add(sig)
                        if fc and fn:
                            source_codes.add(fc)
                            found.setdefault(fc, fn)
                        if tc and tn:
                            target_codes.add(tc)
                            found.setdefault(tc, tn)
                except Exception:
                    continue

            # Build maps
            self.code_to_name = {}
            self.name_to_code = {}
            for code, name in found.items():
                self.code_to_name[code] = name
                if name not in self.name_to_code:
                    self.name_to_code[name] = code

            source_names = sorted([n for n, c in self.name_to_code.items() if c in source_codes])
            target_names = sorted([n for n, c in self.name_to_code.items() if c in target_codes])

            print(f"Languages loaded: {len(source_names)} source, {len(target_names)} target")
            return source_names, target_names

        except Exception as e:
            print(f"CRITICAL: Error loading languages: {e}")
            traceback.print_exc()
            return [], []

    @staticmethod
    def _clear_argos_cache():
        """Clear argostranslate's lru_cache so get_installed_languages re-scans packages.
        argostranslate v1.11 uses get_installed_languages (not load_installed_languages).
        """
        try:
            import argostranslate.translate as _at
            for fn_name in ('get_installed_languages', 'load_installed_languages'):
                fn = getattr(_at, fn_name, None)
                if fn and hasattr(fn, 'cache_clear'):
                    fn.cache_clear()
        except Exception:
            pass

    def get_translator(self, from_code, to_code):
        """Get or install translator for given language pair.
        Called AFTER pyi_splash.close() so ctranslate2 loads without splash conflict.
        """
        if not from_code or not to_code:
            return None

        # Set CPU mode BEFORE importing ctranslate2 to avoid CUDA init on non-NVIDIA machines.
        # CT2_FORCE_CPU tells ctranslate2 to use CPU even if a GPU is detected.
        # We keep CUDA_VISIBLE_DEVICES=-1 as a belt-and-suspenders fallback.
        if 'CT2_FORCE_CPU' not in os.environ:
            os.environ['CT2_FORCE_CPU'] = '1'
        if 'CUDA_VISIBLE_DEVICES' not in os.environ:
            os.environ['CUDA_VISIBLE_DEVICES'] = '-1'

        # Import here — splash is already closed at this point
        try:
            import argostranslate.translate
            import argostranslate.package
        except Exception as e:
            print(f"CRITICAL: Cannot import argostranslate.translate: {e}")
            traceback.print_exc()
            return None

        # Clear cache so get_installed_languages re-scans
        self._clear_argos_cache()

        # Try loading existing installed package
        try:
            t = argostranslate.translate.get_translation_from_codes(from_code, to_code)
            if t is not None:
                print(f"Translator found: {from_code} -> {to_code}")
                return t
        except Exception as e:
            print(f"WARN: get_translation_from_codes({from_code}, {to_code}) raised: {e}")

        # Not installed yet — download and install it
        print(f"Package {from_code}->{to_code} not found locally. Trying to download...")
        try:
            try:
                argostranslate.package.update_package_index()
            except Exception as e:
                print(f"WARN: Could not update package index: {e}")

            available = argostranslate.package.get_available_packages()
            pkg = next((p for p in available
                        if getattr(p, 'from_code', '') == from_code
                        and getattr(p, 'to_code', '') == to_code), None)

            if pkg:
                path = pkg.download()
                if path:
                    argostranslate.package.install_from_path(path)
                    self._clear_argos_cache()
                    t = argostranslate.translate.get_translation_from_codes(from_code, to_code)
                    if t is not None:
                        print(f"Successfully installed and loaded: {from_code} -> {to_code}")
                        return t
            else:
                print(f"Package {from_code}->{to_code} not in available index")

            print(f"ERROR: Could not load translator {from_code} -> {to_code}")
            return None

        except Exception as e:
            print(f"ERROR installing translator {from_code}->{to_code}: {e}")
            traceback.print_exc()
            return None


# ==========================================================
# TESSERACT LANGUAGE DETECTION
# ==========================================================

def get_installed_tesseract_langs():
    """Get set of installed Tesseract language codes."""
    installed = set()

    # Method 1: Run tesseract --list-langs
    try:
        tess_dir = os.path.dirname(TESSERACT_PATH)
        tessdata = os.path.join(tess_dir, 'tessdata')
        if not os.path.isdir(tessdata):
            tessdata = tess_dir

        startupinfo = None
        if platform.system() == "Windows":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE

        result = subprocess.run(
            [TESSERACT_PATH, '--list-langs', '--tessdata-dir', tessdata],
            capture_output=True, text=True, check=True, startupinfo=startupinfo
        )
        lines = result.stdout.strip().splitlines()
        if lines and 'available' in lines[0].lower():
            for line in lines[1:]:
                lang = line.strip()
                if lang and lang != 'osd':
                    installed.add(lang)
            if installed:
                return installed
    except Exception as e:
        print(f"WARN: tesseract --list-langs failed: {e}")

    # Method 2: Scan .traineddata files
    try:
        search_dirs = [
            os.path.join(os.path.dirname(TESSERACT_PATH), 'tessdata'),
            os.path.join(os.path.dirname(TESSERACT_PATH), '..', 'tessdata'),
            r'C:\Program Files\Tesseract-OCR\tessdata',
        ]
        for d in search_dirs:
            d = os.path.normpath(d)
            if os.path.isdir(d):
                for f in os.listdir(d):
                    if f.endswith('.traineddata') and f.lower() != 'osd.traineddata':
                        installed.add(f.split('.')[0])
                if installed:
                    return installed
    except Exception:
        pass

    return installed or {'eng'}


# ==========================================================
# SCREEN AREA SELECTION (Multi-Monitor)
# ==========================================================

def select_screen_area(root):
    """Let user draw a rectangle on screen to select capture area."""
    result = {'region': None, 'cancelled': False}
    selection = {'sx': 0, 'sy': 0, 'ex': 0, 'ey': 0, 'active': False, 'rect_id': None}

    # Get total screen bounds
    try:
        with mss.mss() as sct:
            mon = sct.monitors[0]  # Combined monitor
            scr_left = mon['left']
            scr_top = mon['top']
            scr_w = mon['width']
            scr_h = mon['height']
    except Exception:
        scr_w = root.winfo_screenwidth()
        scr_h = root.winfo_screenheight()
        scr_left = 0
        scr_top = 0

    # Create overlay
    overlay = tk.Toplevel(root)
    overlay.geometry(f"{scr_w}x{scr_h}+{scr_left}+{scr_top}")
    overlay.overrideredirect(True)
    overlay.attributes('-alpha', 0.25)
    overlay.attributes('-topmost', True)
    overlay.wait_visibility()
    overlay.config(cursor="crosshair")

    canvas = tk.Canvas(overlay, bg='#1E293B', highlightthickness=0)
    canvas.pack(fill=tk.BOTH, expand=True)

    # Instruction text
    canvas.create_text(
        scr_w // 2, 40,
        text="Click and drag to select area  |  ESC to cancel",
        fill='white', font=('Segoe UI', 14, 'bold')
    )

    def on_press(event):
        selection['sx'] = event.x_root
        selection['sy'] = event.y_root
        selection['active'] = True
        if selection['rect_id']:
            canvas.delete(selection['rect_id'])
        selection['rect_id'] = canvas.create_rectangle(
            event.x, event.y, event.x, event.y,
            outline='#3B82F6', width=3, dash=(8, 4)
        )

    def on_drag(event):
        if selection['active'] and selection['rect_id']:
            # Update rectangle using canvas coords
            sx_canvas = selection['sx'] - scr_left
            sy_canvas = selection['sy'] - scr_top
            canvas.coords(selection['rect_id'], sx_canvas, sy_canvas, event.x, event.y)

    def on_release(event):
        if not selection['active']:
            return
        selection['active'] = False
        selection['ex'] = event.x_root
        selection['ey'] = event.y_root
        try:
            overlay.destroy()
        except Exception:
            pass

    def on_escape(event):
        result['cancelled'] = True
        try:
            overlay.destroy()
        except Exception:
            pass

    canvas.bind("<ButtonPress-1>", on_press)
    canvas.bind("<B1-Motion>", on_drag)
    canvas.bind("<ButtonRelease-1>", on_release)
    overlay.bind("<Escape>", on_escape)
    overlay.focus_force()
    root.wait_window(overlay)

    if result['cancelled']:
        return None

    left = min(selection['sx'], selection['ex'])
    top = min(selection['sy'], selection['ey'])
    right = max(selection['sx'], selection['ex'])
    bottom = max(selection['sy'], selection['ey'])
    w = right - left
    h = bottom - top

    if w <= 10 or h <= 10:
        return None

    return {'top': top, 'left': left, 'width': w, 'height': h}


# ==========================================================
# MAIN APPLICATION
# ==========================================================

class VisualTranslateApp:
    """Main application class."""

    INPUT_MODE_MANUAL = "manual"
    INPUT_MODE_TEAMS = "teams"

    def __init__(self, root):
        self.root = root
        self.root.withdraw()

        # --- State ---
        self.ui_lang = 'it'
        self.input_mode = self.INPUT_MODE_MANUAL
        self.is_paused = True
        self.stop_requested = False
        self.screen_region = None
        self.translator = None
        self.source_lang_code = INITIAL_SOURCE_LANG_ARGOS
        self.target_lang_code = INITIAL_TARGET_LANG_ARGOS
        self.tess_lang = ARGOS_TO_TESSERACT_MAP.get(INITIAL_SOURCE_LANG_ARGOS, 'eng')
        self.conversation_history = deque(maxlen=500)  # Bounded to prevent memory leak in long meetings
        self.display_history = deque(maxlen=MAX_HISTORY_DISPLAY)

        # --- Managers ---
        self.trans_manager = TranslationManager()
        self.ocr_worker = None

        # --- GUI refs ---
        self.window = None
        self.text_widget = None
        self.status_var = None
        self.source_lang_var = None
        self.target_lang_var = None
        self.accuracy_var = None
        self.mode_var = None
        self.widgets = {}
        self._installed_tess_langs = get_installed_tesseract_langs()

        # --- Threading ---
        self.install_thread = None
        self.install_queue = queue.Queue()
        self.gui_queue = queue.Queue()

    def _close_splash(self):
        """Close splash screen safely. Must be called before showing any dialog."""
        global splash_is_active
        if splash_is_active:
            try:
                pyi_splash.close()
            except Exception:
                pass
            splash_is_active = False

    def run(self):
        """Main entry point."""
        # 1. Verify Tesseract
        if splash_is_active:
            pyi_splash.update_text("Verifying Tesseract OCR...")

        if not os.path.isfile(TESSERACT_PATH):
            self._close_splash()
            ctypes.windll.user32.MessageBoxW(
                0,
                self._t('tesseract_not_found_message', path=TESSERACT_PATH),
                self._t('tesseract_not_found_title'),
                0x10 | 0x40000  # MB_ICONERROR | MB_TOPMOST
            )
            self.root.destroy()
            return

        try:
            pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH
            tess_version = pytesseract.get_tesseract_version()
            print(f"Tesseract OK (v{tess_version})")
        except Exception as e:
            self._close_splash()
            ctypes.windll.user32.MessageBoxW(
                0,
                self._t('tesseract_error_message', e=e),
                self._t('tesseract_error_title'),
                0x10 | 0x40000  # MB_ICONERROR | MB_TOPMOST
            )
            self.root.destroy()
            return

        # 2. Load languages (uses only argostranslate.package — no ctranslate2 here)
        if splash_is_active:
            pyi_splash.update_text("Loading available languages...")

        self.source_names, self.target_names = self.trans_manager.load_languages()

        # 3. Build GUI (still under splash)
        if splash_is_active:
            pyi_splash.update_text("Creating interface...")

        self._create_gui()

        # 4. Close splash NOW — before loading ctranslate2.
        # The splash has always_on_top=True, which would hide any error dialogs.
        # Closing it here ensures errors are visible AND avoids ctranslate2/splash thread conflict.
        self._close_splash()

        # 5. Load initial translator (imports ctranslate2 — MUST happen after splash closed)
        self.translator = self.trans_manager.get_translator(
            self.source_lang_code, self.target_lang_code
        )
        if not self.translator:
            # Write diagnostic log so user can share it
            try:
                _log_dir = os.path.join(
                    os.environ.get('LOCALAPPDATA', os.path.expanduser('~')), 'VisualTranslate')
                os.makedirs(_log_dir, exist_ok=True)
                with open(os.path.join(_log_dir, 'startup.log'), 'a', encoding='utf-8') as _f:
                    import datetime
                    _f.write(f"[{datetime.datetime.now()}] Translator {self.source_lang_code}->"
                             f"{self.target_lang_code} failed to load\n")
                    _f.write(f"  Argos packages dir: {os.environ.get('ARGOS_PACKAGES_DIR', 'default')}\n")
                    try:
                        import argostranslate.package as _p
                        pkgs = _p.get_installed_packages()
                        _f.write(f"  Installed packages: {[(getattr(p,'from_code','?'), getattr(p,'to_code','?')) for p in pkgs[:10]]}\n")
                    except Exception as _le:
                        _f.write(f"  Error listing packages: {_le}\n")
            except Exception:
                pass

            ctypes.windll.user32.MessageBoxW(
                0,
                f"Impossibile caricare il traduttore {self.source_lang_code}→{self.target_lang_code}.\n\n"
                f"Verificare che il pacchetto lingua sia installato.\n"
                f"Log: %LOCALAPPDATA%\\VisualTranslate\\startup.log",
                "Visual Translate — Errore traduttore",
                0x10 | 0x40000  # MB_ICONERROR | MB_TOPMOST
            )
            self.root.destroy()
            return

        # 6. Start OCR worker
        self.ocr_worker = OCRWorker(
            result_callback=self._on_ocr_result,
            status_callback=self._on_worker_status
        )
        self.ocr_worker.configure(
            translator=self.translator,
            tess_lang=self.tess_lang,
            target_lang=self.target_lang_code,
            ocr_mode='block'
        )
        self.ocr_worker.start()

        # 7. Initial area selection
        self.root.after(100, self._initial_selection)

        # 8. Start GUI queue processor
        self._process_gui_queue()

        # 9. Run mainloop
        self.root.mainloop()

    # --- i18n Helper ---
    def _t(self, key, **kwargs):
        """Get translated UI text."""
        texts = ui_texts.get(self.ui_lang, ui_texts['en'])
        template = texts.get(key, f"<{key}>")
        try:
            return template.format(**kwargs) if kwargs else template
        except (KeyError, IndexError):
            return template

    # --- GUI Queue (thread-safe GUI updates) ---
    def _process_gui_queue(self):
        """Process pending GUI updates from worker threads."""
        try:
            while True:
                func, args = self.gui_queue.get_nowait()
                try:
                    func(*args)
                except Exception as e:
                    print(f"GUI queue callback error: {e}")
        except queue.Empty:
            pass
        except Exception as e:
            print(f"GUI queue processing error: {e}")
        # Always reschedule unless stopping
        if not self.stop_requested:
            try:
                self.root.after(50, self._process_gui_queue)
            except Exception:
                pass

    def _gui_call(self, func, *args):
        """Schedule a function to run on the GUI thread."""
        self.gui_queue.put((func, args))

    # --- Worker Callbacks ---
    def _on_ocr_result(self, original, translated, tess_lang, target_lang, is_consolidation):
        """Called from OCR worker thread when result is ready."""
        self._gui_call(
            self._add_to_history,
            original, translated, tess_lang, target_lang, is_consolidation
        )

    def _on_worker_status(self, status):
        """Called from OCR worker for status updates."""
        self._gui_call(self._update_status_from_worker, status)

    def _update_status_from_worker(self, status):
        if status == "error_max_errors":
            self.is_paused = True
            self._update_status(self._t('status_paused') + " (OCR errors)")
            self._update_pause_button()

    # --- GUI Creation ---
    def _create_gui(self):
        """Create the professional GUI."""
        self.window = tk.Toplevel(self.root)
        self.window.title(self._t('loading_title'))
        self.window.geometry("850x750+80+40")
        self.window.minsize(750, 600)
        self.window.protocol("WM_DELETE_WINDOW", self._request_stop)

        # Configure ttk style
        self._configure_style()

        # Main container
        main_frame = ttk.Frame(self.window, style='Main.TFrame')
        main_frame.pack(fill=tk.BOTH, expand=True)

        # === HEADER ===
        header = tk.Frame(main_frame, bg=Colors.PRIMARY, height=52)
        header.pack(fill=tk.X)
        header.pack_propagate(False)

        tk.Label(
            header, text=f"  {APP_NAME}", font=('Segoe UI', 15, 'bold'),
            bg=Colors.PRIMARY, fg='white', anchor='w'
        ).pack(side=tk.LEFT, padx=8)

        tk.Label(
            header, text=f"v{APP_VERSION}  ", font=('Segoe UI', 9),
            bg=Colors.PRIMARY, fg='#93C5FD', anchor='e'
        ).pack(side=tk.RIGHT, padx=8)

        # === TOOLBAR ===
        toolbar = tk.Frame(main_frame, bg=Colors.CARD, height=44, bd=0,
                          highlightthickness=1, highlightbackground=Colors.BORDER)
        toolbar.pack(fill=tk.X)
        toolbar.pack_propagate(False)

        # UI Language selector
        tk.Label(toolbar, text="  UI:", font=('Segoe UI', 9),
                bg=Colors.CARD, fg=Colors.TEXT_SECONDARY).pack(side=tk.LEFT, padx=(8, 2))
        self.ui_lang_var = tk.StringVar(value=self.ui_lang.upper())
        ui_combo = ttk.Combobox(toolbar, textvariable=self.ui_lang_var,
                               values=['IT', 'EN'], state='readonly', width=3,
                               style='Toolbar.TCombobox')
        ui_combo.pack(side=tk.LEFT, padx=(0, 12))
        ui_combo.bind('<<ComboboxSelected>>', self._on_ui_lang_change)

        # Toolbar buttons
        btn_style = {'style': 'Toolbar.TButton'}

        self.widgets['save_btn'] = ttk.Button(
            toolbar, text=self._t('save_button'),
            command=self._save_history, **btn_style
        )
        self.widgets['save_btn'].pack(side=tk.LEFT, padx=3, pady=6)

        self.widgets['clear_btn'] = ttk.Button(
            toolbar, text=self._t('clear_button'),
            command=self._clear_history, **btn_style
        )
        self.widgets['clear_btn'].pack(side=tk.LEFT, padx=3, pady=6)

        self.widgets['install_btn'] = ttk.Button(
            toolbar, text=self._t('install_missing_button'),
            command=self._install_all_langs, **btn_style
        )
        self.widgets['install_btn'].pack(side=tk.LEFT, padx=3, pady=6)

        # Right side toolbar buttons
        self.widgets['stop_btn'] = ttk.Button(
            toolbar, text=self._t('stop_button'),
            command=self._request_stop, style='Danger.TButton'
        )
        self.widgets['stop_btn'].pack(side=tk.RIGHT, padx=(3, 8), pady=6)

        self.widgets['pause_btn'] = ttk.Button(
            toolbar, text=self._t('pause_button'),
            command=self._toggle_pause, **btn_style
        )
        self.widgets['pause_btn'].pack(side=tk.RIGHT, padx=3, pady=6)

        self.widgets['reselect_btn'] = ttk.Button(
            toolbar, text=self._t('change_area_button'),
            command=self._reselect_area, **btn_style
        )
        self.widgets['reselect_btn'].pack(side=tk.RIGHT, padx=3, pady=6)

        # === CONTENT AREA ===
        content = ttk.Frame(main_frame, style='Main.TFrame')
        content.pack(fill=tk.BOTH, expand=True, padx=12, pady=8)

        # --- Top row: Mode + Languages side by side ---
        top_row = ttk.Frame(content, style='Main.TFrame')
        top_row.pack(fill=tk.X, pady=(0, 6))
        top_row.columnconfigure(0, weight=1)
        top_row.columnconfigure(1, weight=2)

        # --- Mode Selection Card ---
        mode_card = tk.Frame(top_row, bg=Colors.CARD, bd=0,
                            highlightthickness=1, highlightbackground=Colors.BORDER)
        mode_card.grid(row=0, column=0, sticky='nsew', padx=(0, 4))

        tk.Label(mode_card, text=self._t('input_mode_frame'),
                font=('Segoe UI', 10, 'bold'), bg=Colors.CARD, fg=Colors.TEXT,
                anchor='w').pack(fill=tk.X, padx=12, pady=(10, 4))

        self.mode_var = tk.StringVar(value=self.input_mode)

        mode_options = ttk.Frame(mode_card, style='Card.TFrame')
        mode_options.pack(fill=tk.X, padx=12, pady=(0, 10))

        manual_rb = ttk.Radiobutton(
            mode_options, text=self._t('input_mode_manual'),
            variable=self.mode_var, value=self.INPUT_MODE_MANUAL,
            style='Card.TRadiobutton'
        )
        manual_rb.pack(anchor='w', pady=2)
        self.widgets['manual_rb'] = manual_rb

        teams_rb = ttk.Radiobutton(
            mode_options, text=self._t('input_mode_teams'),
            variable=self.mode_var, value=self.INPUT_MODE_TEAMS,
            style='Card.TRadiobutton'
        )
        teams_rb.pack(anchor='w', pady=2)
        self.widgets['teams_rb'] = teams_rb
        if platform.system() != "Windows":
            teams_rb.configure(state=tk.DISABLED)

        self.mode_var.trace_add("write", self._on_mode_change)

        # --- Language Card ---
        lang_card = tk.Frame(top_row, bg=Colors.CARD, bd=0,
                            highlightthickness=1, highlightbackground=Colors.BORDER)
        lang_card.grid(row=0, column=1, sticky='nsew', padx=(4, 0))

        tk.Label(lang_card, text=self._t('lang_frame'),
                font=('Segoe UI', 10, 'bold'), bg=Colors.CARD, fg=Colors.TEXT,
                anchor='w').pack(fill=tk.X, padx=12, pady=(10, 4))

        lang_inner = tk.Frame(lang_card, bg=Colors.CARD)
        lang_inner.pack(fill=tk.X, padx=12, pady=(0, 10))
        lang_inner.columnconfigure(1, weight=1)

        # Source language
        tk.Label(lang_inner, text=self._t('source_lang_label'),
                font=('Segoe UI', 9), bg=Colors.CARD, fg=Colors.TEXT_SECONDARY
                ).grid(row=0, column=0, sticky='w', padx=(0, 6), pady=3)

        self.source_lang_var = tk.StringVar()
        initial_s = self.trans_manager.code_to_name.get(self.source_lang_code, '')
        if initial_s and initial_s in self.source_names:
            self.source_lang_var.set(initial_s)
        elif self.source_names:
            self.source_lang_var.set(self.source_names[0])

        src_combo = ttk.Combobox(lang_inner, textvariable=self.source_lang_var,
                                values=self.source_names, state='readonly', width=22)
        src_combo.grid(row=0, column=1, sticky='ew', padx=2, pady=3)
        self.widgets['src_combo'] = src_combo

        # Target language
        tk.Label(lang_inner, text=self._t('target_lang_label'),
                font=('Segoe UI', 9), bg=Colors.CARD, fg=Colors.TEXT_SECONDARY
                ).grid(row=1, column=0, sticky='w', padx=(0, 6), pady=3)

        self.target_lang_var = tk.StringVar()
        initial_t = self.trans_manager.code_to_name.get(self.target_lang_code, '')
        if initial_t and initial_t in self.target_names:
            self.target_lang_var.set(initial_t)
        elif self.target_names:
            self.target_lang_var.set(self.target_names[0])

        tgt_combo = ttk.Combobox(lang_inner, textvariable=self.target_lang_var,
                                values=self.target_names, state='readonly', width=22)
        tgt_combo.grid(row=1, column=1, sticky='ew', padx=2, pady=3)
        self.widgets['tgt_combo'] = tgt_combo

        # Apply button
        self.widgets['apply_btn'] = ttk.Button(
            lang_inner, text=self._t('apply_lang_button'),
            command=self._apply_languages, style='Accent.TButton', width=10
        )
        self.widgets['apply_btn'].grid(row=0, column=2, rowspan=2, padx=(8, 0), pady=3, sticky='ns')

        # --- Settings Row ---
        settings_row = tk.Frame(content, bg=Colors.CARD, bd=0,
                               highlightthickness=1, highlightbackground=Colors.BORDER)
        settings_row.pack(fill=tk.X, pady=(0, 6))

        settings_inner = tk.Frame(settings_row, bg=Colors.CARD)
        settings_inner.pack(fill=tk.X, padx=12, pady=8)

        tk.Label(settings_inner, text=self._t('accuracy_label'),
                font=('Segoe UI', 9), bg=Colors.CARD, fg=Colors.TEXT_SECONDARY
                ).pack(side=tk.LEFT, padx=(0, 6))

        tk.Label(settings_inner, text=self._t('accuracy_fast'),
                font=('Segoe UI', 8), bg=Colors.CARD, fg=Colors.TEXT_MUTED
                ).pack(side=tk.LEFT)

        self.accuracy_var = tk.IntVar(value=5)
        accuracy_scale = ttk.Scale(
            settings_inner, from_=1, to=10, orient=tk.HORIZONTAL,
            variable=self.accuracy_var, style='Custom.Horizontal.TScale',
            length=200, command=self._on_accuracy_change
        )
        accuracy_scale.pack(side=tk.LEFT, padx=4)

        tk.Label(settings_inner, text=self._t('accuracy_accurate'),
                font=('Segoe UI', 8), bg=Colors.CARD, fg=Colors.TEXT_MUTED
                ).pack(side=tk.LEFT)

        # === TRANSLATION OUTPUT ===
        output_frame = tk.Frame(content, bg=Colors.CARD, bd=0,
                               highlightthickness=1, highlightbackground=Colors.BORDER)
        output_frame.pack(fill=tk.BOTH, expand=True)

        self.text_widget = scrolledtext.ScrolledText(
            output_frame, wrap=tk.WORD, font=('Segoe UI', 10),
            bg=Colors.CARD, fg=Colors.TEXT, relief=tk.FLAT, bd=0,
            padx=14, pady=10, spacing1=2, spacing3=2,
            insertbackground=Colors.TEXT, selectbackground=Colors.PRIMARY_LIGHT
        )
        self.text_widget.pack(fill=tk.BOTH, expand=True)

        # Configure text tags
        self.text_widget.tag_config('ocr_label',
            foreground=Colors.OCR_TEXT, font=('Segoe UI', 8, 'bold'))
        self.text_widget.tag_config('ocr_text',
            foreground=Colors.TEXT_SECONDARY, font=('Segoe UI', 10))
        self.text_widget.tag_config('trad_label',
            foreground=Colors.TRANSLATION_TEXT, font=('Segoe UI', 8, 'bold'))
        self.text_widget.tag_config('trad_text',
            foreground=Colors.TEXT, font=('Segoe UI', 10, 'bold'))
        self.text_widget.tag_config('separator',
            foreground=Colors.SEPARATOR, font=('Segoe UI', 6))
        self.text_widget.tag_config('timestamp',
            foreground=Colors.TEXT_MUTED, font=('Segoe UI', 7))

        self.text_widget.configure(state='disabled')

        # === STATUS BAR ===
        status_bar = tk.Frame(main_frame, bg=Colors.STATUS_BG, height=28)
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)
        status_bar.pack_propagate(False)

        self.status_var = tk.StringVar(value=self._t('status_ready'))
        tk.Label(
            status_bar, textvariable=self.status_var,
            font=('Segoe UI', 9), bg=Colors.STATUS_BG, fg=Colors.TEXT_SECONDARY,
            anchor='w'
        ).pack(side=tk.LEFT, padx=12)

        self.mode_status_var = tk.StringVar(value="")
        tk.Label(
            status_bar, textvariable=self.mode_status_var,
            font=('Segoe UI', 9), bg=Colors.STATUS_BG, fg=Colors.TEXT_MUTED,
            anchor='e'
        ).pack(side=tk.RIGHT, padx=12)

        # Update title
        self._update_title()

    def _configure_style(self):
        """Configure ttk styles for professional look."""
        style = ttk.Style()
        style.theme_use('clam')

        # Frames
        style.configure('Main.TFrame', background=Colors.BG)
        style.configure('Card.TFrame', background=Colors.CARD)

        # Labels
        style.configure('TLabel', background=Colors.BG, foreground=Colors.TEXT,
                        font=('Segoe UI', 10))

        # Buttons
        style.configure('Toolbar.TButton',
                        font=('Segoe UI', 9),
                        padding=(10, 4))
        style.map('Toolbar.TButton',
                  background=[('active', Colors.PRIMARY_LIGHT), ('!active', Colors.CARD)],
                  foreground=[('active', Colors.PRIMARY), ('!active', Colors.TEXT)])

        style.configure('Accent.TButton',
                        font=('Segoe UI', 9, 'bold'),
                        padding=(12, 4),
                        background=Colors.PRIMARY,
                        foreground='white')
        style.map('Accent.TButton',
                  background=[('active', Colors.PRIMARY_HOVER), ('!active', Colors.PRIMARY)],
                  foreground=[('active', 'white'), ('!active', 'white')])

        style.configure('Danger.TButton',
                        font=('Segoe UI', 9),
                        padding=(10, 4))
        style.map('Danger.TButton',
                  background=[('active', Colors.DANGER), ('!active', Colors.CARD)],
                  foreground=[('active', 'white'), ('!active', Colors.DANGER)])

        # Radiobuttons
        style.configure('Card.TRadiobutton',
                        background=Colors.CARD, foreground=Colors.TEXT,
                        font=('Segoe UI', 9))

        # Combobox
        style.configure('Toolbar.TCombobox', font=('Segoe UI', 9))

        # Scale
        style.configure('Custom.Horizontal.TScale',
                        background=Colors.CARD,
                        troughcolor=Colors.BORDER)

    # --- Status Updates ---
    def _update_status(self, text):
        if self.status_var:
            self.status_var.set(f"  {text}")

    def _update_title(self):
        if not self.window:
            return
        s_name = self.source_lang_var.get() if self.source_lang_var else ""
        t_name = self.target_lang_var.get() if self.target_lang_var else ""
        if s_name and t_name:
            self.window.title(self._t('window_title', s_name=s_name, t_name=t_name))
        else:
            self.window.title(self._t('select_lang_title'))

    def _update_pause_button(self):
        btn = self.widgets.get('pause_btn')
        if btn:
            text = self._t('resume_button') if self.is_paused else self._t('pause_button')
            btn.configure(text=text)

    # --- Mode Change ---
    def _on_mode_change(self, *args):
        new_mode = self.mode_var.get()
        if new_mode == self.input_mode:
            return

        old_mode = self.input_mode
        self.input_mode = new_mode

        # Pause while switching
        if not self.is_paused:
            self._toggle_pause()

        # Clear state
        self._reset_state()

        if new_mode == self.INPUT_MODE_TEAMS:
            self.root.after(100, self._start_teams_detection)
        else:
            self.root.after(100, self._start_manual_selection)

    # --- Area Selection ---
    def _initial_selection(self):
        if self.input_mode == self.INPUT_MODE_TEAMS:
            self._start_teams_detection()
        else:
            self._start_manual_selection()

    def _start_manual_selection(self):
        self._update_status(self._t('status_no_area'))

        # Hide window during selection
        if self.window and self.window.winfo_exists():
            self.window.withdraw()
            self.root.update()
            time.sleep(0.1)

        region = select_screen_area(self.root)

        # Show window again
        if self.window and self.window.winfo_exists():
            self.window.deiconify()
            self.window.lift()
            self.window.focus_force()

        if region:
            self.screen_region = region
            self.ocr_worker.configure(region=region, ocr_mode='block', is_teams=False, interval=0.25)
            self.ocr_worker.reset_tracker()
            self._update_status(self._t('status_capturing', mode=self._t('input_mode_manual')))
            self.mode_status_var.set(f"Area: {region['width']}x{region['height']}")
            if self.is_paused:
                self._toggle_pause()
        else:
            self._update_status(self._t('status_no_area'))
            if not self.is_paused:
                self._toggle_pause()

    def _start_teams_detection(self):
        self._update_status(self._t('status_teams_searching'))

        # Run detection in background thread to avoid freezing GUI
        def _detect():
            region = TeamsDetector.find_and_get_region()
            self._gui_call(self._on_teams_detection_result, region)

        threading.Thread(target=_detect, daemon=True).start()

    def _on_teams_detection_result(self, region):
        """Handle Teams detection result on GUI thread."""
        if region:
            self.screen_region = region
            # Teams: use block mode with specialized preprocessing pipeline
            self.ocr_worker.configure(
                region=region, ocr_mode='block', is_teams=True,
                interval=0.35  # Slightly slower for Teams to reduce OCR flickering
            )
            self.ocr_worker.reset_tracker()
            self._update_status(self._t('status_capturing', mode='Teams'))
            self.mode_status_var.set(self._t('status_teams_found'))
            if self.is_paused:
                self._toggle_pause()

            # Start periodic re-detection (Teams window may move/resize)
            self._schedule_teams_redetection()
        else:
            # Ask to switch to manual
            parent = self.window if self.window else self.root
            switch = messagebox.askyesno(
                self._t('teams_error_title'),
                self._t('teams_not_found'),
                parent=parent
            )
            if switch:
                self.input_mode = self.INPUT_MODE_MANUAL
                self.mode_var.set(self.INPUT_MODE_MANUAL)
                self.root.after(100, self._start_manual_selection)
            else:
                self._update_status(self._t('status_no_area'))

    def _schedule_teams_redetection(self):
        """Periodically re-detect Teams window position (handles resize/move)."""
        if self.stop_requested or self.input_mode != self.INPUT_MODE_TEAMS:
            return
        if self.is_paused:
            # Check again later if paused
            self.root.after(10000, self._schedule_teams_redetection)
            return

        def _redetect():
            region = TeamsDetector.find_and_get_region()
            if region and not self.stop_requested:
                self._gui_call(self._on_teams_redetection, region)

        threading.Thread(target=_redetect, daemon=True).start()
        # Re-check every 15 seconds
        self.root.after(15000, self._schedule_teams_redetection)

    def _on_teams_redetection(self, region):
        """Update capture region if Teams window moved/resized."""
        if self.input_mode != self.INPUT_MODE_TEAMS or self.stop_requested:
            return
        old = self.screen_region
        if old and region:
            # Only update if position changed significantly (>10px)
            if (abs(old.get('top', 0) - region['top']) > 10 or
                abs(old.get('left', 0) - region['left']) > 10 or
                abs(old.get('width', 0) - region['width']) > 10 or
                abs(old.get('height', 0) - region['height']) > 10):
                self.screen_region = region
                self.ocr_worker.configure(region=region)
                print(f"Teams region updated: {region}")

    def _reselect_area(self):
        if not self.is_paused:
            self._toggle_pause()
        self._reset_state()

        if self.input_mode == self.INPUT_MODE_TEAMS:
            self.root.after(50, self._start_teams_detection)
        else:
            self.root.after(50, self._start_manual_selection)

    # --- Pause/Stop ---
    def _toggle_pause(self):
        self.is_paused = not self.is_paused
        self._update_pause_button()

        if self.ocr_worker:
            if self.is_paused:
                self.ocr_worker.pause()
                self._update_status(self._t('status_paused'))
            else:
                self.ocr_worker.resume()
                mode_text = 'Teams' if self.input_mode == self.INPUT_MODE_TEAMS else self._t('input_mode_manual')
                self._update_status(self._t('status_capturing', mode=mode_text))

    def _request_stop(self):
        parent = self.window if self.window and self.window.winfo_exists() else self.root
        if not messagebox.askyesno(
            self._t('confirm_stop_title'),
            self._t('confirm_stop_message'),
            parent=parent
        ):
            return

        # Ask to save
        if self.conversation_history:
            save = messagebox.askyesnocancel(
                self._t('save_history_prompt_title'),
                self._t('save_history_prompt_message'),
                parent=parent
            )
            if save is None:  # Cancel
                return
            if save:
                self._save_history()

        self.stop_requested = True
        if self.ocr_worker:
            self.ocr_worker.stop()
        if self.window:
            self.window.destroy()
        self.root.destroy()

    # --- State Reset ---
    def _reset_state(self):
        self.screen_region = None
        self.conversation_history.clear()
        self.display_history.clear()
        if self.ocr_worker:
            self.ocr_worker.configure(region=None)
            self.ocr_worker.reset_tracker()
        self._full_refresh_display()

    # --- Language Management ---
    def _apply_languages(self):
        src_name = self.source_lang_var.get()
        tgt_name = self.target_lang_var.get()
        src_code = self.trans_manager.name_to_code.get(src_name)
        tgt_code = self.trans_manager.name_to_code.get(tgt_name)

        if not src_code or not tgt_code:
            messagebox.showerror(self._t('lang_error_title'),
                                self._t('lang_error_message'),
                                parent=self.window)
            return

        # Check Tesseract language
        tess_lang = ARGOS_TO_TESSERACT_MAP.get(src_code, src_code)
        if tess_lang not in self._installed_tess_langs:
            if src_code in self._installed_tess_langs:
                tess_lang = src_code
            else:
                messagebox.showerror(
                    self._t('ocr_lang_error_title'),
                    self._t('ocr_lang_error_message', tess_lang=tess_lang),
                    parent=self.window
                )
                return

        # Check if anything changed
        if src_code == self.source_lang_code and tgt_code == self.target_lang_code:
            return

        # Disable button during loading
        apply_btn = self.widgets.get('apply_btn')
        if apply_btn:
            apply_btn.configure(state=tk.DISABLED, text=self._t('loading_lang_button'))

        self.window.config(cursor="watch")

        # Install/load in background
        def _worker():
            t = self.trans_manager.get_translator(src_code, tgt_code)
            self.install_queue.put(('lang_result', t, src_code, tgt_code, tess_lang))

        threading.Thread(target=_worker, daemon=True).start()
        self.root.after(200, self._check_lang_install)

    def _check_lang_install(self):
        try:
            msg = self.install_queue.get_nowait()
            if msg[0] == 'lang_result':
                _, translator, src_code, tgt_code, tess_lang = msg
                apply_btn = self.widgets.get('apply_btn')

                if translator:
                    self.translator = translator
                    self.source_lang_code = src_code
                    self.target_lang_code = tgt_code
                    self.tess_lang = tess_lang

                    if self.ocr_worker:
                        self.ocr_worker.configure(
                            translator=translator,
                            tess_lang=tess_lang,
                            target_lang=tgt_code
                        )
                        self.ocr_worker.reset_tracker()

                    self._update_title()
                    messagebox.showinfo(
                        self._t('ocr_updated_title'),
                        f"{self.source_lang_var.get()} → {self.target_lang_var.get()}",
                        parent=self.window
                    )
                else:
                    messagebox.showerror(
                        self._t('argos_error_title'),
                        self._t('argos_critical_message', s_code=src_code, t_code=tgt_code),
                        parent=self.window
                    )
                    # Restore previous selection
                    prev_s = self.trans_manager.code_to_name.get(self.source_lang_code, '')
                    prev_t = self.trans_manager.code_to_name.get(self.target_lang_code, '')
                    if prev_s:
                        self.source_lang_var.set(prev_s)
                    if prev_t:
                        self.target_lang_var.set(prev_t)

                if apply_btn:
                    apply_btn.configure(state=tk.NORMAL, text=self._t('apply_lang_button'))
                self.window.config(cursor="")

        except queue.Empty:
            self.root.after(200, self._check_lang_install)

    def _install_all_langs(self):
        """Install all missing Argos language packages."""
        btn = self.widgets.get('install_btn')
        if btn:
            btn.configure(state=tk.DISABLED)

        # Create progress window
        progress_win = tk.Toplevel(self.window)
        progress_win.title(self._t('install_progress_title'))
        progress_win.geometry("500x180+200+200")
        progress_win.resizable(False, False)
        progress_win.transient(self.window)
        progress_win.grab_set()

        status_var = tk.StringVar(value=self._t('initializing_status'))
        pkg_var = tk.StringVar(value="")

        tk.Label(progress_win, textvariable=status_var,
                font=('Segoe UI', 10), wraplength=460).pack(pady=(15, 5), padx=15)
        progress_bar = ttk.Progressbar(progress_win, orient='horizontal',
                                       mode='determinate', length=460)
        progress_bar.pack(pady=8, padx=15)
        tk.Label(progress_win, textvariable=pkg_var,
                font=('Segoe UI', 9), wraplength=460).pack(pady=5, padx=15)

        progress_q = queue.Queue()

        def _worker():
            try:
                try:
                    argostranslate.package.update_package_index()
                except Exception:
                    pass

                available = argostranslate.package.get_available_packages()
                installed = argostranslate.package.get_installed_packages()
                installed_set = set()
                for p in installed:
                    fc = getattr(p, 'from_code', getattr(getattr(p, 'from_lang', None), 'code', None))
                    tc = getattr(p, 'to_code', getattr(getattr(p, 'to_lang', None), 'code', None))
                    if fc and tc:
                        installed_set.add((fc.lower(), tc.lower()))

                to_install = [p for p in available
                             if hasattr(p, 'from_code') and hasattr(p, 'to_code')
                             and (p.from_code.lower(), p.to_code.lower()) not in installed_set]

                total = len(to_install)
                progress_q.put(('total', total))

                if total == 0:
                    progress_q.put(('done', 0, 0))
                    return

                success = errors = 0
                for i, pkg in enumerate(to_install):
                    name = f"{getattr(pkg, 'from_name', pkg.from_code)} → {getattr(pkg, 'to_name', pkg.to_code)}"
                    progress_q.put(('progress', i, total, name))
                    try:
                        path = pkg.download()
                        if path:
                            argostranslate.package.install_from_path(path)
                            success += 1
                        else:
                            errors += 1
                    except Exception:
                        errors += 1
                    time.sleep(0.05)

                progress_q.put(('done', success, errors))
            except Exception as e:
                progress_q.put(('error', str(e)))

        threading.Thread(target=_worker, daemon=True).start()

        def _check_progress():
            try:
                while True:
                    msg = progress_q.get_nowait()
                    if msg[0] == 'total':
                        progress_bar.configure(maximum=max(1, msg[1]))
                        if msg[1] == 0:
                            status_var.set(self._t('operation_complete'))
                    elif msg[0] == 'progress':
                        i, total, name = msg[1], msg[2], msg[3]
                        status_var.set(f"{i+1}/{total}")
                        pkg_var.set(name)
                        progress_bar.configure(value=i+1)
                    elif msg[0] == 'done':
                        s, e = msg[1], msg[2]
                        status_var.set(self._t('operation_complete'))
                        pkg_var.set(f"OK: {s}, Errors: {e}")
                        progress_bar.configure(value=progress_bar['maximum'])
                        messagebox.showinfo(self._t('install_complete_title'),
                                          f"Installed: {s}, Errors: {e}",
                                          parent=progress_win)
                        if progress_win.winfo_exists():
                            progress_win.destroy()
                        if btn:
                            btn.configure(state=tk.NORMAL)
                        # Refresh language lists
                        self.source_names, self.target_names = self.trans_manager.load_languages()
                        self.widgets['src_combo']['values'] = self.source_names
                        self.widgets['tgt_combo']['values'] = self.target_names
                        return
                    elif msg[0] == 'error':
                        messagebox.showerror(self._t('critical_error_title'),
                                           msg[1], parent=progress_win)
                        if progress_win.winfo_exists():
                            progress_win.destroy()
                        if btn:
                            btn.configure(state=tk.NORMAL)
                        return
            except queue.Empty:
                pass
            if progress_win.winfo_exists():
                progress_win.after(300, _check_progress)
            else:
                if btn:
                    btn.configure(state=tk.NORMAL)

        progress_win.after(200, _check_progress)

    # --- Settings ---
    def _on_accuracy_change(self, value=None):
        level = self.accuracy_var.get()
        # Map 1-10 to OCR parameters
        proportion = (level - 1) / 9.0

        # Capture interval: fast(0.15s) to slow(1.2s)
        interval = 0.15 + proportion * 1.05
        # Min text length: 2 to 8
        min_len = max(2, int(2 + proportion * 6))

        if self.ocr_worker:
            self.ocr_worker.configure(min_length=min_len, interval=interval)

    def _on_ui_lang_change(self, event=None):
        new_lang = self.ui_lang_var.get().lower()
        if new_lang != self.ui_lang:
            self.ui_lang = new_lang
            self._refresh_all_texts()

    def _refresh_all_texts(self):
        """Refresh all UI texts after language change."""
        try:
            self._update_title()

            # Toolbar buttons
            for key, text_key in [
                ('save_btn', 'save_button'), ('clear_btn', 'clear_button'),
                ('stop_btn', 'stop_button'), ('install_btn', 'install_missing_button'),
                ('reselect_btn', 'change_area_button'),
            ]:
                w = self.widgets.get(key)
                if w:
                    w.configure(text=self._t(text_key))

            # Pause button (dynamic text)
            self._update_pause_button()

            # Radiobuttons
            w = self.widgets.get('manual_rb')
            if w:
                w.configure(text=self._t('input_mode_manual'))
            w = self.widgets.get('teams_rb')
            if w:
                w.configure(text=self._t('input_mode_teams'))

        except tk.TclError:
            pass

    # --- History Management ---
    def _add_to_history(self, original, translated, ocr_lang, target_lang, is_consolidation):
        """Add or consolidate a translation entry."""
        original = " ".join(original.split()).strip()
        translated = " ".join(translated.split()).strip()
        timestamp = time.strftime("%H:%M:%S")
        entry = (original, translated, ocr_lang, target_lang, timestamp)

        if is_consolidation and self.display_history:
            # Replace last entry (text is growing)
            try:
                self.display_history.pop()
                if self.conversation_history:
                    self.conversation_history.pop()
            except IndexError:
                pass
            self.display_history.append(entry)
            self.conversation_history.append(entry)
            # Smart update: only replace last entry instead of full redraw
            self._update_last_entry(entry)
        else:
            self.display_history.append(entry)
            self.conversation_history.append(entry)
            # Append new entry (fast, no flicker)
            self._append_entry(entry, is_first=(len(self.display_history) == 1))

    def _format_entry_text(self, entry):
        """Format a single history entry for display."""
        orig, trad, o_lang, t_code = entry[0], entry[1], entry[2], entry[3]
        ts = entry[4] if len(entry) > 4 else ""
        t_name = self.trans_manager.code_to_name.get(t_code, t_code.upper())
        ocr_label = self._t('history_original_label', ocr_lang=o_lang.upper())
        trad_label = self._t('history_translation_label', target_lang_name=t_name)
        return ts, ocr_label, orig, trad_label, trad

    def _append_entry(self, entry, is_first=False):
        """Append a single new entry to the display (no full redraw)."""
        if not self.text_widget or not self.text_widget.winfo_exists():
            return
        try:
            self.text_widget.configure(state='normal')
            ts, ocr_label, orig, trad_label, trad = self._format_entry_text(entry)

            # Separator before new entry (unless first)
            if not is_first:
                self.text_widget.insert(tk.END, f"  {'─' * 50}\n", ('separator',))
                self.text_widget.insert(tk.END, "\n")

            # Mark where this entry starts
            self.text_widget.mark_set('last_entry_start', tk.END + '-1c')

            self.text_widget.insert(tk.END, f"  {ts}\n", ('timestamp',))
            self.text_widget.insert(tk.END, f"  {ocr_label}\n", ('ocr_label',))
            self.text_widget.insert(tk.END, f"  {orig}\n", ('ocr_text',))
            self.text_widget.insert(tk.END, f"  {trad_label}\n", ('trad_label',))
            self.text_widget.insert(tk.END, f"  {trad}\n", ('trad_text',))

            self.text_widget.configure(state='disabled')
            self.text_widget.see(tk.END)
        except tk.TclError:
            pass

    def _update_last_entry(self, entry):
        """Replace only the last entry in the display (for consolidation, no flicker)."""
        if not self.text_widget or not self.text_widget.winfo_exists():
            return
        try:
            self.text_widget.configure(state='normal')
            ts, ocr_label, orig, trad_label, trad = self._format_entry_text(entry)

            # Try to find and replace from the last entry mark
            try:
                start = self.text_widget.index('last_entry_start')
                self.text_widget.delete(start, tk.END)
            except tk.TclError:
                # Mark doesn't exist - fall back to full redraw
                self._full_refresh_display()
                return

            self.text_widget.insert(tk.END, f"  {ts}\n", ('timestamp',))
            self.text_widget.insert(tk.END, f"  {ocr_label}\n", ('ocr_label',))
            self.text_widget.insert(tk.END, f"  {orig}\n", ('ocr_text',))
            self.text_widget.insert(tk.END, f"  {trad_label}\n", ('trad_label',))
            self.text_widget.insert(tk.END, f"  {trad}\n", ('trad_text',))

            self.text_widget.configure(state='disabled')
            self.text_widget.see(tk.END)
        except tk.TclError:
            pass

    def _full_refresh_display(self):
        """Full redraw of display (used only for clear/language change, NOT per-frame)."""
        if not self.text_widget or not self.text_widget.winfo_exists():
            return

        try:
            self.text_widget.configure(state='normal')
            self.text_widget.delete('1.0', tk.END)

            entries = list(self.display_history)
            for i, entry in enumerate(entries):
                ts, ocr_label, orig, trad_label, trad = self._format_entry_text(entry)

                # Timestamp (stored at capture time)
                self.text_widget.insert(tk.END, f"  {ts}\n", ('timestamp',))

                # Original
                self.text_widget.insert(tk.END, f"  {ocr_label}\n", ('ocr_label',))
                self.text_widget.insert(tk.END, f"  {orig}\n", ('ocr_text',))

                # Translation
                self.text_widget.insert(tk.END, f"  {trad_label}\n", ('trad_label',))
                self.text_widget.insert(tk.END, f"  {trad}\n", ('trad_text',))

                # Mark last entry position
                if i == len(entries) - 1:
                    self.text_widget.mark_set('last_entry_start',
                        self.text_widget.index(tk.END + f'-{6}l'))

                # Separator
                if i < len(entries) - 1:
                    self.text_widget.insert(tk.END, f"  {'─' * 50}\n", ('separator',))

                self.text_widget.insert(tk.END, "\n")

            self.text_widget.configure(state='disabled')
            self.text_widget.see(tk.END)
        except tk.TclError:
            pass

    def _clear_history(self):
        self.conversation_history.clear()
        self.display_history.clear()
        if self.ocr_worker:
            self.ocr_worker.reset_tracker()
        self._full_refresh_display()

    def _save_history(self):
        parent = self.window if self.window else self.root

        if not self.conversation_history:
            messagebox.showwarning(self._t('save_history_prompt_title'),
                                  self._t('history_empty_message'),
                                  parent=parent)
            return

        # Format history
        lines = []
        for entry in self.conversation_history:
            orig, trad, o_lang, t_code = entry[0], entry[1], entry[2], entry[3]
            ts = entry[4] if len(entry) > 4 else ""
            t_name = self.trans_manager.code_to_name.get(t_code, t_code)
            lines.append(f"[{ts}] [{o_lang.upper()}] {orig}")
            lines.append(f"[{ts}] [{t_name}] {trad}")
            lines.append("-" * 40)
            lines.append("")

        text = "\n".join(lines)

        timestamp = time.strftime("%Y%m%d_%H%M%S")
        default_name = f"translations_{timestamp}.txt"

        filepath = filedialog.asksaveasfilename(
            title=self._t('save_dialog_title'),
            defaultextension=".txt",
            filetypes=[
                (self._t('text_file_filter'), "*.txt"),
                (self._t('all_files_filter'), "*.*")
            ],
            initialfile=default_name,
            parent=parent
        )

        if filepath:
            try:
                with open(filepath, 'w', encoding='utf-8') as f:
                    f.write(text)
                messagebox.showinfo(self._t('save_complete_title'),
                                   self._t('save_complete_message', filepath=filepath),
                                   parent=parent)
            except Exception as e:
                messagebox.showerror(self._t('save_error_title'),
                                   self._t('save_error_message', e=e),
                                   parent=parent)


# ==========================================================
# ENTRY POINT
# ==========================================================

if __name__ == "__main__":
    try:
        # High DPI awareness MUST be set BEFORE creating any Tk window
        if platform.system() == "Windows":
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                try:
                    ctypes.windll.user32.SetProcessDPIAware()
                except Exception:
                    pass

        root = tk.Tk()
        root.withdraw()
        app = VisualTranslateApp(root)
        app.run()

    except Exception as e:
        # Write crash log to %LOCALAPPDATA%\VisualTranslate\crash.log
        try:
            import tempfile
            _log_dir = os.path.join(
                os.environ.get('LOCALAPPDATA', tempfile.gettempdir()), 'VisualTranslate')
            os.makedirs(_log_dir, exist_ok=True)
            _log_path = os.path.join(_log_dir, 'crash.log')
            with open(_log_path, 'a', encoding='utf-8') as _f:
                import datetime
                _f.write(f"[{datetime.datetime.now()}] CRASH:\n{traceback.format_exc()}\n")
        except Exception:
            pass
        try:
            messagebox.showerror(
                "Visual Translate - Errore Critico",
                f"L'applicazione non può avviarsi.\n\n{e}"
            )
        except Exception:
            pass
    finally:
        if splash_is_active:
            try:
                pyi_splash.close()
            except Exception:
                pass
