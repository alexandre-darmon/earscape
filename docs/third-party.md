# Third-party models, datasets and sounds

Every model, dataset and sound library used to produce Earscape audio, with its license (PRD 17.7). Every rendered asset also carries its license in `score.lock.json` and in `manifest.json`.

| Name | Use | License | Commercial use | Notes |
| --- | --- | --- | --- | --- |
| Voxtral 4B TTS, `mlx-community/Voxtral-4B-TTS-2603-mlx-4bit` | Voices (`voxtral` engine) | CC BY-NC 4.0 | No | Tests are non-commercial. Replace or license before any paid use |
| Chatterbox, `mlx-community/chatterbox-fp16` | Voice cloning from a reference recording (`chatterbox` engine) | MIT | Yes | Only synthetic voices or recordings of people who agreed in writing |
| Whisper large-v3-turbo, `mlx-community/whisper-large-v3-turbo` | Local transcription for the CER eval (`mlx-whisper`) | MIT | Yes | Used only to score takes; never heard by listeners |
| Mistral transcription and chat models (API) | Speech-to-text and intent mapping in talk scenes (M5) | Mistral API terms | Yes | Model ids live in `TALK_STT_MODEL` and `TALK_LLM_MODEL` |
| SADIE II HRTF database, University of York: subject D2 (Neumann KU100 dummy head), `D2_48K_24bit_256tap_FIR_SOFA.sofa` | Head-related impulse responses for the `hrtf` spatializer (PRD 13.5.2). Downloaded by `immerscore doctor --fetch-assets` into `.cache/`, never committed | Apache 2.0 | Yes | Credit: SADIE II database, University of York (https://www.york.ac.uk/sadie-project/database.html). Not checked from the build machine, whose network blocked that site: the owner confirms the license on that page and pins the SHA-256 that the download prints before using `spatial.mode: hrtf` |
| Ollama translation model (`translate.model` in engines.yaml) | Translates cue descriptions into English prompts for sound and music models. The text is stored in the lock; listeners never hear the model | Depends on the model chosen (TODO) | Check before use | Add the chosen model and its license on this line |
| Sound library of the `library` engine (`library.path` in engines.yaml) | Sound effects and music read from local files | Per file, in the library's `index.csv`: CC0 expected | Per file | Each asset that uses a file carries its license in `score.lock.json` and `manifest.json`, and its source in the lock |

Sound effect, music and singing engines are added here after spike S2.

HRTF dataset choice: of the three candidates of PRD 13.5.2, SADIE II has the most permissive license (Apache 2.0 allows publishing audio rendered with it, commercial use included). HUTUBS (TU Berlin) is CC BY 4.0, which also allows it with credit; the terms of the MIT KEMAR SOFA files are less clear. SADIE II is also measured at 48 kHz, the rate of the engine.
