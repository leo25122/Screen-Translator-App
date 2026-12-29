# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for Visual Translate 2.0

from PyInstaller.utils.hooks import collect_all, collect_submodules, collect_data_files

# Collect all submodules + data for third-party packages
argos_datas, argos_binaries, argos_hidden = collect_all('argostranslate')
ctrans_datas, ctrans_binaries, ctrans_hidden = collect_all('ctranslate2')
mss_datas, mss_binaries, mss_hidden = collect_all('mss')
pytess_datas, pytess_binaries, pytess_hidden = collect_all('pytesseract')
sentencepiece_datas, sentencepiece_binaries, sentencepiece_hidden = collect_all('sentencepiece')

all_datas = (
    [('icona.ico', '.'), ('splash.png', '.')] +
    argos_datas + ctrans_datas + mss_datas + pytess_datas + sentencepiece_datas
)
# Remove CUDA DLLs from ctranslate2 — they crash on PCs without NVIDIA GPU.
# argostranslate models are small and run perfectly on CPU.
_CUDA_DLLS_TO_EXCLUDE = {'cudnn64_9.dll', 'cudnn64_8.dll', 'cublas64_11.dll',
                         'cublasLt64_11.dll', 'cudart64_110.dll'}
ctrans_binaries = [entry for entry in ctrans_binaries
                   if not any(entry[0].lower().endswith(dll.lower()) for dll in _CUDA_DLLS_TO_EXCLUDE)]

all_binaries = argos_binaries + ctrans_binaries + mss_binaries + pytess_binaries + sentencepiece_binaries
all_hidden = (
    argos_hidden + ctrans_hidden + mss_hidden + pytess_hidden + sentencepiece_hidden +
    collect_submodules('PIL') +
    [
        'PIL._tkinter_finder',
        'cv2',
        'numpy',
        'pkg_resources.py2_warn',
    ]
)

a = Analysis(
    ['ScreenTranslate.py'],
    pathex=[],
    binaries=all_binaries,
    datas=all_datas,
    hiddenimports=all_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=['hook_dll_path.py'],
    excludes=[
        'matplotlib', 'scipy', 'pandas',
        'notebook', 'jupyter', 'IPython',
        'pytest', 'unittest', 'tkinter.test',
    ],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

splash = Splash(
    'splash.png',
    binaries=a.binaries,
    datas=a.datas,
    text_pos=(10, 280),
    text_size=11,
    text_color='white',
    minify_script=True,
    always_on_top=True,
)

exe = EXE(
    pyz,
    a.scripts,
    splash,
    [],
    exclude_binaries=True,
    name='Visual Translate',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icona.ico'],
    version_info=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    splash.binaries,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Visual Translate',
)

# Post-build: remove CUDA DLLs that crash on PCs without NVIDIA GPU
import os as _os, glob as _glob
_dist_ct2 = _os.path.join(DISTPATH, 'Visual Translate', '_internal', 'ctranslate2')
for _cuda_dll in ['cudnn64_9.dll', 'cudnn64_8.dll', 'cublas64_11.dll', 'cublasLt64_11.dll']:
    _f = _os.path.join(_dist_ct2, _cuda_dll)
    if _os.path.isfile(_f):
        _os.remove(_f)
        print(f'[post-build] Removed CUDA DLL: {_cuda_dll}')
