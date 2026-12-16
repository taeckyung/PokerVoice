# Model license

`app/sigh.onnx` is licensed under [Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International](https://creativecommons.org/licenses/by-nc-sa/4.0/) (CC BY-NC-SA 4.0).

You may use, share and adapt the weights for non-commercial purposes, with attribution, and adaptations must carry the same license.

## Why not MIT

The weights were trained on data with conditions that the code license cannot override:

| Dataset | License | Condition carried over |
|---|---|---|
| VIVAE (Holz, Larrouy-Maestri, Poeppel) | CC BY-NC 4.0 | non-commercial |
| VocalSound (Gong, Yu, Glass) | CC BY-SA 4.0 | share-alike (see the conflict below) |
| KsponSpeech, AI-Hub "한국어 음성" | AI-Hub data policy | source must be stated |
| Zeroth-Korean, LibriSpeech, AMI, YODAS, MUSAN noise | CC BY | attribution |

Whether trained weights count as an adaptation of the training data is not settled law.

Known conflict: under the cautious reading (weights are an adaptation), CC BY-SA 4.0 requires adaptations of VocalSound to be released under BY-SA or a compatible license, and CC BY-NC-SA is not on the compatible list. No single license satisfies both VocalSound's share-alike and VIVAE's non-commercial condition. This project releases the weights for non-commercial use only and states the conflict here.

If you need the weights for commercial use, retrain without VIVAE and check the remaining licenses yourself.

No dataset audio is redistributed in this repository.

## Attribution

- Gong, Y., Yu, J., Glass, J. "VocalSound: A Dataset for Improving Human Vocal Sounds Recognition." ICASSP 2022.
- Holz, N., Larrouy-Maestri, P., Poeppel, D. "The Variably Intense Vocalizations of Affect and Emotion (VIVAE) corpus prompts new perspective on nonspeech perception." Emotion 22(1), 2022.
- Bang, J.-U. et al. "KsponSpeech: Korean Spontaneous Speech Corpus for Automatic Speech Recognition." Applied Sciences 10(19), 2020.
- Zeroth-Korean (Lucas Jo, Wonkyum Lee), OpenSLR 40.
- Panayotov, V. et al. "LibriSpeech: an ASR corpus based on public domain audio books." ICASSP 2015.
- Carletta, J. et al. "The AMI Meeting Corpus." 2005.
- Li, X. et al. "YODAS: Youtube-Oriented Dataset for Audio and Speech." ASRU 2023.
- Snyder, D., Chen, G., Povey, D. "MUSAN: A Music, Speech, and Noise Corpus." 2015.

이 model은 과학기술정보통신부의 재원으로 한국지능정보사회진흥원의 지원을 받아 구축된 "한국어 음성" 데이터를 학습에 활용했습니다. 해당 데이터는 AI 허브(aihub.or.kr)에서 내려받을 수 있습니다.
