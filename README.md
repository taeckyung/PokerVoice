<h1 align="center">PokerVoice</h1>

<p align="center">
  팀 게임 음성채팅에서 내 한숨과 탄식만 골라 mute하는 Windows 프로그램
</p>

<p align="center">
  <a href="https://github.com/taeckyung/PokerVoice/releases/latest"><img alt="download" src="https://img.shields.io/github/v/release/taeckyung/PokerVoice?label=download&color=2ea44f"></a>
  <img alt="platform" src="https://img.shields.io/badge/platform-Windows%2010%2F11-0078d4">
  <img alt="code license" src="https://img.shields.io/badge/code-MIT-blue">
  <img alt="model license" src="https://img.shields.io/badge/model-CC%20BY--NC--SA%204.0-lightgrey">
</p>

<p align="center">
  <img src="docs/screenshot-status.png" alt="PokerVoice 상태 탭" width="406">
  <br>
  <sub>Wine에서 녹음 파일을 가짜 마이크로 넣어 찍은 화면입니다. 지연과 끊김 수치는 실측이 아닙니다.</sub>
</p>

> 마이크와 Discord 사이에 끼어서, 말은 그대로 보내고 한숨("하...")과 탄식("아...")이 이어지면 소리를 끊습니다. 기본 설정에서 한숨에 반응하는 시간은 중앙값 0.4초입니다.

*English: a Windows tray app that sits between your microphone and Discord and mutes your sighs and groans. A small streaming model (40-band log-mel, one GRU layer) decides every 10 ms with no lookahead. [Details in English](#english).*

## 왜 만들었나

팀 게임에서 한숨은 정보가 없고 분위기만 깎습니다. 그런데 본인은 한숨을 쉰 줄도 모르는 경우가 많습니다. noise suppression은 사람 목소리를 살리는 것이 목적이라, 목소리로 내는 "아..." 같은 탄식은 걸러 낼 대상이 아닙니다. push-to-talk는 확실하지만 손이 바쁜 게임에서는 쓰기 어렵습니다.

그래서 한숨과 탄식만 겨냥한 작은 model을 만들었습니다.

## 동작 방식

```
마이크 ──> PokerVoice ──> CABLE Input ══ (VB-Cable) ══ CABLE Output ──> Discord
              │
              ├─ 10 ms마다 "지금 한숨/탄식인가" 확률 계산
              ├─ 확률이 기준을 일정 시간 넘으면 그 순간부터 mute
              └─ 소리가 끝나면 다시 통과
```

- 소리를 미리 들어 보고 판단하지 않습니다(lookahead 0). 미리 들으려면 그만큼 내 말이 늦게 전달되기 때문입니다. 대신 한숨의 앞부분은 새어 나갑니다.
- 판정에 쓰는 model은 10 ms block 하나를 약 0.1 ms(중앙값)에 처리합니다. Ryzen 7 7735HS에서 CPU만 써서 잰 값입니다.
- 지연은 10 ms 단위 처리, 프로그램 안의 출력 대기열(최대 30 ms), 오디오 장치 buffer에서 생깁니다. 실제 PC에서의 합계는 아직 재지 못했습니다.
- 가상 오디오 장치는 [VB-Audio Virtual Cable](https://vb-audio.com/Cable/)을 씁니다.

## 설치

1. [Releases](https://github.com/taeckyung/PokerVoice/releases/latest)에서 `PokerVoice-Setup.exe`를 받아 실행합니다. Python과 필요한 package가 exe 안에 들어 있습니다.
2. VB-Cable이 없으면 설치 프로그램이 공식 사이트에서 받아 설치합니다. 이때 관리자 권한 창이 뜹니다(실제 Windows에서는 아직 확인하지 못했습니다).
3. Discord 음성 설정에서 입력 장치를 `CABLE Output`으로 바꿉니다.

알아 둘 점:

- 서명하지 않은 exe라 Windows SmartScreen 경고가 뜹니다. `추가 정보` → `실행`을 누르면 됩니다.
- VB-Cable 설치 직후 장치가 보이지 않으면 재부팅한 뒤 시작 메뉴에서 `PokerVoice`를 실행합니다.
- VB-Cable을 설치하면 Windows 기본 소리 장치가 CABLE로 바뀌는 경우가 있습니다. 소리가 이상하면 Windows 소리 설정에서 기본 장치를 확인하세요.
- 제거는 시작 메뉴의 `PokerVoice 제거`입니다. VB-Cable과 설정 파일(`%APPDATA%\PokerVoice`)은 남습니다.

> [!WARNING]
> 아직 실제 Windows PC에서 돌려 보지 못했습니다. Linux의 Wine에서 설치, 실행, 제거까지만 확인한 상태입니다. 자세한 내용은 [한계](#한계)에 적었습니다. 문제가 생기면 `%APPDATA%\PokerVoice\setup.log`(설치)나 `pokervoice.log`(실행)를 붙여 issue로 알려 주세요. 장치 오류처럼 창에만 뜨는 문구는 화면을 캡처해 주세요.

## 사용

프로그램은 tray에 상주합니다. 창을 닫아도 필터링은 계속되고, 종료는 tray menu나 `설정` 탭에서 합니다.

| tray icon | 뜻 |
|---|---|
| 초록 | 통과 중 |
| 빨강 | 지금 차단 중 |
| 회색 | 꺼짐, 바이패스, 오류 |

| 탭 | 내용 |
|---|---|
| 상태 | 입력 레벨, 한숨 확률과 차단 기준선, 차단 횟수와 시간, 지연, 끊김, 최근 차단 기록, 민감도 |
| 내 목소리로 확인 | `실시간으로 듣기`(필터를 거친 내 소리를 헤드폰으로), `10초 녹음 테스트`(필터를 켠 상태에서 녹음한 뒤 원본과 필터 후를 버튼으로 골라 듣기, 차단 구간 표시) |
| 설정 | 마이크, 출력, 모니터 장치, Windows 시작 시 실행, 시작할 때 창 숨기기, 바이패스 |

처음에는 `10초 녹음 테스트`로 말과 한숨을 섞어 녹음해 보고 민감도를 고르는 것을 권합니다.

### 민감도

기본값은 `안전`입니다. 한숨을 좀 놓치더라도 말이 끊기지 않는 쪽을 골랐습니다.

말이 잘못 끊기는 빈도(회/분)는 평가 음성에 따라 차이가 큽니다.

| 민감도 | 한국어 대화 (KsponSpeech) | 영어 회의 (AMI) | 한국어 YouTube (YODAS) |
|---|---|---|---|
| 안전 (기본) | 0.03 | 0.26 | 1.07 |
| 균형 | 0.08 | 0.69 | 1.50 |
| 빠름 | 0.29 | 2.27 | 2.70 |

| 민감도 | 한숨 차단 (반응 시간) | 탄식 차단 (반응 시간) | 웃음이 끊기는 비율 |
|---|---|---|---|
| 안전 (기본) | 87.8% (420 ms) | 43.5% (200 ms) | 4.4% |
| 균형 | 92.9% (250 ms) | 60.9% (140 ms) | 10.7% |
| 빠름 | 95.9% (110 ms) | 83.7% (70 ms) | 34.7% |

`안전`은 조용한 곳에서 녹음한 한국어 대화 기준으로 30분에 한 번쯤 말을 잘못 끊습니다. YouTube 음성에서는 1분에 한 번꼴이었습니다. 한숨의 앞 0.4초 정도는 팀원에게 들리고, 탄식은 절반 넘게 놓칩니다.

<details>
<summary>수치를 어떻게 쟀나</summary>

- model: `app/sigh.onnx` (20,000 step 학습).
- 차단율과 반응 시간: 학습에 쓰지 않은 화자의 음성 → 한숨/탄식 → 음성을 이어 붙인 합성 시퀀스(`train/eval.py`). 반응 시간은 소리가 시작된 뒤 mute가 걸릴 때까지의 중앙값입니다.
- 말이 끊기는 빈도: 학습에 쓰지 않은 음성(`train/eval_unl.py`, `train/sweep_gate.py`). KsponSpeech eval, AMI 회의 headset 녹음, YODAS 한국어 YouTube 음성입니다. YODAS에는 배경음악과 효과음이 섞여 있고, `안전`에서 음성 구간의 4.8%가 mute됐습니다(KsponSpeech 0.03%, AMI 0.36%).
- PC방처럼 주변 목소리와 잡음이 깔린 조건에서 `안전`: 한숨 82.0% (570 ms), 탄식 37.0% (240 ms), 한국어 0.07회/분, 영어 0.34회/분.
- 민감도 값: `안전` threshold 0.95를 100 ms 유지, `균형` 0.9를 50 ms, `빠름` 0.7을 30 ms. 여러 값을 훑는 script는 `train/sweep_gate.py`입니다.

</details>

## 한계

- **실제 Windows에서 실행한 적이 없습니다.** Linux의 Wine에서 설치 exe 실행, 파일 설치, VB-Cable 다운로드, 프로그램 창 표시, 제거까지 확인했습니다. 그 과정에서 Wine의 C runtime DLL 하나를 Microsoft 것으로 바꿔 끼웠습니다. 실제 마이크와 VB-Cable을 거치는 오디오 경로, 관리자 권한 창, 바로가기 생성, tray icon, 자동 실행 등록은 확인하지 못했습니다.
- **한국어 탄식으로 학습하지 않았습니다.** 탄식 학습 데이터는 VIVAE의 anger/pain 비언어 발성입니다. 평가에는 한국인 화자의 한숨과 신음(Deeply)이 들어 있지만, 게임 중에 나오는 "아...", "하..."는 따로 재지 못했습니다.
- **한국어 대화 수치는 낙관적입니다.** KsponSpeech eval은 학습에 쓴 corpus와 같은 계열입니다. 다른 한국어 음성인 YODAS에서는 `안전`도 1.07회/분으로, 영어 회의(0.26회/분)보다 자주 끊었습니다. 본인 마이크에서 어느 쪽에 가까울지는 `10초 녹음 테스트`로 확인하는 수밖에 없습니다.
- 평가 음성 안에 실제로 섞여 있는 숨소리와 한숨도 "말이 끊긴 것"으로 셌습니다.
- 게임 중의 짧은 콜("뒤에!", "하나 남았어")은 평가 데이터에 없습니다.
- 웃음과 환호가 가끔 끊깁니다.

## 소스에서 실행

<details>
<summary>Python으로 직접 돌리기</summary>

Python 3.10 이상과 VB-Cable이 필요합니다.

`app` 폴더에서 `install.bat`(`.venv` 생성과 package 설치)을 실행한 뒤 `run.bat`(tray 프로그램 실행)을 실행합니다. 두 파일도 실제 Windows에서 돌려 보지 못했습니다.

창 없이 명령줄로도 쓸 수 있습니다.

| 명령 (`app` 폴더에서) | 하는 일 |
|---|---|
| `.venv\Scripts\python pokervoice.py --list` | 장치 목록 |
| `.venv\Scripts\python pokervoice.py --preset safe` | 민감도를 정해 실행 (`safe`, `balanced`, `fast`) |
| `.venv\Scripts\python pokervoice.py --input "Yeti"` | 마이크를 이름 일부로 지정 |
| `.venv\Scripts\python pokervoice.py --file in.wav out.wav` | 녹음 파일로 확인 (16/48 kHz PCM16) |

명령줄에서 `--preset`을 생략하면 `안전`이 아니라 `빠름`과 같은 값(0.7, 30 ms)으로 동작합니다.

</details>

<details>
<summary>테스트와 설치 파일 빌드</summary>

`app/requirements.txt`를 설치한 Python에서 실행합니다(bash 기준).

```
PYSTRAY_BACKEND=dummy python -m unittest discover -s tests -v
```

오디오 장치는 가짜 `sounddevice`로 대체합니다. 화면이 필요한 테스트는 `DISPLAY`가 없으면 건너뜁니다. 일부 테스트는 `demo/demo_before.wav`가 있어야 돌고, 없으면 건너뜁니다. 이 파일은 재배포할 수 없는 데이터에서 잘라 만든 것이라 저장소에 넣지 않았습니다(`train/demo.py`로 만듭니다).

설치 파일은 Linux에서 만듭니다. `7zz`와 `msiextract`가 필요합니다.

```
python tools/build_allinone.py     # dist/PokerVoice-Setup.exe
```

Windows용 Python(NuGet), tkinter(python.org의 `tcltk.msi`), wheel을 받아 한 폴더로 모은 뒤 7-Zip SFX로 묶습니다.

</details>

<details>
<summary>model 구조와 학습</summary>

- 입력: 16 kHz, 40-band log-mel, 5 frame을 쌓은 200차원 vector(10 ms 간격).
- model: linear + GRU 1층(hidden 96) + linear 2층. ONNX로 내보내 `onnxruntime`으로 돌립니다.
- 판정: 확률에 hysteresis gate를 걸고 block 단위로 gain을 내립니다(`app/core.py`).
- 학습 데이터 합성: 음성 사이에 한숨, 탄식, 웃음, 환호를 끼워 넣고 잡음과 먼 거리의 다른 사람 목소리를 깝니다(`train/data.py`).
- 대화체 음성의 오탐을 줄이려고, 문장 전체를 보는 양방향 teacher가 무라벨 대화 음성에 label을 붙이고 실시간 model이 그것을 따라 배웁니다(`train/label_unl.py`, `train/train.py --distill`).

학습 script는 데이터를 직접 받아 `data/` 아래에 두는 것을 전제로 합니다. 데이터는 이 저장소에 없습니다.

</details>

## 데이터와 license

| 대상 | license |
|---|---|
| 코드 (`app/`, `train/`, `tests/`, `tools/`, `setup_app.py`) | [MIT](LICENSE) |
| model weight (`app/sigh.onnx`) | [CC BY-NC-SA 4.0](MODEL_LICENSE.md): 비상업적 이용만 가능 |

model weight를 비상업으로만 공개하는 이유는 학습 데이터에 비상업 조건(VIVAE)이 있어서입니다. 한 가지 걸리는 점이 있습니다. weight를 학습 데이터의 2차 저작물로 보는 해석에서는 VocalSound의 동일조건 변경허락(CC BY-SA)과 VIVAE의 비상업 조건을 동시에 만족하는 license가 없습니다. 이 저장소는 그 한계를 안은 채 CC BY-NC-SA로 공개합니다. 자세한 내용은 [MODEL_LICENSE.md](MODEL_LICENSE.md)에 있습니다.

| 데이터 | 쓰임 | license |
|---|---|---|
| [VocalSound](https://github.com/YuanGongND/vocalsound) | 한숨, 웃음 | CC BY-SA 4.0 |
| [VIVAE](https://zenodo.org/records/4066235) | 탄식, 환호 | CC BY-NC 4.0 |
| [Zeroth-Korean](https://www.openslr.org/40/) | 한국어 낭독 음성 | CC BY 4.0 |
| [LibriSpeech](https://www.openslr.org/12/) | 영어 낭독 음성 | CC BY 4.0 |
| KsponSpeech (AI 허브 "한국어 음성") | 한국어 대화 음성 | AI 허브 이용정책 |
| [AMI Meeting Corpus](https://groups.inf.ed.ac.uk/ami/corpus/) | 영어 회의 음성 | CC BY 4.0 |
| [YODAS](https://huggingface.co/datasets/espnet/yodas1.1) | 한국어 YouTube 음성 | CC BY 4.0 (원본 영상은 CC BY 3.0) |
| [MUSAN](https://www.openslr.org/17/) noise | 배경 잡음 | CC BY 4.0 |
| Deeply Nonverbal Vocalization | 평가에만 사용 | CC BY-NC-ND 4.0 |

이 model은 과학기술정보통신부의 재원으로 한국지능정보사회진흥원의 지원을 받아 구축된 "한국어 음성" 데이터를 학습에 활용했습니다. 해당 데이터는 AI 허브(aihub.or.kr)에서 내려받을 수 있습니다.

설치 파일에 함께 들어가는 프로그램의 license는 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)에 있습니다.

## English

PokerVoice is a Windows tray app for team voice chat. It reads your microphone, mutes sighs and voiced groans as they start, and sends everything else to a virtual cable that Discord uses as its input.

- **Latency**: no lookahead. The model scores every 10 ms block (about 0.1 ms median on a Ryzen 7 7735HS, CPU only) and the gate closes once the score stays above a threshold, so the first part of a sigh still leaks through. End-to-end latency on a real PC has not been measured.
- **Default preset ("safe")**: tuned to cut speech rarely. False mutes per minute on held-out speech: 0.03 on Korean conversation (KsponSpeech, same corpus family as training), 0.26 on English meetings (AMI), 1.07 on Korean YouTube audio (YODAS). It mutes 87.8% of sighs (420 ms median reaction) and 43.5% of groans.
- **Install**: run `PokerVoice-Setup.exe` from Releases, then set Discord's input device to `CABLE Output`. The installer bundles Python and downloads VB-Audio Virtual Cable if it is missing.
- **Status**: not yet run on a real Windows machine. Install, launch and uninstall were exercised under Wine only; real audio devices, UAC, shortcuts and the tray icon are unverified.
- **License**: code is MIT. The model weights are released as CC BY-NC-SA 4.0 because the training data includes VIVAE (CC BY-NC); see MODEL_LICENSE.md for a known conflict with VocalSound (CC BY-SA).

The UI is in Korean.
