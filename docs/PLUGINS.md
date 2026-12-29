# Plugin API

API version: `1.0`

Each plugin lives in its own folder under the application `plugins` directory and must provide `plugin.json`:

```json
{
  "id": "example-renpy",
  "name": "Example Ren'Py tools",
  "version": "0.1.0",
  "capabilities": ["renpy"],
  "permissions": ["filesystem"]
}
```

Allowed capabilities:

- `sprite_animation`
- `renpy`
- `image_processing`
- `audio_processing`
- `inference_engine`
- `project_tool`

Plugins must declare the permission keys they need. They cannot bypass the Security Guardian, Resource Governor, or Storage Governor.

Phase 5 discovers and validates manifests. It does not execute plugin code automatically. Future integrations include SAE-style sprite animation engines, Ren'Py tools, image and audio utilities, additional inference engines, and project-specific tools.
