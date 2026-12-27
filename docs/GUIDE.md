# FolderPilot guide

Details for beta `0.1.0b2`. Start with the [README](../README.md) if you have not used the app yet.

## How a plan is made

**Organize my files** looks at the regular, visible files directly inside the folder you choose. It ignores subfolder contents, app bundles, hidden files and symbolic links. Unknown file types go to `Other`.

FolderPilot picks a destination in this order:

1. Your personal rules: rules for this folder first, then global rules.
2. An existing folder with a standard category name, or a recognized English or Spanish equivalent.
3. An existing folder that already holds mostly that kind of file: at least three files of that category, and at least 80% of its visible files.
4. The standard category folder.

Smart analysis also reads short excerpts from TXT, Markdown, CSV, TSV, DOCX and PDFs that contain text. PDF and DOCX files over 4 MiB are not read. There is no OCR.

## File types and existing folders

- **File type** limits the plan to one category, such as Images, or one extension, such as `.pdf`. Other files stay where they are and are not sent to AI.
- With a file type chosen, FolderPilot also looks for one matching subfolder at any depth, for example `Personal/Photos` for images. If several match, it does not guess.
- **Send to** puts all the listed files in one folder or subfolder that already exists.
- **Change destination…** lists the existing folders and subfolders too, or you can type a new one.

Only loose files in the chosen folder are moved. Files already inside subfolders stay there.

## Risky moves

Some files can stop working, or break something else, when they move. FolderPilot marks them **Needs your OK** and leaves them in place. Choose **Review risky moves…** to see the reason and check the ones you still want to move.

It recognizes unfinished downloads, documents that look open, app databases and virtual disks, files of a software project, video or design projects and the media next to them, saved web pages with their folder, files that a link points to, and folders used by macOS or apps. It cannot recognize every case.

## Reviewing the plan

You can change a destination, edit a name or skip a file. Analyzing again creates a new plan and discards those edits.

## Applying and undoing

- If a name is already taken, you decide whether to skip the file or keep both. FolderPilot never replaces the existing file.
- Before each move, FolderPilot checks that the file and folder are still the ones you reviewed. If something changed, it stops that move, so a plan can finish partially.
- Every move is recorded before it happens. After an interruption, FolderPilot compares its history with the disk and leaves unclear cases for you to inspect.
- Applying and undoing keep the creation, modification and Date Added dates of each file.
- If you organized the same files more than once, undo the newest batch first.
- Undo works on a whole batch. It does not overwrite files or move files you edited afterwards. It removes the empty folders that the batch created.
- Moves between different disks are not supported.

## Duplicates

FolderPilot compares files by size and then by SHA-256, so it only finds exact copies. It does not compare Finder tags, permissions or similar-looking images.

| Choice | What happens |
| --- | --- |
| **Keep All** | Nothing changes. This is the default. |
| **Review Folder** | All copies but one move to a hidden folder inside the folder you scanned. Undo restores them. This does not free disk space. |
| **Trash** | All copies but one go to the macOS Trash. Recover them there; Undo does not restore them. |

You choose which copy to keep. The recommended one is only a guess, not proof of which is the original. Press Command-Shift-Period in Finder to see the hidden review folder. If you use **Put Back** in the Trash, macOS may return a file to the review folder. **History** shows its original path.

## Personal rules

Open **Settings & advanced tools… → Personal rules…**. A rule matches an extension, some text in the file name, or a category. It then sends the file to a folder or skips it. Lower priority numbers run first, and the first match wins. Rules apply to organization, not to the duplicate finder.

## Optional AI

Without instructions, FolderPilot uses local heuristics and sends nothing. When you type instructions, it uses Gemini unless you saved a local model.

### Google Gemini with your own key

You must be 18 or older. The key is yours and you use it at your own risk.

1. Choose **Set up Gemini… → Open Google AI Studio…** and sign in with your Google account.
2. Accept Google's terms if it asks. For a new account, Google creates a project and a key.
3. On the API Keys page, copy your key. If there is none, choose **Create API key** first.
4. Paste it in FolderPilot and choose **Test connection**. A new key can take a minute to work.
5. Choose what to send, check both boxes and choose **Save and use Gemini**.

The key is stored in your Mac Keychain. **Remove saved key** deletes it and turns Gemini off. To use Gemini for every analysis, open Settings, turn on **Use AI for every analysis** and save the choice. [PRIVACY.md](../PRIVACY.md) lists what is sent.

### Local model

To keep everything on your Mac:

1. Install [Ollama](https://ollama.com/download) and [turn off its cloud features](https://docs.ollama.com/faq). FolderPilot cannot check that setting for you.
2. Choose **Set up local AI…** and pick a model. Balanced is `qwen3.5:4b`; Lightweight is `qwen3.5:0.8b`; Advanced is `qwen3.5:9b`. Downloads are up to 4.0, 1.3 and 7.6 GB.
3. Approve the download, then choose **Test and enable AI**. The test uses made-up text, not your files.

Examples of instructions, for either engine:

- `Move "budget.pdf" to "Office/2026 Bills".`
- `Sort by extension: pdf to Office/PDF, md to Notes. Preserve filenames.`

**My preferences** saves notes for every folder or just one. It can also reuse earlier analyses and learn from your corrections. Both of these are off by default, and a learned suggestion becomes a rule only if you approve it. Personal rules take precedence over the model.

To include images and scanned PDFs, turn on **Analyze images and eligible PDFs for this session** in Settings. It turns off again when you close the app, and it needs a model that supports images.

The model only proposes. FolderPilot validates each answer, and you approve the plan. See [PRIVACY.md](../PRIVACY.md) for what the model receives.

### Measured quality

These results come from small sets of made-up files with Qwen3.5 4B, so they do not predict how it will do on yours. Raw results are in [reports](../reports).

| Test | Correct |
| --- | --- |
| Text files, known set | 50 of 50 |
| Text files, held-out set | 9 of 10 |
| Images, destination | 16 of 20 |
| Images, name (exact match) | 9 of 20 |

## Command line

Run these from the source folder after installing `requirements.txt`. Commands that change files ask for confirmation.

```sh
python main.py demo _demo --smart --duplicates
python main.py --db ./test.sqlite3 smart _demo
python main.py --db ./test.sqlite3 apply _demo
python main.py --db ./test.sqlite3 apply _demo --type .pdf --to School/Notes
python main.py --db ./test.sqlite3 history
python main.py --db ./test.sqlite3 undo BATCH_ID
python main.py --db ./test.sqlite3 resolve-duplicates _demo
python main.py --db ./test.sqlite3 rules list
```

`smart` only shows a plan. `apply` leaves risky files in place unless you add `--allow-risky`. It uses the basic plan, by file type and rules, not the `smart` one. `--db` goes before the command and keeps test history separate. The normal history is in `~/.folderpilot/history.sqlite3`; keep it outside any folder you organize. Add `--help` to any command for its options.

## Build and test

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r packaging/macos/requirements-build.txt
QT_QPA_PLATFORM=cocoa .venv/bin/python -m unittest discover -s tests -q
sh packaging/macos/build.sh
.venv/bin/python packaging/macos/smoke.py PATH_TO_ZIP
```

The build creates a ZIP and a disk image; `smoke.py` accepts either. If the logo changes, run `packaging/macos/make_icon.py` first.

Builds use an ad hoc signature and are not notarized by Apple. The command line also runs on Linux. Windows is not supported.
