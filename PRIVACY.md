# Privacy

FolderPilot is local-first. This page describes what the app reads, stores and sends in beta `0.1.0b2`.

## What stays on your Mac

- **Files.** FolderPilot reads names, sizes and hashes, and bounded text excerpts from supported formats. It never uploads files.
- **History, preferences and cache.** Stored in a local SQLite database: move history for Undo, your saved AI notes and rules, learning examples from approved corrections and, if enabled, cached AI responses. Clear them in **My preferences**.

## What can leave your Mac

| Engine | When | What is sent | Where |
| --- | --- | --- | --- |
| Local heuristics (default) | Always available | Nothing | Nowhere |
| Google Gemini (optional, your own key) | When you type instructions, or for every analysis if you choose so. Only after you add a key, confirm that you are 18 or older and accept what is sent | File names, names of folders and subfolders, instructions and saved preferences. Short text excerpts (up to 1,200 characters per file) only if you choose them. Never images or whole files | Google's Gemini API, over HTTPS |
| Ollama (optional) | Only if you enable a local model | File names, folder names, instructions, saved preferences, short excerpts and, if you opt in for the session, small image previews | The Ollama service on `127.0.0.1`. Turn off Ollama cloud features. |

With a free Gemini key, Google may use what you send to improve its products, and people may review it. Google asks you not to send personal or confidential information. With billing enabled, Google says it does not use prompts for that. In the European Economic Area, Switzerland and the United Kingdom, Google requires a key with billing. See the [Gemini API terms](https://ai.google.dev/gemini-api/terms).

Your key is stored in the macOS Keychain, never in FolderPilot's files. With a file type selected, names of other files are not sent.

FolderPilot has no analytics, telemetry or account of its own.

## Your controls

- Remove your key in **Gemini settings** to turn Gemini off.
- Turn AI off at any time in **Settings & advanced tools**.
- Clear AI notes, cached responses and learning examples in **My preferences**.
