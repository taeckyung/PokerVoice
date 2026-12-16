# Third-party notices

`PokerVoice-Setup.exe` (the release download) bundles the programs below. The source repository does not contain them; `tools/build_allinone.py` downloads them at build time.

| Component | Version | License |
|---|---|---|
| CPython (NuGet `python` package) | 3.12.10 | PSF License Agreement |
| Tcl/Tk (from python.org `tcltk.msi`) | 8.6.15 | Tcl/Tk License (BSD-style) |
| NumPy | 2.5.5 | BSD 3-Clause |
| ONNX Runtime | 1.32.0 | MIT |
| sounddevice | 0.5.6 | MIT |
| PortAudio (inside sounddevice) | 19.7.0 | MIT |
| cffi | 2.1.1 | MIT |
| pycparser | 3.12 | BSD 3-Clause |
| pystray | 0.19.5 | LGPL-3.0 |
| six | 1.17.0 | MIT |
| Pillow | 13.0.0 | MIT-CMU (HPND) |
| msvc-runtime (Microsoft Visual C++ runtime DLLs) | 14.51.36231 | Microsoft Visual Studio redistributable terms |
| 7-Zip SFX module `7zSD.sfx` (LZMA SDK) | 23.01 | Public domain |

Each package's full license text is inside the installed folder under `python\Lib\site-packages\<package>-<version>.dist-info\`.

pystray is LGPL-3.0. It is shipped unmodified as separate Python files, so you can replace it in the installed folder.

VB-Audio Virtual Cable is not bundled. The installer downloads it from vb-audio.com when it is missing; it is donationware by VB-Audio Software and has its own license.
