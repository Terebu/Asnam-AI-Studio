# AMCC — specialized Ren’Py audit in ASNAM AI Studio

This feature embeds the ASNAM-owned **Mobile Compatibility Checker v0.1.0** scanner (pinned [Terebu/ASNAM-AMCC](https://github.com/Terebu/ASNAM-AMCC) commit `8cdeb906c2890ea66247903f5d4c951a5dfcf796`). The Studio does not ask an LLM to infer the results. The same scanner checks resources and script references, validated ZIP/APK/IPA/RPA inventory, JSON, CRC/SHA-256 (optional), and the logical/physical path model for Windows, Android, and iOS. See `backend/asnam/vendor/amcc/ORIGIN.md` for source provenance and integration-only safeguards.

## Manually check a release

1. In **Permissions**, authorize the directory containing the project or archive. AMCC refuses inputs outside configured roots. An `ask` filesystem policy requests one-scan confirmation; `deny` stops the scan.
2. Open **AMCC** in the Studio navigation. Paste the actual absolute local path, or select an authorized root. Choose the platform, Ren’Py version, and project type (`auto`, `mod`, `full`). Optionally provide authorized local base-game/SDK paths and paste the traceback. Click **Run AMCC**.
3. View the severity counts, grouped causes, modeled loader outcomes and individual findings. A filter and search help identify confirmed problems. Export the entire local result as JSON and share it only if appropriate: it includes local paths.
4. Separately test on a physical device. `UNVERIFIED` does not mean an error. Zero `CRITICAL`/`ERROR` does not guarantee device launch; this is static analysis, not a simulator/emulator or compatibility certificate.

Ordinary chat and Persistence agent tools can call `amcc_scan` with a path (default current authorized workspace), target `platform`, `renpy`, and `kind`. A compact result conveys actual severity counts and selected high-severity findings; the full report is available by running AMCC manually. The tool never rewrites sources or archives, installs SDKs, or executes Ren’Py lint/game scripts. Path authority stays outside the model; temporary project roots never expand configured global roots.

## Bounds and local API

`POST /api/amcc/scan`: local read-only request; one scan at a time; limits: 120s cooperative budget, 30,000 entries, 8 GiB aggregate, 4 MiB text, 16 MiB index and 8,000 findings; budget-limited results explicitly marked incomplete. Nested RPA scratch, if needed, is temporary and placed inside the Studio data drive, but never inside the selected project/base/SDK. No model or internet connection required. Only regular, authorized local inputs are accepted; linked or escaped game/SDK roots are rejected, archive traversal is not extracted.
