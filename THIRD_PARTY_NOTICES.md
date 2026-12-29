# Third-party notices

ASNAM AI Studio original source code is licensed under the MIT License.

This project depends on third-party software. Those components remain under their own licenses. This file will be expanded as dependencies are added.

## Direct runtime and development dependencies

| Component | Role | License |
| --- | --- | --- |
| Tauri | Desktop shell | Apache-2.0 OR MIT |
| React | User interface | MIT |
| Vite | Frontend tooling | MIT |
| FastAPI | Local HTTP API | MIT |
| Uvicorn | ASGI server | BSD-3-Clause |
| Pydantic | Validation | MIT |
| SQLAlchemy | SQLite ORM | MIT |
| psutil | Hardware monitoring | BSD-3-Clause |
| nvidia-ml-py | NVIDIA GPU monitoring | BSD |
| Starlette | FastAPI dependency | BSD-3-Clause |
| httpx | Local engine HTTP client | BSD-3-Clause |
| react-markdown | Chat Markdown rendering | MIT |
| remark-gfm | GitHub-flavored Markdown | MIT |
| llama.cpp b13710 | Local LLM inference runtime | MIT |
| Playwright | Isolated research browser automation | Apache-2.0 |
| Chromium (Playwright build) | Research browser runtime | BSD-style Chromium licenses |
| comtypes | Windows UI Automation | MIT |
| websockets | ComfyUI preview stream | BSD-3-Clause |
| Piper 1.9.2 | Local CPU speech synthesis | GPL-3.0-or-later |
| Piper `en_US-joe-medium` | English voice | CC0 |
| Piper `ru_RU-denis-medium` | Russian voice | CC0 |
| Playwright ffmpeg build | Browser screenshot helper only | LGPL |
| soundfile / libsndfile | Local WAV to OGG speech export | BSD-3-Clause / LGPL-2.1 |
| NumPy | Array support for local audio export | BSD-3-Clause |

## Planned integrations

These are not bundled yet. Each will be reviewed before inclusion:

| Component | Intended use | Notes |
| --- | --- | --- |
| Ollama | Optional external LLM runtime | MIT |
| LM Studio | Optional external integration | Proprietary application; not a required dependency |
| ComfyUI | Image generation backend | GPL-3.0 |
| Silero TTS | Optional local speech | Verify before redistribution |
| Kokoro TTS | Optional local speech | Apache-2.0 for official weights |
| VOICEVOX | Optional Japanese speech | VOICEVOX terms; not bundled |
| whisper.cpp | Optional local speech recognition | MIT |
| Hugging Face Transformers / PEFT | Language-model training | Apache-2.0 |
| Kohya sd-scripts | Image LoRA training | Apache-2.0 |

## Models

Model weights are **not** included in this repository. Downloading a model requires accepting that model's license. Public download availability does not mean unrestricted redistribution.

Local language models use separately downloaded compatible weights. The inference stack is not limited to Qwen; consult each model license before downloading or redistribution.

## Notes

- ComfyUI is GPL-3.0. If it is distributed together with ASNAM AI Studio, the combined distribution obligations must be reviewed. The current plan is to treat ComfyUI as an optional backend installed from its official source.
- GPU drivers and CUDA runtime components are provided by NVIDIA under NVIDIA's terms and are never installed automatically.
