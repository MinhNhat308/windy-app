# -*- mode: python ; coding: utf-8 -*-

block_cipher = None

dataadd = [
    ('./account/link_account.xlsx','./account/'),
    ('./Resources/Flash20.exe','./Resources/'),
    ('app_version.json','.'),
    ('update_config.json','.'),
]
a = Analysis(['mainFile.py'],
             pathex=[],
             binaries=[],
             datas=dataadd,
             hiddenimports=['openpyxl', 'et_xmlfile'],
             hookspath=[],
             runtime_hooks=[],
             excludes=[],
             win_no_prefer_redirects=False,
             win_private_assemblies=False,
             cipher=block_cipher,
             noarchive=False)
pyz = PYZ(a.pure, a.zipped_data,
             cipher=block_cipher)
exe = EXE(pyz,
          a.scripts,
          [],
          exclude_binaries=True,
          name='Windy - VPT App',
          debug=False,
          bootloader_ignore_signals=False,
          strip=False,
          upx=True,
          console=False )
coll = COLLECT(exe,
               a.binaries,
               a.zipfiles,
               a.datas,
               strip=False,
               upx=True,
               upx_exclude=[],
               name='Windy - VPT App')
