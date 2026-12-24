# Third-party software and voices

Fab Voice Studio uses the work below. Each part keeps its own licence.

## In this repository

| Part | Where | Licence |
|---|---|---|
| Anek Bangla font | `assets/fonts` | SIL Open Font License 1.1, see `assets/fonts/OFL.txt` |
| Piper worker | `workers/piper_worker` | GPL-3.0-or-later. It runs as a separate program and is offered under Piper's licence |
| Speech clips in the prototype | `prototype/clips-bn.js`, `prototype/clips-en.js` | Made with edge-tts (Microsoft voices) and Piper. For trying the prototype only |

Offline Bangla voice in the prototype: Piper `bn_BD-google-medium`, CC BY-SA 4.0 and CMU licence, see its [model card](https://huggingface.co/rhasspy/piper-voices/resolve/97f2183611472245675bc257b5849a85ad0e853e/bn/bn_BD/google/medium/MODEL_CARD).

## Installed by `setup.bat`

| Package | Licence |
|---|---|
| PySide6 | LGPL-3.0 |
| edge-tts | LGPL-3.0 and MIT |
| httpx | BSD-3-Clause |
| keyring | MIT |
| NumPy | BSD-3-Clause and others |
| regex | Apache-2.0 and CNRI-Python |
| piper-tts, in its own environment | GPL-3.0-or-later |

## Added to the release build

`packaging/build.py` downloads the LGPL build of FFmpeg and copies every licence text into the app's `licenses` folder.
