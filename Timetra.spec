# -*- mode: python ; coding: utf-8 -*-

icon = 'timetra/ui/assets/timetra.ico'

a = Analysis(
    ['timetra/main.py'],
    pathex=[],
    binaries=[],
    datas=[('timetra/db/*.sql', 'timetra/db'), ('timetra/ui/assets/timetra-*.png', 'timetra/ui/assets'),
           (icon, 'timetra/ui/assets'), ('timetra/qt/*.qml', 'timetra/qt')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['unittest', 'pydoc', 'test'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name='Timetra',
    icon=icon,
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
)
