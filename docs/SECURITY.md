# Security

ASNAM AI Studio keeps security controls outside the language model.

## Defaults

- Local services bind to localhost.
- Internet, downloads, model downloads, training, external applications, uploads, execution of downloaded files, Computer Use, and microphone access default to denied.
- The language model cannot approve its own permissions or pass `approved=true` through agent tools.
- Remote pages and downloaded documents are untrusted data. Instruction-like text is stripped or flagged and cannot change permissions.

## Downloads

1. Download permission is separate from execution permission.
2. Files are written through quarantine.
3. SHA-256 is recorded.
4. Microsoft Defender is invoked when available.
5. Authenticode status is recorded for Windows binaries when the check can run.
6. ZIP archives are rejected if they contain path traversal or absolute paths.
7. Execution of downloaded code is refused.

A file from GitHub, Hugging Face, or any other popular host remains untrusted until these checks run. A successful scan still does not authorize execution.

If Microsoft Defender is installed but disabled, command-line scans can return `0x800106ba`. The studio reports that antivirus scanning is unavailable, keeps the file untrusted, and does not change Windows security settings.

## Paths and uploads

Workspace and data-directory checks reject path traversal. External uploads stay denied unless the user authorizes them.

## Audit

Security events are stored in SQLite and `logs/security-audit.log` on the data drive.

## Profiles

- **Minimal** asks before internet, downloads, and computer observation.
- **Standard** keeps the default deny/allow_project mix and disables Computer Use.
- **Maximum** denies every permission except project filesystem access and disables Computer Use.
- **Custom** leaves the current user choices unchanged.

Computer Use, Persistence Mode, plugins, and terminal tools cannot approve their own permissions or bypass these profiles.
