# Privacy

FolderPilot is local-first. This page describes what the app reads, stores and sends in beta `0.1.0b1`.

## What stays on your Mac

- **Files.** FolderPilot reads names, sizes and hashes, and bounded text excerpts from supported formats. It never uploads files.
- **History, preferences and cache.** Stored in a local SQLite database: move history for Undo, your saved AI notes and rules, learning examples from approved corrections and, if enabled, cached AI responses. Clear them in **My preferences**.

## What can leave your Mac

| Engine | When | What is sent | Where |
| --- | --- | --- | --- |
| Local heuristics (default) | Always available | Nothing | Nowhere |
| Ollama (optional) | Only if you enable a local model | File names, folder names, instructions, saved preferences, short excerpts and, if you opt in for the session, small image previews | The Ollama service on `127.0.0.1`. Turn off Ollama cloud features. |

FolderPilot has no analytics, telemetry or account of its own.

## Your controls

- Turn AI off at any time in **Settings & advanced tools**.
- Clear AI notes, cached responses and learning examples in **My preferences**.
