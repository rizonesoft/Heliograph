# D01 T01 §33 rollout verification (2026-12-04)

- Installed candidate commit (contains stamped D01 T01 §32): `8014b5e867ccd9667e86c5be371cb0bc61309a35`
- WSL install (`~/impossible/bin/installed.json`, `tools/install.py --status` = `ok`): `current.commit` = `8014b5e867ccd9667e86c5be371cb0bc61309a35`, `previous.commit` = `a662755532b4a36b4231b87c6e8a8c6e4f3ac673`, `helio version` = `helio 0.0.0, wiring 2`.
- Windows install (`%LOCALAPPDATA%\Heliograph\installed.win.json`, `tools/install.py --windows --status` = `ok`): `current.commit` = `8014b5e867ccd9667e86c5be371cb0bc61309a35`, `previous.commit` = `a662755532b4a36b4231b87c6e8a8c6e4f3ac673`, `helio version` = `helio 0.0.0, wiring 2`.
- Scanned roots: `~/impossible`, `~/www`, `~/projects`, `/mnt/d/GitHub`, `~/cadence` (pruned recursive walk to depth 3). Rows marked `cadence-hook` / `deferred-to-s34` use `cadence inbox --hook` until `D01 T01 §34` switches Cadence back to `helio hook claude`.
- Expected version: `helio 0.0.0, wiring 2`
- Totals: 91 checked (78 passed, 13 deferred to §34, 0 failed).

| Project | Wired | Events | Version | Result |
|---|---|---|---|---|
| `~/impossible/Brand` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Browser` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Calculator` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Calendar` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/CharacterMap` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Chat` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Chess` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Clock` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Colophon` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/ColorPicker` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Command` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Compare` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/DiskMap` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/FTP` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Fonts` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Heliograph` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/IconEditor` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Imprint` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Magnifier` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Mail` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/MediaPlayer` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Minesweeper` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Music` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/NewsReader` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Nibble` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Notepad` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/OS` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/OnScreenKeyboard` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Paint` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Perihelion` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Photos` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Plans` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/RemoteDesktop` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Rename` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/SDK` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/SSH` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Screensavers` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Solitaire` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/SoundRecorder` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/StickyNotes` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Stillframe` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Sudoku` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Weather` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/WordPad` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/Zip` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/impossible-os-lane-1` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/impossible-os-lane-2` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/impossible-os-lane-3` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/impossible/impossible-os-split` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/www/drjrbeneke-com` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `~/www/gluonwp-com` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `~/www/jmrgroup-coza` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `~/www/rizone-tech` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `~/www/rizonesoft-com` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `~/www/rizonetech-com` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/projects/RasterFold` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `~/projects/isitlegit` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `~/projects/jmr-online` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `~/projects/mailmark` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/projects/officium` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/projects/securebin` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `~/projects/systific` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Berth` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Bosun` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Conclave-SDK` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Gemail` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Isotone` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Merchant` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Notepad3` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Office` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Recto` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Resolute` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Resolute-SDK` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/ScratchPad` | conf+hook | SessionStart,UserPromptSubmit | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Strata` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Updates` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Voxel` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `/mnt/d/GitHub/Wobble` | conf+hook | UserPromptSubmit,SessionStart | `helio 0.0.0, wiring 2` | ok |
| `~/cadence/agents/charlotte-reed` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
| `~/cadence/agents/chloe-adams` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
| `~/cadence/agents/emma-collins` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
| `~/cadence/agents/ethan-walker` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
| `~/cadence/agents/james-carter` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
| `~/cadence/agents/lerato-mokoena` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
| `~/cadence/agents/marcus-steyn` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
| `~/cadence/agents/nadia-khumalo` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
| `~/cadence/agents/oliver-grant` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
| `~/cadence/agents/pieter-van-wyk` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
| `~/cadence/agents/ryan-cooper` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
| `~/cadence/agents/sipho-dlamini` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
| `~/cadence/agents/zara-patel` | cadence-hook | SessionStart,UserPromptSubmit | `null` | deferred-to-s34 |
