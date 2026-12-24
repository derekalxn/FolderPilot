# Contributing

Thanks for helping FolderPilot. Every change keeps the rules below.

## Setup

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
QT_QPA_PLATFORM=cocoa .venv/bin/python -B -m unittest discover -s tests -q
```

On Linux CI the GUI tests run with `QT_QPA_PLATFORM=offscreen`.

## Rules for changes

- Use only disposable, synthetic files and a separate database (`--db PATH`). Never test on real documents.
- AI proposes; the engine validates and executes after approval. Keep it that way.
- For file operations, cover interruption and Undo, and compare hashes before and after.
- For AI changes, record the model and whether results came from real inference or mocks. Never commit API keys.
- Say what you verified and its limits in the pull request.

## Pull requests

Describe the behavior before and after, list the tests you ran, and say what still needs checking on a Mac.
