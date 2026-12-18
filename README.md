<h1 align="center">PokerVoice</h1>

<p align="center">
  A poker face for your voice.<br>
  Mutes your sighs and groans in team voice chat, and lets everything else through.
</p>

<p align="center">
  <a href="https://github.com/taeckyung/PokerVoice/releases/latest"><img alt="download" src="https://img.shields.io/github/v/release/taeckyung/PokerVoice?label=download&color=2ea44f"></a>
  <img alt="platform" src="https://img.shields.io/badge/platform-Windows%2010%2F11-0078d4">
  <img alt="code license" src="https://img.shields.io/badge/code-MIT-blue">
  <img alt="model license" src="https://img.shields.io/badge/model-CC%20BY--NC--SA%204.0-lightgrey">
  <br>
  English | <a href="README.ko.md">한국어</a>
</p>

<p align="center">
  <img src="docs/screenshot-status.png" alt="PokerVoice status tab" width="452">
  <br>
  <sub>Status tab, captured with a recorded clip played through a simulated audio device.</sub>
</p>

PokerVoice sits between your microphone and Discord. Your callouts pass through untouched. When a sigh ("haa...") or a groan ("ahh...") starts, the output is cut until it ends.

- **Low latency.** The model never looks ahead, so no audio is held back to make a decision.
- **Tiny model.** One GRU layer scores every 10 ms block in about 0.1 ms on a laptop CPU. No GPU.
- **Built to leave speech alone.** The default preset wrongly cuts conversational speech about once every 30 minutes on the Korean test set.
- **One-file installer.** Python and every dependency are inside the exe.
- **Check it with your own voice.** Live monitoring and a 10-second record-and-compare test are built in.
- **Four languages.** English, 한국어, 简体中文, 日本語, switchable in Settings.

## Why

In a team game a sigh carries no information and still drags the mood down, and most people do not notice they are doing it. Noise suppression is built to keep the human voice, so a voiced "ahh..." is exactly what it preserves. Push-to-talk works, but your hands are busy.

PokerVoice targets only those sounds.

## How it works

```
mic ──> PokerVoice ──> CABLE Input ══ (VB-Cable) ══ CABLE Output ──> Discord
            │
            ├─ every 10 ms: "is this a sigh or a groan?"
            ├─ score stays above the threshold long enough: mute from that moment
            └─ sound ends: pass again
```

- Zero lookahead. Listening ahead would delay your voice by the same amount, so the decision is made on what has already been heard. The first part of a sigh therefore still gets through.
- The model handles a 10 ms block in about 0.1 ms (median, Ryzen 7 7735HS, CPU only).
- Remaining latency comes from 10 ms block processing, a short output queue (30 ms at most) and the audio device buffers.
- The virtual audio device is [VB-Audio Virtual Cable](https://vb-audio.com/Cable/).

## Install

1. Download `PokerVoice-Setup.exe` from [Releases](https://github.com/taeckyung/PokerVoice/releases/latest) and run it.
2. If VB-Cable is missing, the installer downloads it from the official site and installs it. Windows asks for administrator permission at this step.
3. In Discord voice settings, set the input device to `CABLE Output`.

Good to know:

- The exe is unsigned, so Windows SmartScreen shows a warning. Click `More info`, then `Run anyway`.
- If the cable device does not show up right after installation, reboot and start `PokerVoice` from the Start menu.
- Installing VB-Cable sometimes changes the Windows default sound device to CABLE. If audio sounds wrong, check the default devices in Windows sound settings.
- To uninstall, use `Uninstall PokerVoice` in the Start menu. VB-Cable and the settings folder (`%APPDATA%\PokerVoice`) are left in place.

If something goes wrong, open an issue with `%APPDATA%\PokerVoice\setup.log` (install) or `pokervoice.log` (runtime).

## Usage

PokerVoice lives in the system tray. Closing the window keeps the filter running; quit from the tray menu or the Settings tab. The interface is in English by default; Korean, Simplified Chinese and Japanese are in Settings > Language. The installer follows the Windows display language.

| Tray icon | Meaning |
|---|---|
| Green | Passing audio |
| Red | Muting right now |
| Gray | Off, bypassed, or error |

| Tab | What it shows |
|---|---|
| Status | Input level, sigh score against the mute threshold, a 10-second score history with muted spans shaded, mute count and duration, latency, glitches, recent mutes, sensitivity |
| Voice check | `Listen live`: hear your filtered voice in your headphones. `10-second recording test`: record 10 seconds, then play the original and the filtered version and see which spans were muted |
| Settings | Microphone, output and monitor devices, start with Windows, start hidden, bypass, language |

Start with the 10-second test: mix some talking and a few sighs, then pick a sensitivity.

### Sensitivity

The default is `Safe`. It gives up some sighs in exchange for not cutting your speech.

| Preset | Sighs muted (reaction time) | Groans muted (reaction time) | Laughter cut |
|---|---|---|---|
| Safe (default) | 87.8% (420 ms) | 43.5% (200 ms) | 4.4% |
| Balanced | 92.9% (250 ms) | 60.9% (140 ms) | 10.7% |
| Fast | 95.9% (110 ms) | 83.7% (70 ms) | 34.7% |

False mutes per minute of speech:

| Preset | Korean conversation (KsponSpeech) | English meetings (AMI) | Korean YouTube (YODAS) |
|---|---|---|---|
| Safe (default) | 0.03 | 0.26 | 1.07 |
| Balanced | 0.08 | 0.69 | 1.50 |
| Fast | 0.29 | 2.27 | 2.70 |

<details>
<summary>How these were measured</summary>

- Model: `app/sigh.onnx` (20,000 training steps).
- Mute rate and reaction time: sequences of speech, then a sigh or groan, then speech, built from speakers not seen in training (`train/eval.py`). Reaction time is the median from sound onset to mute.
- False mutes: speech not used in training (`train/eval_unl.py`, `train/sweep_gate.py`): the KsponSpeech eval set, AMI headset recordings, and YODAS Korean YouTube audio. KsponSpeech is the same corpus family as part of the training data. YODAS contains background music and sound effects; with the safe preset 4.8% of its speech frames were muted (KsponSpeech 0.03%, AMI 0.36%).
- With background voices and noise mixed in, as in an internet cafe, the safe preset mutes 82.0% of sighs (570 ms) and 37.0% of groans (240 ms), with 0.07 false mutes per minute on Korean conversation and 0.34 on English meetings.
- Preset values: safe holds a 0.95 threshold for 100 ms, balanced 0.9 for 50 ms, fast 0.7 for 30 ms. `train/sweep_gate.py` sweeps other settings.

</details>

## Run from source

<details>
<summary>Run with Python</summary>

Requires Python 3.10 or later and VB-Cable.

In the `app` folder, run `install.bat` (creates `.venv` and installs packages), then `run.bat` (starts the tray app).

A command-line mode without the window is also available.

| Command (in `app`) | What it does |
|---|---|
| `.venv\Scripts\python pokervoice.py --list` | List audio devices |
| `.venv\Scripts\python pokervoice.py --preset safe` | Run with a preset (`safe`, `balanced`, `fast`) |
| `.venv\Scripts\python pokervoice.py --input "Yeti"` | Pick the microphone by part of its name |
| `.venv\Scripts\python pokervoice.py --file in.wav out.wav` | Filter a recording (16/48 kHz PCM16) |

Without `--preset`, the command line uses the same values as `fast` (0.7, 30 ms), not `safe`.

</details>

<details>
<summary>Tests and building the installer</summary>

Run with a Python that has `app/requirements.txt` installed (bash):

```
PYSTRAY_BACKEND=dummy python -m unittest discover -s tests -v
```

Audio devices are replaced by a fake `sounddevice`. Tests that need a display are skipped when `DISPLAY` is not set. Some tests need `demo/demo_before.wav` and are skipped without it; the clip is cut from data that cannot be redistributed, so it is not in the repository (`train/demo.py` creates it).

The installer is built on Linux and needs `7zz` and `msiextract`.

```
python tools/build_allinone.py     # dist/PokerVoice-Setup.exe
```

It downloads Windows Python (NuGet), tkinter (`tcltk.msi` from python.org) and the wheels, stages them in one folder and packs it with the 7-Zip SFX module.

</details>

<details>
<summary>Model and training</summary>

- Input: 16 kHz audio, 40-band log-mel, 5 stacked frames (200 dimensions) every 10 ms.
- Model: linear, one GRU layer (hidden size 96), two linear layers. Exported to ONNX and run with `onnxruntime`.
- Decision: a hysteresis gate on the score, with the gain ramped per block (`app/core.py`).
- Training data is synthesized by inserting sighs, groans, laughter and cheers between speech segments and mixing in noise and distant voices (`train/data.py`).
- To reduce false mutes on conversational speech, a bidirectional teacher that sees the whole utterance labels unlabeled conversation audio, and the streaming model is distilled from it (`train/label_unl.py`, `train/train.py --distill`).

The training scripts expect you to download the datasets yourself into `data/`. No dataset audio is in this repository.

</details>

## Data and licenses

| Part | License |
|---|---|
| Code (`app/`, `train/`, `tests/`, `tools/`, `setup_app.py`) | [MIT](LICENSE) |
| Model weights (`app/sigh.onnx`) | [CC BY-NC-SA 4.0](MODEL_LICENSE.md), non-commercial use only |

The weights are non-commercial because the training data includes VIVAE (CC BY-NC). [MODEL_LICENSE.md](MODEL_LICENSE.md) explains how the dataset licenses interact, including an open question about VocalSound's share-alike term.

| Dataset | Used for | License |
|---|---|---|
| [VocalSound](https://github.com/YuanGongND/vocalsound) | Sighs, laughter | CC BY-SA 4.0 |
| [VIVAE](https://zenodo.org/records/4066235) | Groans, cheers | CC BY-NC 4.0 |
| [Zeroth-Korean](https://www.openslr.org/40/) | Korean read speech | CC BY 4.0 |
| [LibriSpeech](https://www.openslr.org/12/) | English read speech | CC BY 4.0 |
| KsponSpeech (AI-Hub "한국어 음성") | Korean conversational speech | AI-Hub data policy |
| [AMI Meeting Corpus](https://groups.inf.ed.ac.uk/ami/corpus/) | English meeting speech | CC BY 4.0 |
| [YODAS](https://huggingface.co/datasets/espnet/yodas1.1) | Korean YouTube speech | CC BY 4.0 (source videos CC BY 3.0) |
| [MUSAN](https://www.openslr.org/17/) noise | Background noise | CC BY 4.0 |
| Deeply Nonverbal Vocalization | Evaluation only | CC BY-NC-ND 4.0 |

이 model은 과학기술정보통신부의 재원으로 한국지능정보사회진흥원의 지원을 받아 구축된 "한국어 음성" 데이터를 학습에 활용했습니다. 해당 데이터는 AI 허브(aihub.or.kr)에서 내려받을 수 있습니다.

(This model was trained in part on the "Korean Speech" dataset built with support from the National Information Society Agency (NIA) and funded by the Ministry of Science and ICT of Korea, available at aihub.or.kr.)

Licenses of the programs bundled in the installer are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
