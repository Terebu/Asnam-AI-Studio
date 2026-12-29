# Chat Projects

The desktop Projects workspace groups existing or new conversations into named, local folders. It does not execute models, download data or modify message content when chats are moved. Creating a project chat creates an empty conversation so the user can choose an available model in Chat. Removing the project or a chat from the project preserves the history and its messages.

Persistence uses additive `chat_projects` and `chat_project_conversations` tables created on database startup. One chat may belong to one project; assigning it to another project moves its link. The SQLite association foreign keys cascade on project or chat deletion. Existing `conversations` records and `chat_messages` schema are not migrated.

Routes under `/api/projects`: `GET /`, `POST /`, `GET /{id}`, `PUT /{id}`, `DELETE /{id}`, `POST /{id}/conversations`, `PUT /{id}/conversations/{conversation_id}`, `DELETE /{id}/conversations/{conversation_id}`. Direct route to select a project: `/projects?project={id}`.

Scope is conversation organization. Project-specific retrieval, per-project model settings, agents and project filesystem workspaces are not implemented by this module. The project does not share hidden conversation context with other chats.
