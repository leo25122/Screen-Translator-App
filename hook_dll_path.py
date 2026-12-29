# PyInstaller runtime hook — runs BEFORE any user code
# 1. Force ctranslate2 to CPU-only mode (prevents CUDA DLL load crash on non-NVIDIA machines)
# 2. Adds ctranslate2 DLL directory to Windows DLL search path
import os, sys

# Set CPU-only mode before ctranslate2 can be imported
os.environ.setdefault('CT2_FORCE_CPU', '1')
os.environ.setdefault('CUDA_VISIBLE_DEVICES', '-1')

if hasattr(os, 'add_dll_directory') and getattr(sys, 'frozen', False):
    _base = os.path.dirname(sys.executable)
    for _subdir in ['_internal\\ctranslate2', '_internal', '']:
        _p = os.path.join(_base, _subdir) if _subdir else _base
        if os.path.isdir(_p):
            try:
                os.add_dll_directory(_p)
            except Exception:
                pass
    # Also add via PATH (belt and suspenders)
    _ct2 = os.path.join(_base, '_internal', 'ctranslate2')
    if os.path.isdir(_ct2):
        os.environ['PATH'] = _ct2 + os.pathsep + os.environ.get('PATH', '')
