# Third-party models, datasets and sounds

Every model, dataset and sound library used to produce Earscape audio, with its license (PRD 17.7). Every rendered asset also carries its license in `score.lock.json` and in `manifest.json`.

| Name | Use | License | Commercial use | Notes |
| --- | --- | --- | --- | --- |
| Voxtral 4B TTS, `mlx-community/Voxtral-4B-TTS-2603-mlx-4bit` | Voices (`voxtral` engine) | CC BY-NC 4.0 | No | Tests are non-commercial. Replace or license before any paid use |
| Chatterbox, `mlx-community/chatterbox-fp16` | Voice cloning from a reference recording (`chatterbox` engine) | MIT | Yes | Only synthetic voices or recordings of people who agreed in writing |
| Whisper large-v3-turbo, `mlx-community/whisper-large-v3-turbo` | Local transcription for the CER eval (`mlx-whisper`) | MIT | Yes | Used only to score takes; never heard by listeners |
| Mistral transcription and chat models (API) | Speech-to-text and intent mapping in talk scenes (M5) | Mistral API terms | Yes | Model ids live in `TALK_STT_MODEL` and `TALK_LLM_MODEL` |

Sound effect, music and singing engines are added here after spike S2. HRTF datasets are added here when one is chosen (PRD 21, Q4).
