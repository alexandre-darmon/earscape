# Spike S2, desk research: sound, music and singing engines, and the HRTF dataset

Date: 2026-12-15. Scope: PRD 13.4.2, 13.5.2, 17.7, 18.1 (S2) and the open questions Q3, Q4 and Q20 of PRD 21.

This is reading, not measuring. Nothing here was run on a Mac. Spike S2 itself (2 hours per candidate on the owner's
MacBook Pro, 32 GB) still has to measure speed, memory and quality. This page says what to try first and how.

## How this was researched, and what could not be reached

The build machine reaches the internet through a proxy that allows only some hosts.

- Read directly (primary sources): `raw.githubusercontent.com` (README, license files, example scripts and source code
  of each project), `pypi.org` and `files.pythonhosted.org` (package metadata, and the `mlx-audio` 0.6.11 wheel, opened as
  a zip file and never run).
- Blocked: `huggingface.co` (model cards, license pages, weights), `stability.ai`, `arxiv.org`, `ai.sony`, `elevenlabs.io`,
  `docs.mlx.ai`, `github.com` web pages and API (raw files worked), `www.york.ac.uk`, `zenodo.org`, `sofacoustics.org`,
  `depositonce.tu-berlin.de` and `sound.media.mit.edu`.
- Facts from blocked hosts come from web search results that quote them. They are marked "(via search)" and the owner
  should confirm them on the page itself before relying on them.

## Summary

- **Stable Audio 3 small** is the clear first choice for sound effects, ambiences and music. It runs natively on Apple
  Silicon through `mlx-audio`, the library the engine already uses for Voxtral. It generates up to 120 seconds, so it
  covers 30-second ambiences and loops. Stability publishes about 1.5 s of compute for 30 s of audio and under 2.5 GB of
  peak memory on M-series Macs. The weights are under the Stability AI Community License: free for non-commercial use,
  and free for commercial use below USD 1 million of annual revenue after registering with Stability.
- **Woosh** (Sony AI) exists and is a sound effects model. Its official code generates a fixed clip of about 5 seconds
  at 48 kHz, runs on PyTorch with Apple's MPS backend, and its weights are CC BY-NC 4.0 (non-commercial only).
  It is a second sound effects engine for short one-shots.
- **SoulX-Singer** exists, is Apache 2.0, but is a singing voice synthesizer driven by a reference voice, lyrics and a
  melody (MIDI or pitch curve), not by a text prompt. It is built for CUDA. Expect the humming cue to come from a
  recording made by the owner (`file=`), as PRD 19 already plans.
- **API option**: ElevenLabs sound effects (`eleven_text_to_sound_v3`), 0.5 to 30 s, with a loop option, but no seed.
- **HRTF**: SADIE II is Apache 2.0 and measured at 48 kHz. Use subject **D1, the Neumann KU 100 dummy head**:
  `D1_48K_24bit_256tap_FIR_SOFA.sofa` from `D1_HRIR_SOFA.zip` (Zenodo record 12092466, version 2-2). The code then
  pinned **D2**, which several sources (including York's database page, via search) list as the **KEMAR**, not the KU 100.
  The file could not be downloaded here, so no SHA-256 was computed. Update: `hrtf.py` now pins D1 from Zenodo, with
  no SHA-256 yet (`docs/decisions.md`, PRD 21 Q62).

## The five test prompts from the reference story

Spike S2 should run the same five prompts on every sound and music candidate, with two seeds each, at the durations the
engine asks for (30 s for continuous sources, decision of 2026-12-15 "Continuous sources are generated at 30 seconds by
default"). Line numbers are in `stories/ep00-la-crue/story.score.md`.

| # | Line | Cue | English prompt (`en=`) | Duration asked | What it tests |
| --- | --- | --- | --- | --- | --- |
| 1 | 26 | AMBIENCE | heavy rain on slate roofs, wind in the trees, night | 30 s, looped | Long texture, loop seam |
| 2 | 105 | SFX, loop | flood water crashing against a large iron sluice gate | 30 s, looped | Continuous SFX, no obvious repetition |
| 3 | 39 | SFX | wooden door closing, then footsteps in thick mud | 4 s | Two events in order, short |
| 4 | 196 | SFX | bronze bell ringing three times, close | natural, at most 10 s | Tonal sound, counting |
| 5 | 27 | MUSIC | slow low cello drone, suspense, sparse | 30 s | Sparse music under speech |

For the `sing` kind, the only cue is line 88: SING, "old woman humming a slow lullaby, no words", 10 s, heard behind a
window (`occluded`).

## Question 1: generation models

### 1a. What each candidate is, and its licenses

"Tests" means the non-commercial Test 1 and Test 2, where rendered audio is published to about 10 testers.

| Candidate | Exists under that name? | Generates | Maximum duration | License of the weights | Generated audio: tests now | Generated audio: commercial later |
| --- | --- | --- | --- | --- | --- | --- |
| Stable Audio 3 Small-SFX | Yes (May 2026). Model id `small-sfx`, 433M parameters | SFX, ambiences | 120 s | Stability AI Community License; text encoder T5Gemma under the Gemma Terms of Use | Allowed (non-commercial use is free) | Allowed below USD 1M annual revenue, after registering with Stability; above that, an enterprise license. You own the outputs (section IV.c.iii) |
| Stable Audio 3 Small-Music | Yes, `small-music`, 433M | Music (instrumental, solo instruments, ambient beds) | 120 s | Same | Allowed | Same as above |
| Stable Audio 3 Medium | Yes, `medium`, 1.4B | Music and SFX | 380 s | Same | Allowed | Same as above |
| Woosh (Sony AI) | Yes (code tagged v1.0.0; models Woosh-Flow, Woosh-DFlow) | SFX (also video-to-audio, not needed) | About 5 s in all official code (501 latent frames, 48 kHz) | CC BY-NC 4.0 | Allowed (non-commercial) | Not allowed. The README licenses the weights CC BY-NC; it says nothing about outputs, and Sony's blog calls the release non-commercial (via search). Treat outputs as non-commercial |
| SoulX-Singer (Soul AI Lab) | Yes (February 2026), plus SoulX-Singer-SVC (March 2026) | Singing in a cloned voice from lyrics and a melody; SVC converts a sung recording into another voice | Set by the target score; long songs are split into segments | Apache 2.0 (README and LICENSE file) | Allowed | Allowed. Usage notice: consent of the voice owner, no impersonation. Its preprocessing models have their own licenses, not checked |
| ElevenLabs sound effects (API) | Yes, `eleven_text_to_sound_v3` (default v2) | SFX, ambiences, some music | 30 s (0.5 to 30) | Not applicable (hosted) | Allowed; on the free plan, published content must credit ElevenLabs (via search, help center) | Paid plans include a commercial license; the free plan does not (via search) |
| Stable Audio Open Small | Yes (May 2025), 341M | SFX, short music loops | About 11 s (via search) | Stability AI Community License (via search) | Allowed | Same terms as Stable Audio 3. Superseded by Stable Audio 3 small |
| MMAudio | Yes | SFX from text or video | 8 s trained; longer "may lower quality" | CC BY-NC 4.0 (README); authors "do not guarantee" commercial suitability of the training data | Allowed | Not allowed |
| TangoFlux | Yes | SFX | 30 s | Non-commercial, research only, under the Stability AI Community License and the WavCaps academic-only terms (LICENSE.md) | Unclear: a product user test is not academic research | Not allowed |
| AudioLDM 2 | Yes (`cvssp/audioldm2`, via diffusers) | SFX, music, speech | Set by `audio_length_in_s` (examples use 10 s); output is 16 kHz | CC BY-NC-SA 4.0 (Hugging Face tag, via search) | Allowed | Not allowed |
| MusicGen (AudioCraft) | Yes | Music | 30 s per window (longer by continuation) | CC BY-NC 4.0 (README) | Allowed | Not allowed |
| ACE-Step 1.5 | Yes | Songs with or without vocals | 10 to 600 s | Code MIT; weights license on Hugging Face, not read | Probably allowed (not confirmed) | Not confirmed |
| ACE Music v1 Flash (also in `mlx-audio`) | Yes | Songs with vocals | 1 to 600 s | Code Apache 2.0; weights under the "ACE Music v1 Flash Community License Agreement", not read | Not confirmed | Not confirmed |

Notes on the licenses:

- The Stability AI Community License text was read from the copy Stability ships in its `stable-fast-3d` repository
  (version of July 5, 2024). The Stable Audio 3 README and the `mlx-audio` page for Stable Audio 3 both point to this
  license; its current version on `stability.ai` could not be opened. Conditions that matter here: follow Stability's
  acceptable use policy; never use outputs to train a foundation model; when the model or a product that uses it is
  distributed, show "Powered by Stability AI" (a line in `docs/third-party.md` and the README credits covers it).
  The official weights on Hugging Face are gated (via search): the owner accepts the license once with a Hugging Face
  account before the first download.
- Stability says all Stable Audio 3 models are trained on licensed data (via search). Sony keeps a stronger private
  Woosh model trained on licensed sound libraries (via search); the public Woosh weights are the models "trained on
  public datasets" (README).

### 1b. Apple Silicon support, memory and speed

The owner rule: one model at a time and at least 20% of RAM free, so at most about 25 GB in use on a 32 GB Mac,
operating system included.

| Candidate | Runs on Apple Silicon? | Evidence | Published speed | Published peak memory |
| --- | --- | --- | --- | --- |
| Stable Audio 3 small, through `mlx-audio` | Yes, MLX (Metal GPU) | `mlx-audio` README lists Stable Audio 3 under music generation; the model code is in the released wheel 0.6.11 (`mlx_audio/music/models/stable_audio_3/`) | Not published for the `mlx-audio` port, which reports `processing_time_seconds`, `real_time_factor` and `peak_memory_usage` with each result. Stability's own MLX code, which the port follows: 10 s clip in about 1 s on an M1 8 GB; 30 s in 1.53 s and 120 s in 4.12 s on an M4 Pro | 1.6 GB (M1), 1.94 GB for 30 s and 2.38 GB for 120 s (M4 Pro) |
| Stable Audio 3 medium, through `mlx-audio` | Yes, MLX | Same page (`mlx-community/stable-audio-3-medium`) and Stability's `optimized/mlx` | 30 s in 5.06 s on an M4 Pro (Stability's MLX code) | 3.89 GB for 30 s, 5.21 GB for 120 s |
| Stable Audio 3, official PyTorch package `stable-audio-3` | Small: yes (README "CPU", device defaults to cuda, then mps, then cpu). Medium: no, it needs CUDA and Flash Attention | README tables and `StableAudioModel.from_pretrained` | Small on "Mac CPU" through CoreML and TFLite: 30 s in 1.72 s | 1.89 GB for 30 s (measured on an H200) |
| Woosh | PyTorch with MPS | Every official test script and the API server pick `mps` when available; the Flow script switches to float32 on MPS. Torch 2.8.0, which it pins, has macOS arm64 wheels on PyPI | None published | None official. A community mirror says 4 to 6 GB for DFlow (via search, unofficial) |
| SoulX-Singer | Not stated. The CLI defaults to `--device cuda` and takes another device; FP16 only on CUDA | `cli/inference.py`; `requirements.txt` pins torch 2.2.0, `sageattention`, `nemo_toolkit` and `funasr`. Community MLX conversions exist (`mlx-community/SoulX-Singer`) with a runtime that still uses PyTorch MPS in part (via search) | None | None |
| ElevenLabs (API) | Not relevant: runs on ElevenLabs servers | Python SDK `elevenlabs` 2.83.0, pure Python | Network bound | None on the Mac |
| MMAudio | Not stated; install instructions are CUDA only | README | None for Mac | About 6 GB of GPU memory in 16-bit (CUDA) |
| TangoFlux | Not stated | README | 30 s in about 3 s on an A40 GPU | Not stated |
| AudioLDM 2 | PyTorch through diffusers (examples use CUDA) | diffusers docs | Not stated | Not stated |
| MusicGen (AudioCraft) | Docs say "you must have a GPU"; pins torch 2.1.0 and xformers | `docs/MUSICGEN.md` | Not stated | 16 GB recommended for medium |
| ACE-Step 1.5 | Yes: README says MPS is supported and ships macOS launch scripts that use MLX | README | Not stated for Mac | Under 4 GB of VRAM for the 2B model (CUDA) |
| Stable Audio Open Small | Arm CPUs (LiteRT) per Arm's guides (via search) | `stable-audio-tools` 0.0.20 requires Python 3.10 (not 3.12, the engine's version) | Under 8 s on a phone (via search) | Not read |

### 1c. Package, model id and the exact Python calls

Only candidates whose generation call was seen in official documentation or source are listed.

| Candidate | Python package | Model id | Seed | Duration | Output | Official example |
| --- | --- | --- | --- | --- | --- | --- |
| Stable Audio 3 small (MLX) | `mlx-audio[music]` (0.6.11 has it; the `music` extra adds `pyyaml`, `py3langid`, `mlx>=0.32.5`) | `mlx-community/stable-audio-3-small-sfx`, `mlx-community/stable-audio-3-small-music` | `seed=` (int) | `duration=` seconds, above 0 and at most 120 (raises `ValueError` otherwise) | `mx.array` of shape (samples, 2), 44.1 kHz, clipped to -1..1 | [docs/models/music/stable-audio-3.md](https://github.com/Blaizzy/mlx-audio/blob/main/docs/models/music/stable-audio-3.md), source `mlx_audio/music/models/stable_audio_3/stable_audio_3.py` |
| Stable Audio 3 medium (MLX) | Same | `mlx-community/stable-audio-3-medium` | Same | Up to 380 s | Same | Same |
| Stable Audio 3 (PyTorch) | `stable-audio-3`, not on PyPI: install from the Git repository | `small-sfx`, `small-music` (Hugging Face `stabilityai/stable-audio-3-small-sfx`, `...-small-music`) | `seed=` (-1 is random) | `duration=` seconds | `torch.Tensor` (batch, channels, samples) at `model.model.sample_rate` (44.1 kHz) | [README](https://github.com/Stability-AI/stable-audio-3/blob/main/README.md), [docs/workflows/inference.md](https://github.com/Stability-AI/stable-audio-3/blob/main/docs/workflows/inference.md) |
| Woosh | `woosh`, not on PyPI: clone the repository, `uv sync --extra cpu`, weights from the GitHub release v1.0.0 | `checkpoints/Woosh-DFlow` (4 steps) or `checkpoints/Woosh-Flow` (adaptive ODE, slower) | `torch.manual_seed(seed)` before drawing the noise (as the Gradio demo does) | None: fixed at 501 latent frames, about 5 s | `torch.Tensor` at 48 kHz | [test_Woosh-DFlow.py](https://github.com/SonyResearch/Woosh/blob/main/test_Woosh-DFlow.py), [gradio_Woosh-DFlow.py](https://github.com/SonyResearch/Woosh/blob/main/gradio_Woosh-DFlow.py) |
| ElevenLabs | `elevenlabs` (MIT, 2.83.0) | `eleven_text_to_sound_v3` | None in the API | `duration_seconds=` 0.5 to 30, or automatic | Bytes in `output_format` (for example `wav_48000`, `pcm_48000`, default `mp3_44100_128`) | [SDK client](https://github.com/elevenlabs/elevenlabs-python/blob/main/src/elevenlabs/text_to_sound_effects/client.py), [ElevenLabs skill](https://github.com/elevenlabs/skills/blob/HEAD/sound-effects/SKILL.md) |
| SoulX-Singer | None: clone the repository and `pip install -r requirements.txt` | `Soul-AILab/SoulX-Singer` (`model.pt`) and `Soul-AILab/SoulX-Singer-Preprocess` | None | Set by the target metadata | 24 kHz mono WAV | [example/infer.sh](https://github.com/Soul-AILab/SoulX-Singer/blob/main/example/infer.sh), [cli/inference.py](https://github.com/Soul-AILab/SoulX-Singer/blob/main/cli/inference.py) |
| TangoFlux | `tangoflux` (install from Git) | `declare-lab/TangoFlux` | Not in the README call | `duration=` 1 to 30 | Tensor at 44.1 kHz | [README](https://github.com/declare-lab/TangoFlux/blob/main/README.md) |
| ACE-Step 1.5 | `acestep` (repository, `uv sync`) | `acestep-v15-turbo` | `GenerationParams(seed=...)` | `duration=` 10 to 600 | Files written to `save_dir` | [docs/en/INFERENCE.md](https://github.com/ace-step/ACE-Step-1.5/blob/main/docs/en/INFERENCE.md) |
| MusicGen | `audiocraft` or `transformers` | `facebook/musicgen-small` | Not in the documented call | `set_generation_params(duration=8)` | Tensor at `model.sample_rate` (a 32 kHz model) | [docs/MUSICGEN.md](https://github.com/facebookresearch/audiocraft/blob/main/docs/MUSICGEN.md) |
| AudioLDM 2 | `diffusers` | `cvssp/audioldm2` | `generator=torch.Generator(...).manual_seed(0)` | `audio_length_in_s=` | NumPy array at 16 kHz | [pipeline_audioldm2.py docstring](https://github.com/huggingface/diffusers/blob/main/src/diffusers/pipelines/audioldm2/pipeline_audioldm2.py) |

The calls an adapter would make, copied from the sources above with the story's prompts:

Stable Audio 3 small through `mlx-audio` (what `stableaudio3` should use):

```python
import numpy as np
from mlx_audio.music import load

model = load("mlx-community/stable-audio-3-small-sfx")   # or ...-small-music for MUSIC cues
result = next(model.generate(
    text="wooden door closing, then footsteps in thick mud",
    duration=4.0,
    steps=8,        # default
    seed=1172,
))
audio = np.asarray(result.audio)   # (samples, 2), 44.1 kHz; resample to 48 kHz
print(result.processing_time_seconds, result.peak_memory_usage)   # seconds, GB
```

Stable Audio 3 through Stability's PyTorch package (alternative):

```python
from stable_audio_3 import StableAudioModel

model = StableAudioModel.from_pretrained("small-sfx")   # device: cuda, else mps, else cpu
audio = model.generate(prompt="bronze bell ringing three times, close", duration=6, seed=1172)
# torch.Tensor (batch, channels, samples) at model.model.sample_rate
```

Woosh-DFlow (run from the cloned repository, in its own environment):

```python
import torch
from woosh.components.base import LoadConfig
from woosh.inference.flowmap_sampler import sample_euler
from woosh.model.flowmap_from_pretrained import FlowMapFromPretrained

device = "mps" if torch.backends.mps.is_available() else "cpu"
ldm = FlowMapFromPretrained(LoadConfig(path="checkpoints/Woosh-DFlow")).eval().to(device)
torch.manual_seed(1172)
noise = torch.randn(1, 128, 501).to(device)   # 501 latent frames, about 5 s
cond = ldm.get_cond({"audio": None, "description": ["bronze bell ringing three times, close"]},
                    no_dropout=True, device=device)
with torch.inference_mode():
    x = sample_euler(model=ldm, noise=noise, cond=cond, num_steps=4, renoise=[0, 0.5, 0.5, 0.3], cfg=4.5)
    audio = ldm.autoencoder.inverse(x).cpu()   # 48 kHz
```

ElevenLabs (needs `ELEVENLABS_API_KEY` in the environment, never in the repository):

```python
from elevenlabs import ElevenLabs

client = ElevenLabs()
chunks = client.text_to_sound_effects.convert(
    text="heavy rain on slate roofs, wind in the trees, night",
    model_id="eleven_text_to_sound_v3",
    duration_seconds=30.0,
    loop=True,
    output_format="wav_48000",
)
data = b"".join(chunks)
```

SoulX-Singer has no text-to-audio call. Its official entry point is a command line that needs a reference recording of
the singer, that recording's metadata (from the repository's preprocessing pipeline: vocal separation, transcription,
note extraction) and the target lyrics and notes:

```bash
python -m cli.inference --device mps --model_path pretrained_models/SoulX-Singer/model.pt \
  --config soulxsinger/config/soulxsinger.yaml --prompt_wav_path <reference.wav> \
  --prompt_metadata_path <reference.json> --target_metadata_path <target.json> \
  --phoneset_path soulxsinger/utils/phoneme/phone_set.json --save_dir <out> --control score
```

### 1d. What this means for each engine id

- **`stableaudio3`**: one adapter on `mlx-audio`, with the model chosen by kind: `small-sfx` for SFX and AMBIENCE,
  `small-music` for MUSIC. It loads like the Voxtral engine (same library, same Hugging Face cache), needs the `music`
  extra of `mlx-audio`, takes `prompt_en`, `duration` and `seed`, and resamples 44.1 kHz to 48 kHz (`scipy.signal.
  resample_poly(audio, 160, 147)`). Medium (MLX) is a quality step for music if small sounds thin, at about 4 to 5 GB.
- **`woosh`**: worth a try for one-shots only. It cannot make the 30-second ambiences and loops (no duration control in
  the official code), so the adapter should refuse requests longer than about 5 s and let the render fall back. It pins
  torch 2.8.0 and a dozen other packages (hydra, lightning, transformers, gradio), so it is simpler to run it in its own environment (the cloned repository's
  `uv` project) through a small script, than to add it to the engine's dependencies. Non-commercial weights: the lock
  and manifest must carry `CC-BY-NC-4.0`.
- **`soulx`**: not a text-prompt engine. Two possible uses, both more work than S2's 2 hours: synthesis from a written
  melody (a MIDI file of the lullaby plus "hmm" syllables, which the model's languages may not handle well: it was
  trained on Mandarin, English and Cantonese), or SVC (the owner hums, the model converts the recording into a consented
  or synthetic reference voice). The planned fallback of PRD 19 (the owner records the humming, the cue uses `file=`)
  is the realistic path for episode 0.
- **API engine**: ElevenLabs is the strongest documented option, but note that decision D3 (PRD 20, locked) says all
  audio is rendered with local models. PRD 13.4.2 and 18.1 still list "one API option for sound effects" as a
  candidate. Keep it out of the default order and ask the owner before enabling it. Without a seed, its takes are not
  reproducible: the cache keeps the first result, which is enough for the pipeline.
- **Not recommended for S2**: TangoFlux (research-only license), AudioLDM 2 (16 kHz output, CC BY-NC-SA), MusicGen
  (GPU-oriented, older stack, non-commercial), MMAudio (non-commercial, CUDA install, Stable Audio 3 covers the same
  need), Stable Audio Open Small (Python 3.10 only, 11 s, superseded by Stable Audio 3 small). ACE-Step 1.5 and ACE Music
  v1 Flash are song models; try them only if the cello drone fails on Stable Audio 3, after reading their weight
  licenses on Hugging Face.

## Question 2: HRTF dataset

### 2a. Licenses of the three candidates

| Dataset | License | Where it was read | Publishing audio rendered with it | Sample rate | Dummy heads | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| SADIE II (University of York), version 2-2 | Apache 2.0. Each SOFA file carries the Apache 2.0 notice in its `License` attribute (third-party report) | York project page and Zenodo record 12092466 (via search, and two third-party notices that quote both pages); the pages themselves were blocked | Yes. Apache 2.0 conditions apply to redistributing the files; rendered audio is not the files. Credit the database anyway | 44.1 kHz/16-bit, **48 kHz/24-bit**, 96 kHz/24-bit | D1 Neumann KU 100, D2 KEMAR (York page via search, and two third-party notices) | 8802 directions per dummy head (third-party report). The authors' listening test slightly preferred the KU 100 set (paper, via search) |
| HUTUBS (TU Berlin) | CC BY 4.0 | DepositOnce record, DOI 10.14279/depositonce-8487 (via search) | Yes, with credit | Not verified here (DepositOnce blocked) | FABIAN head and torso simulator among 96 subjects (FABIAN itself: CC BY 4.0, DOI 10.14279/depositonce-5718.4, via search) | Would need resampling if not 48 kHz |
| MIT KEMAR (Gardner and Martin, 1994) | "Provided free with no restrictions on use, provided the authors are cited when the data is used in any research or commercial application" | The dataset README, quoted in a third-party notice (MIT host blocked); the SOFA version is on sofacoustics.org (blocked) | Yes, with citation | 44.1 kHz | KEMAR | 710 directions, left ear measured, right ear mirrored |

All three allow publishing rendered audio, commercial use included, with credit. SADIE II remains the best fit: the
most permissive license, a 48 kHz file (no resampling), a dummy head and a dense grid.

### 2b. The file to use

| Item | Value |
| --- | --- |
| Dataset | SADIE II, version 2-2, subject **D1 (Neumann KU 100 dummy head)** |
| Archive | `D1_HRIR_SOFA.zip` |
| File to keep | `D1_48K_24bit_256tap_FIR_SOFA.sofa` (48 kHz, 24-bit, 256-tap FIR) |
| Download URL | `https://zenodo.org/records/12092466/files/D1_HRIR_SOFA.zip?download=1` (DOI 10.5281/zenodo.12092466) |
| SHA-256 | **Not computed**: the download was blocked here. A third-party project that pins the same archive reports `366321fa78f211bacc0ec6bea96701625b196a5db54ec16748b0eab0b9705f75` (and Zenodo's MD5 `4850c1eb8e63e2d4f605edcdb4d5c883`). Unverified: compare with what `immerscore doctor --fetch-assets` prints |
| Credit | "This product includes data developed at The Audio Lab, University of York, UK (Cal Armstrong, Lewis Thresh, Gavin Kearney) as part of the SADIE Project" (the project's notice, as quoted by third parties). Paper: Armstrong, Thresh, Murphy, Kearney, "A Perceptual Evaluation of Individual and Non-Individual HRTFs: A Case Study of the SADIE II Database", Applied Sciences 8(11), 2029, 2018 |

### 2c. Compared with what `engine/immerscore/hrtf.py` pins today

| Constant | Today | Proposed | Why |
| --- | --- | --- | --- |
| `DATASET` | "SADIE II, D2 (Neumann KU100), 48 kHz" | "SADIE II, D1 (Neumann KU 100), 48 kHz" | D2 is the KEMAR in York's listing (via search) and in two independent third-party notices |
| `URL` | `https://www.york.ac.uk/sadie-project/Resources/SADIEIIDatabase/D2/D2_HRIR_SOFA.zip` | The Zenodo URL above | The York path was never checked; the Zenodo record is the citable version 2-2, publishes checksums, and version 2-2 corrected the D2 archive (third-party report), so older copies of D2 differ |
| `FILE` | `D2_48K_24bit_256tap_FIR_SOFA.sofa` | `D1_48K_24bit_256tap_FIR_SOFA.sofa` | Same reason |
| `SHA256` | `None` | The hash printed by the first download, once it matches the value above | PRD 21 Q20 |
| `LICENSE` | Apache-2.0 | Unchanged | Confirmed by every source found |

If the owner prefers to keep D2 (KEMAR), only the labels in `hrtf.py`, `docs/third-party.md` and `docs/decisions.md`
need fixing. Update: the proposed `DATASET`, `URL` and `FILE` are now in `hrtf.py`; `SHA256` waits for the owner's first
download.

## Recommended engine order for spike S2

To try first on the owner's Mac. `file` stays in the `sing` list as today (it only plays cues that give `file=`).

```yaml
sfx:   [stableaudio3, woosh, library, fake]   # stableaudio3 = mlx-community/stable-audio-3-small-sfx
music: [stableaudio3, library, fake]          # stableaudio3 = mlx-community/stable-audio-3-small-music
sing:  [soulx, file, fake]                    # expect the humming to come from a recording (file=)
```

Reasons, in plain terms:

- Stable Audio 3 small comes first for SFX and music because it runs on the Mac's GPU through a library the engine
  already uses, covers every duration the story asks for, and its license allows the tests and a small commercial
  start. Woosh may sound better on short effects, so S2 compares the two on prompts 3 and 4, and the order flips for
  `sfx` only if Woosh clearly wins (its license would then block commercial use of those cues).
- Music gets only Stable Audio 3 small, with medium (MLX) as the upgrade if the cello drone sounds thin. No other
  local music model found has a license that is clearly better.
- Singing stays as the PRD wrote it, but S2 should not spend more than its 2 hours on SoulX-Singer: the cue is heard
  behind a window, and a phone recording is enough (PRD 19).
- The ElevenLabs engine is not in the list. Add it after `stableaudio3` only if the owner accepts an API engine
  despite D3.

## What the owner must still measure in S2

Per candidate, on the 32 GB MacBook Pro, with no other large app open:

| Measure | How | Pass |
| --- | --- | --- |
| It installs and runs | `mlx-audio[music]` in the engine environment; Woosh and SoulX-Singer in their own cloned repositories | A WAV from prompt 3 |
| Load time | Time from `load()` to ready, first run (download excluded) and second run | Note it |
| Speed | Seconds of compute per second of audio, for 4 s (prompt 3) and 30 s (prompt 1); `mlx-audio` prints `real_time_factor` | A cold render of the story stays within the 45-minute target of M3 |
| Peak memory | `result.peak_memory_usage` for MLX; peak RSS (Activity Monitor or `psutil`) for PyTorch; free RAM before and after load | At least 20% of RAM free (about 6.4 GB) at all times |
| Determinism | Same prompt and seed twice | Same audio (MPS may not be exactly deterministic: note it) |
| Quality | Listen on headphones to the 5 prompts, 2 seeds each, score 1 to 5, note artifacts | Average at least 3.5, no prompt below 3 |
| Loops | Render prompts 1 and 2 through the engine (`loop`) and read the loop seam warning | No audible seam |
| License | Accept the Hugging Face gate of the Stability weights; read the model card's license line for each model used; record each in `docs/third-party.md` | Every asset's license is in the lock and manifest |
| HRTF | `immerscore doctor --fetch-assets` with the D1 settings; compare the printed SHA-256 with the value above; open the SOFA file's `License` attribute; run the left/right test with `spatial.mode: hrtf` | Hash pinned, test green |

## Results on the build machine (2026-12-29)

Spike S2 asks for a run on the owner's Mac. This first run was on the build machine instead: Linux x86_64, 4 vCPU,
16 GB, no GPU, with MLX 0.33 for Linux CPU and mlx-audio 0.6.13. Its speeds say nothing about the Mac. What it does
show: the models download, the engine's `stableaudio3` adapter makes real sound, and the prompts mostly work.

Setup notes for a Linux CPU run (not needed on the Mac):

- The `mlx-cpu` wheel links the reference BLAS, which is about 75 times slower than OpenBLAS on a matrix product.
  Preloading OpenBLAS (`LD_PRELOAD=.../libopenblas.so.0`) fixed it.
- The `mlx-community` Stable Audio 3 small repositories are not gated: they downloaded without a Hugging Face login.
  Their license line is `stable-audio-community`, as in `docs/third-party.md`. The upstream `stabilityai` repositories
  are gated.

Generation with the script of `docs/setup.md`, section 2 (8 steps):

| Prompt | Seconds asked | Compute, seed 1 / seed 2 | CLAP match, seed 1 / seed 2 | Level (RMS) |
| --- | --- | --- | --- | --- |
| 1 rain | 30 | 64 s / 71 s | 0.44 / 0.56, own prompt first | -31 / -29 dBFS |
| 2 sluice gate | 30 | 80 s / 85 s | 0.25 / 0.12, rain ranked first | -28 / -28 dBFS |
| 3 door, then steps | 4 | 32 s / 34 s | 0.23 / 0.21, own prompt first | -35 / -35 dBFS |
| 4 bell | 5 | 40 s / 41 s | 0.46 / 0.44, own prompt first | -33 / -31 dBFS |
| 5 cello drone (small-music) | 30 | 84 s / 66 s | 0.46 / 0.30, own prompt first | -21 / -21 dBFS |

- Load: 29 s for small-sfx and 32 s for small-music on the first run, 1 s once cached. Peak MLX memory 2.7 GB for
  each model; free RAM stayed at 73% or more.
- Determinism: the same prompt and seed gave the same audio, sample for sample, and another seed gave other audio
  (CPU; the Mac's GPU may differ).
- CLAP match: the cosine similarity of each clip with its prompt by the CLAP model `laion/clap-htsat-unfused`, and
  whether the clip is closer to its own prompt than to the four others. It is a rough automatic check, not a
  listening score: 8 clips of 10 rank their own prompt first. Both sluice clips sound closer to "rain" than to an
  iron gate, so prompt 2 is the one to listen to first. A more concrete prompt (for example "water slamming
  against a metal gate, heavy splashes, metallic impacts") may help.
- The engine adapter, run on the bell without `dur`: 5 s generated, resampled to 48 kHz, silence cut to 4.17 s,
  peak -7 dBFS. The adapter works end to end.

Whole story with real sounds: `immerscore render` of the reference story in a scratch copy, with `stableaudio3` for
the 17 ambience, effect and music assets, the `hrtf` spatializer and placeholder (`fake`) voices. The 17 takes took
about 15 minutes here. Every blocking eval that could be measured passed: loudness -16.00 LUFS, variant match
0.00 LU, true peak -2.18 dBTP at most, no clipping, talk clips within 0.01 LU, left and right 1.90 dB at least. The two
loop seams scored 0.1 dB and 1.2 dB (warning above 3 dB). The two speech evals were skipped, since the voices were
placeholders. The `SING` cue has no recording yet and used the `fake` engine.

Voices: Voxtral (4-bit) loaded in 40 s and said "Je ne l'ouvrirai pas." with `fr_male`, which Whisper large-v3-turbo
transcribed exactly. But 4-bit models run on one CPU core in MLX for Linux: 85 s per 80 ms frame, about 1000 times
slower than real time, so the voices of the story can only be generated on the Mac.

Still for the owner: listen to the 10 clips and score them (pass: an average of 3.5, no prompt below 3), and measure
speed and memory on the Mac.

## Proposed open questions (for PRD 21)

| Question | Conservative default |
| --- | --- |
| Is an API engine for sound effects allowed, given D3 (all audio rendered with local models)? | No API engine until the owner says yes |
| Woosh's weights are non-commercial. Keep Woosh assets if a paid product follows the tests? | Use Woosh only if it clearly beats Stable Audio 3, and mark its assets `CC-BY-NC-4.0` |
| SADIE II D1 (KU 100) or D2 (KEMAR)? | D1, the KU 100, preferred in the authors' listening test |
| Where should the SADIE II file come from: York or Zenodo? | Zenodo record 12092466, version 2-2 |

## Sources

Read directly:

- Stable Audio 3: [README](https://github.com/Stability-AI/stable-audio-3/blob/main/README.md),
  [inference guide](https://github.com/Stability-AI/stable-audio-3/blob/main/docs/workflows/inference.md),
  [prompting guide](https://github.com/Stability-AI/stable-audio-3/blob/main/docs/guides/prompting.md),
  [MLX README](https://github.com/Stability-AI/stable-audio-3/blob/main/optimized/mlx/README.md),
  [model.py](https://github.com/Stability-AI/stable-audio-3/blob/main/stable_audio_3/model.py),
  [model_configs.py](https://github.com/Stability-AI/stable-audio-3/blob/main/stable_audio_3/model_configs.py),
  [pyproject.toml](https://github.com/Stability-AI/stable-audio-3/blob/main/pyproject.toml).
- Stability AI Community License text: [stable-fast-3d LICENSE.md](https://github.com/Stability-AI/stable-fast-3d/blob/main/LICENSE.md).
- mlx-audio: [README](https://github.com/Blaizzy/mlx-audio/blob/main/README.md),
  [Stable Audio 3 page](https://github.com/Blaizzy/mlx-audio/blob/main/docs/models/music/stable-audio-3.md),
  [PyPI 0.6.11](https://pypi.org/project/mlx-audio/0.6.11/) (wheel opened: `mlx_audio/music/models/stable_audio_3/`).
- Woosh: [README](https://github.com/SonyResearch/Woosh/blob/main/README.md),
  [test_Woosh-DFlow.py](https://github.com/SonyResearch/Woosh/blob/main/test_Woosh-DFlow.py),
  [test_Woosh-Flow.py](https://github.com/SonyResearch/Woosh/blob/main/test_Woosh-Flow.py),
  [gradio_Woosh-DFlow.py](https://github.com/SonyResearch/Woosh/blob/main/gradio_Woosh-DFlow.py),
  [api/compute_agent.py](https://github.com/SonyResearch/Woosh/blob/main/api/compute_agent.py),
  [pyproject.toml](https://github.com/SonyResearch/Woosh/blob/main/pyproject.toml).
- SoulX-Singer: [README](https://github.com/Soul-AILab/SoulX-Singer/blob/main/README.md),
  [LICENSE](https://github.com/Soul-AILab/SoulX-Singer/blob/main/LICENSE),
  [cli/inference.py](https://github.com/Soul-AILab/SoulX-Singer/blob/main/cli/inference.py),
  [requirements.txt](https://github.com/Soul-AILab/SoulX-Singer/blob/main/requirements.txt).
- ElevenLabs: [Python SDK client](https://github.com/elevenlabs/elevenlabs-python/blob/main/src/elevenlabs/text_to_sound_effects/client.py),
  [sound effects skill](https://github.com/elevenlabs/skills/blob/HEAD/sound-effects/SKILL.md),
  [PyPI](https://pypi.org/project/elevenlabs/).
- Others: [MMAudio README](https://github.com/hkchengrex/MMAudio/blob/main/README.md),
  [TangoFlux README](https://github.com/declare-lab/TangoFlux/blob/main/README.md) and
  [LICENSE.md](https://github.com/declare-lab/TangoFlux/blob/main/LICENSE.md),
  [AudioCraft README](https://github.com/facebookresearch/audiocraft/blob/main/README.md) and
  [MUSICGEN.md](https://github.com/facebookresearch/audiocraft/blob/main/docs/MUSICGEN.md),
  [diffusers AudioLDM 2 docs](https://github.com/huggingface/diffusers/blob/main/docs/source/en/api/pipelines/audioldm2.md),
  [ACE-Step 1.5 README](https://github.com/ace-step/ACE-Step-1.5/blob/main/README.md) and
  [INFERENCE.md](https://github.com/ace-step/ACE-Step-1.5/blob/main/docs/en/INFERENCE.md),
  [ACE Music v1 Flash README](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/main/README.md),
  [stable-audio-tools on PyPI](https://pypi.org/project/stable-audio-tools/).
- PyPI metadata for macOS arm64 wheels: torch 2.2.0, 2.7.1 and 2.8.0, torchaudio 2.7.1 and 2.8.0, mlx 0.32.5.

Known only through web search (host blocked here; confirm on the page):

- Hugging Face model cards: [stabilityai/stable-audio-3-small-sfx](https://huggingface.co/stabilityai/stable-audio-3-small-sfx),
  [stabilityai/stable-audio-3-small-music](https://huggingface.co/stabilityai/stable-audio-3-small-music),
  [Soul-AILab/SoulX-Singer](https://huggingface.co/Soul-AILab/SoulX-Singer),
  [cvssp/audioldm2](https://huggingface.co/cvssp/audioldm2),
  [mlx-community/SoulX-Singer](https://huggingface.co/mlx-community/SoulX-Singer).
- Papers: [Stable Audio 3, arXiv 2605.17991](https://arxiv.org/abs/2605.17991),
  [Woosh, arXiv 2604.01929](https://arxiv.org/abs/2604.01929),
  [SoulX-Singer, arXiv 2602.07803](https://arxiv.org/abs/2602.07803).
- [Sony AI blog on Woosh](https://ai.sony/blog/introducing-woosh-sony-ais-sound-effect-foundation-model),
  [Stability AI license page](https://stability.ai/license),
  [ElevenLabs help center: publishing content](https://help.elevenlabs.io/hc/en-us/articles/13313564601361),
  [ElevenLabs API reference](https://elevenlabs.io/docs/api-reference/text-to-sound-effects/convert).
- HRTF: [SADIE II project page](https://www.york.ac.uk/sadie-project/database.html),
  [Zenodo record 12092466](https://zenodo.org/records/12092466),
  [SADIE II paper](https://doi.org/10.3390/app8112029),
  [HUTUBS, DOI 10.14279/depositonce-8487](https://doi.org/10.14279/depositonce-8487),
  [MIT KEMAR](https://sound.media.mit.edu/resources/KEMAR.html).
- Third-party notices that quote the SADIE II and MIT KEMAR pages and pin archive hashes (secondary, used only as a
  cross-check): [marathon-spatial PROVENANCE.md](https://github.com/theisegoria/marathon-spatial/blob/main/data/hrtf/PROVENANCE.md),
  [music-skill THIRD_PARTY.md](https://github.com/owoevan-dev/music-skill/blob/main/THIRD_PARTY.md).
