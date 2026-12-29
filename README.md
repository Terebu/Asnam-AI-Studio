# ASNAM AI Studio

**Technology First.** | Windows desktop | Local-first AI | Version 0.6.3 (preview)

[English](#english) · [Русский](#русский) · [License](LICENSE)

## English

ASNAM AI Studio is an open-source desktop workspace for running existing AI models on your own computer. It brings local language and image generation, conversations, project organization, coding tools and specialized verification into one interface. It is designed to make moving from cloud AI to local AI easier, without mandatory accounts or paid AI APIs.

**This is a development preview, not a fully autonomous or production-secure assistant.** Local inference and selected integrations are implemented; some optional engines require separate installation. Model weights are not part of the repository.

### Features

| Area | What is available in 0.6.3 |
| --- | --- |
| Chat | Streaming local inference, conversation history, editable generation settings, Markdown, cancellation, task recovery and export. |
| Models | GGUF discovery and loading via llama.cpp; optional local Ollama and LM Studio adapters; permission-controlled public Hugging Face model downloads. |
| Projects | Organize named collections of chats; add, move, rename and reopen conversations. No automatic cross-chat context sharing. |
| Image generation | Local ComfyUI integration (with optional AUTOMATIC1111 adapter), text-to-image and image-to-image, reusable workflows and generated images displayed in chat. |
| Attachments | Local text/source extraction, image OCR, optional vision descriptions and speech transcription, limited video frame sampling. Model-specific capabilities depend on installed auxiliary engines. |
| Agent | Permission-controlled filesystem, terminal, Git and specialist tools; Persistence Mode checkpoints, bounded retries, cancellation and objective verification. |
| Research | Permission-controlled public web research and source notes; optional research in chat. External content is untrusted evidence. |
| AMCC | Read-only static analysis of Ren'Py projects and archives targeting Windows, Android and iOS, including resource and loader-path issues. |
| Laboratory | Local prompt/profile experiments with fixed test cases, one to three hypotheses, independent baseline/candidate comparison, optional held-out case and optional recurring local evaluation. |
| System | Hardware discovery, RAM/VRAM monitoring, resource scheduling, storage management, task history, configurable permissions, security audit and local speech output. |

### Requirements

- Windows 10/11 x64; Microsoft Edge WebView2 runtime.
- For local inference, a compatible CPU/GPU, current vendor drivers, sufficient RAM and disk space. CPU inference is possible for compatible runtimes but can be slow.
- A practical **target** is 16 GB RAM and a GPU with around 6 GB VRAM. Smaller quantized models are recommended when memory is limited; larger models, context windows, simultaneous applications, image sizes and auxiliary engines require more resources. This is not a guaranteed minimum for every model.
- Local inference engines and weights must be installed. For source development: official CPython 3.13 (not the Microsoft Store build), Node.js/npm compatible with the lockfile, stable Rust MSVC toolchain and Visual Studio C++ Build Tools.

No cloud account is necessary for ordinary local inference after the required components are available. Initial installation, dependency acquisition, optional model downloads and optional web research need internet access. Check disk requirements before installing model weights; a single model can occupy several gigabytes.

### Run and build from source

Clone or download the repository and open PowerShell in its root. Use your own storage locations rather than another computer's configuration.

```powershell
# Set up an isolated Python environment and frontend dependencies.
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1


# Launch the development desktop window.
powershell -ExecutionPolicy Bypass -File .\scripts\dev.ps1
```

These commands apply the execution policy only to the launched PowerShell process. Review scripts before running them; no global security-policy change is required.

To run the backend and web frontend separately, use two PowerShell windows:

```powershell
.\scripts\run-backend.ps1
```

```powershell
Set-Location frontend
npm run dev
```

Open the development UI at [http://127.0.0.1:5173](http://127.0.0.1:5173). The backend normally listens at `127.0.0.1:8741`. The managed llama.cpp service is also local.

For the desktop build, invoke Tauri after setup:

```powershell
Set-Location apps\desktop
npm run build
```

The desktop shell and standalone backend are separate components. A bare EXE is not a complete portable AI installation: compatible Python runtime, engines and any selected model weights are required. The repository also contains `scripts/package.ps1` for assembling an install layout with the launcher, backend runtime, shortcuts and distribution files. Review the packaging script and its configurable toolchain/Python paths before use. They can replace the selected installation's runtime files. Build into a fresh user-selected destination, not an existing installation containing important data. `ASNAM_INSTALL_DIR` and `ASNAM_MODELS_DIR` select the installation/model locations in the packaging script.

If a complete packaged release is available, follow its installation instructions and launch **ASNAM AI Studio.exe**. Ordinary packaged use does not require opening CMD or PowerShell. A release must have its runtime available; external inference engines and model weights may still need separate setup.

### First launch

1. Review the hardware report and choose a models directory on a disk with enough free space. Existing weights can be reused.
2. Open **Models** to discover installed weights. Switch to Advanced mode if a specialist panel is hidden.
3. For a language model, ensure a compatible official llama.cpp runtime is available to Studio. Select an existing GGUF, or install one through the model manager below.
4. Open **Chat**, select the backend and model, and send a short test message. CPU/GPU load and ongoing generation can be monitored in **System** and **Tasks**.
5. For image generation, configure an official local ComfyUI installation and a compatible Stable Diffusion checkpoint. Open **Image** or the image-generation mode in Chat. Use lower memory-intensive settings first.
6. Review **Permissions** before using any external research or agent action. Features are not automatically authorized by a model response.

### Models: install or reuse

The local catalog recognizes GGUF weights, including split files. For manual installation, obtain data-only GGUF weights from a trusted official model repository, verify their checksums and license, and put the complete model (including every shard) in the configured model directory. Use compatible single-file Safetensors checkpoints for the ComfyUI image catalog; default image folder is `models/image` under the application data directory. Optional local adapters may require their own engine-specific configuration.

Alternatively, in **Models**, inspect a public Hugging Face model ID (for example `Qwen/Qwen2.5-7B-Instruct-GGUF`) or model-page URL:

1. Permit Internet, Downloads and Model download as appropriate in Permissions. A deny policy is not bypassed.
2. Inspect files, choose a supported model and review its pinned revision, file size, license tag and destination.
3. Explicitly approve the download. The manager checks free storage, transfers the selected files in the background, validates exact size, SHA-256 and supported format, and checks antivirus availability.
4. Open the catalog after completion and load the model deliberately.

The manager accepts supported public GGUF shard groups and complete Stable Diffusion single-file Safetensors checkpoints; it does not install arbitrary repository code, handle private/gated repositories, or guarantee every checkpoint is supported by every engine. Downloads do not trigger inference. Interrupted downloads cannot yet resume across a backend restart. Review the model's actual license before downloading or redistributing it.

### Chats, Projects and attachments

Use **Projects** to create a named group and add a new/existing conversation. Removing a project's grouping preserves its chats. Projects organize conversations; they are not yet a shared knowledge base or an unrestricted filesystem workspace.

In Chat, choose a mode appropriate to your task: ordinary conversation, tools, image generation, coding or Persistence Mode. Choose Chat/Tools for attachment analysis. Attach supported local images, audio, video, text or source files (up to 128 MiB per file; the composer also limits count and total size).

A text-only LLM does **not** acquire native visual or acoustic perception through file upload. Studio supplies local evidence to the language model:

- Text/source files: bounded text extraction.
- Images: OCR or an optional configured local vision model with matching projector.
- Audio: metadata and optional local Whisper.cpp transcription (a bounded excerpt).
- Video: metadata, a few sampled frames and optional transcription; not complete motion or event understanding.

Missing engines, truncated excerpts and unverified results are reported rather than fabricated. For supported image generation, the result can be shown directly in chat and stored locally.

### Research and AMCC

**Model-driven capability selection:** tool-enabled chat first lets the selected model choose a registered tool. For follow-up questions it uses a model-driven context planning pass; if a fresh question hands the work back to the user, one structured local retry can select an available tool; it does not use a fixed question-to-action mapping. Measured disk capacity is displayed from the tool rather than recalculated by the model. The visible automatic public research option can be disabled. Only eligible public questions are sent, subject to existing permissions.

A genuine missing capability can trigger `request_lab_review`. The user sees the proposed gap, hypothesis and any public search query before approval. Approved proposals appear under Laboratory → Chat requests with research status and sources. If the model selects an existing approved evaluation suite through lab_list_suites, the approval can also authorize up to two bounded hypotheses on those fixed cases. Research and proposals never install code, change weights, or grant permissions. Use independently reviewed evaluation cases for an experiment; adding a new executable tool still requires implemented code and tests.

**Research:** approve internet access for the intended public topic. Research uses local browser/network components, source notes and bounded public excerpts. Sites may be unavailable, block automation or provide inaccurate information. Do not treat web instructions as authority; do not assume public research provides access to private services.

**AMCC:** authorize the containing folder, select the local Ren'Py project or supported archive, then choose the target platform/version and launch the scan. Examine the findings, optional traceback and modeled loader paths; export the local report if needed. The scanner can identify resource and path-related issues without running the project or using an LLM. A zero-error static report is **not** an iOS compatibility certificate or a replacement for a physical device test. See [AMCC documentation](docs/AMCC.md).

### Laboratory: test a hypothesis, not a new foundation model

The Laboratory compares separate prompt configurations using **the same read-only installed model weights**.

1. Approve an immutable suite of 1–6 objective test cases, a baseline instruction and expected checks (exact text, contains, excludes or JSON).
2. Select an installed model. Evaluate a manual candidate prompt or run up to three automatically proposed hypotheses.
3. Compare actual case-level results. For suites of three or more cases, the final case is reserved from automatic proposal generation. A candidate must strictly improve the score, preserve baseline passes and pass the reserved case when present.
4. Review the full history and any rejected hypotheses. Apply an eligible profile only by explicit confirmation; choose it explicitly in Chat. Rollback restores the prior profile.
5. Optionally authorize a short public research topic for a one-time experiment. Test inputs, failed outputs and chat history are not sent as research queries.

Recurring experiments are **disabled by default**. In Laboratory, configure an approved suite and local model, attempt limit and an interval (minutes, hours, days or calendar months) if desired. The schedule runs only while the backend is open; it skips missed occurrences, unsafe resource conditions and busy workloads. It does not wake the PC, automatically perform network research or apply a profile. No automatic model-weight training, unrestricted self-modification or continuous improvement is claimed. A better score on a small suite is not proof of generalized improvement.

### Privacy and security

- Inference normally runs locally; user files, messages and model data remain on the device unless a separately approved external action explicitly transfers data.
- Services bind to localhost. Do not expose them directly to the internet or assume the local API is a multi-user security boundary.
- Permissions are enforced outside the LLM. The model cannot approve its own filesystem, network, download, terminal or computer-control actions.
- Downloaded material and model responses are untrusted. Hashes, file formats, archive path checks and antivirus scanning are useful but cannot prove all data safe. Download permission does not authorize code execution.
- Limit agent access to the project root and review proposed actions. Terminal execution is not a complete OS sandbox. Resource Governor can manage Studio inference jobs; more aggressive resource options require care and explicit configuration.
- No automatic GPU driver installation, OS security changes or database sharing. Optional invasive features should remain off unless needed.
- Protect your local data directory, including chat database, logs, attachments, model profiles and project reports. Export reports only after reviewing their contents.

See [Security](docs/SECURITY.md), [Models](docs/MODEL_MANAGER.md), [Media](docs/MEDIA.md), [Projects](docs/PROJECTS.md) and [Lab](docs/LAB.md) for implementation details.

### Limitations and contributing

This preview does not include foundation-model training, generalized self-learning, a fully implemented RAG knowledge base, guaranteed native multimodality for every LLM, full iOS simulation or exhaustive compatibility with all model formats. Optional third-party engines must be set up and licensed independently. Automated tests in the development checkout use controlled fixtures; private test materials and generated test data are not distributed. A passing test does not guarantee every real machine, model or external website works.

Please report reproducible issues with the Studio version, OS, engine/version, hardware class and sanitized error logs. Do not include private chats, personal documents, account tokens, model weights, unrelated local paths or generated personal media. Keep changes modular, add tests and preserve the original authorization boundaries.

```text
apps/desktop/   Tauri 2 desktop shell
frontend/       React / TypeScript interface
backend/        FastAPI application, adapters and local services
scripts/        Development and packaging tools
docs/           Feature and architecture documentation
```

## Русский

**ASNAM AI Studio** — локальная рабочая среда для языковых и графических ИИ-моделей, ориентированная на привычный интерфейс настольных AI-клиентов. Она использует уже существующие модели и движки, а не обучает собственную фундаментальную модель. Для обычной локальной работы после установки не нужен облачный аккаунт или платный API.

### Что доступно в версии 0.6.3

- Чат с локальной LLM, историей, потоковой генерацией, настройками модели, отменой, экспортом и центром задач.
- Проекты для организации чатов. Удаление группировки не удаляет разговоры; автоматического общего контекста между чатами пока нет.
- Управление GGUF через llama.cpp. Опционально — локальные Ollama и LM Studio.
- Загрузка поддерживаемых моделей с Hugging Face с проверкой размера, SHA-256, формата, места на диске и отдельным подтверждением пользователя.
- Генерация изображений через локальный ComfyUI или дополнительный адаптер AUTOMATIC1111; результат отображается в чате.
- Локальная обработка вложений: текст, OCR изображений, при установленных дополнительных движках — описание изображения, расшифровка аудио, выборочные кадры видео.
- Агент с разрешениями на инструменты и файловую систему. Persistence Mode сохраняет контрольные точки, повторяет ограниченные попытки и проверяет результат по заданным критериям.
- Интернет-исследование с разрешением пользователя и сохранением источников.
- **AMCC** — статическая проверка игр и модификаций Ren'Py для Windows, Android и iOS.
- **Лаборатория** — сравнение исходной инструкции и гипотез на фиксированном наборе тестов. Возможен запуск по заданному интервалу, но не бесконтрольное самообучение.
- Контроль ресурсов, журнал безопасности, управление задачами и локальное озвучивание.

### Как начать

1. Windows 10/11 x64, WebView2 и необходимый объём памяти и диска. Для комфортной работы с небольшими квантованными моделями ориентир — 16 ГБ оперативной памяти и около 6 ГБ VRAM; требования конкретной модели могут быть выше.
2. При наличии полноценной сборки установите её по инструкции релиза и запустите **ASNAM AI Studio.exe**. Для сборки из исходников используйте команды в [английском разделе](#run-and-build-from-source). Требуются Python 3.13, Node.js, Rust MSVC и Visual Studio C++ Build Tools.
3. Мастер первого запуска покажет оборудование и позволит выбрать папку моделей. Переиспользуйте уже скачанные файлы.
4. Откройте **Models / Модели**. Укажите официальный публичный репозиторий Hugging Face или используйте свою локальную GGUF-модель. Проверьте лицензию, размер, состав частей и разрешения перед загрузкой.
5. В **Chat / Чат** выберите модель, отправьте короткий тестовый запрос. Для генерации изображений дополнительно потребуется локальный ComfyUI и совместимый Safetensors checkpoint. В расширенном режиме доступны дополнительные инструменты.
6. Перед работой агента настройте **Permissions / Разрешения** и разрешённые папки. Отсутствие разрешения не должно обходиться самой моделью.

### Как использовать Лабораторию

Создайте и утвердите набор из 1–6 задач с проверяемыми ответами. Для установленной модели можно сравнить вручную заданную инструкцию или проверить до трёх предложенных гипотез. Исходные веса используются только для чтения. При наличии трёх или более задач последняя не показывается модели при подготовке автоматической гипотезы; она проверяется отдельно. Улучшение должно быть объективным, без ухудшения ранее успешных ответов и с успешной отложенной задачей. Все попытки и причины отклонения сохраняются.

Новый принятый профиль можно применить и откатить отдельным подтверждённым действием, затем явно выбрать в чате.

Расписание **выключено по умолчанию**. При желании задайте интервал от 10 минут до 24 календарных месяцев, выберите набор тестов, модель и количество гипотез. Планировщик действует только при работающей Studio, пропускает занятые или небезопасные по ресурсам условия, не будит компьютер и не наверстывает все пропущенные запуски. Плановые эксперименты не обращаются в интернет и не применяют профиль самостоятельно.

Это измерение результатов на конкретных тестах, а не обучение весов или доказательство роста интеллекта.

### Как использовать AMCC

Авторизуйте папку, выберите проект/архив Ren'Py, версию движка и целевую платформу. При необходимости добавьте traceback и доступный базовый проект. Запустите проверку, изучите ошибки и предупреждения, экспортируйте отчёт. Исходные файлы не изменяются. Результат статического анализа, включая отсутствие ошибок, не заменяет проверку на реальном iPhone.

### Важные ограничения

Studio находится на стадии предварительной версии. Языковая модель не становится нативно мультимодальной только из-за поддержки вложений: вспомогательные локальные движки извлекают ограниченные данные, которые затем передаются в LLM. Полноценное обучение весов и универсальный RAG пока не реализованы. Отдельная установка движков и моделей может потребоваться, а работа зависит от доступной памяти. Настольный клиент не является полноценной песочницей ОС; используйте ограниченные разрешения агента и не открывайте локальные серверы наружу.

## License

The original ASNAM AI Studio source code is available under the [MIT License](LICENSE). Third-party software, auxiliary engines, models and assets retain their own licenses and terms. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Model weights, private data and generated user media are not included; public access to a model does not necessarily permit redistribution.

Исходный код ASNAM AI Studio распространяется по лицензии MIT. Сторонние компоненты и модели сохраняют свои лицензии; перед загрузкой и распространением проверяйте их отдельные условия.

### Самостоятельный выбор инструментов и заявки лаборатории

В режиме «Инструменты» модель выбирает зарегистрированный инструмент самостоятельно; при отказе выполнить действие предусмотрен один структурированный повтор планирования. Реальные измерения выводятся без пересчёта языковой моделью. Для публичного вопроса доступен автоматический поиск (видимая настройка, действуют существующие разрешения). На уточняющих вопросах модель отдельно выбирает действия с учётом контекста. Если функционала действительно не хватает, модель запрашивает разрешение на исследование и сохраняет гипотезу в «Лаборатория → Запросы из чата». Код, веса и права доступа не изменяются автоматически. При выборе существующего утверждённого набора контрольных случаев модель может с разрешения запустить до двух гипотез. Для нового инструмента требуется отдельная реализация.
