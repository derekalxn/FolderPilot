# FolderPilot

**Your files. Understood.**

**[Download for Mac (.dmg)](https://github.com/folderpilot/FolderPilot/releases/download/v0.1.0b2/FolderPilot-0.1.0b2-macos-arm64.dmg)** · [Website](https://folderpilot.github.io/)

FolderPilot is a local-first Mac app that organizes, renames and finds duplicate files. Choose a folder, review the plan, then approve it. Nothing moves before you approve, and **History / Undo** puts moved files back with their original dates.

![FolderPilot preview with sample files, suggested destinations, and duplicate review](docs/organization-preview.png)

> **Beta `0.1.0b2`.** Start with copies or sample files, not your only copy of something important. It has been tested on two Apple Silicon Macs.

## What it does

- Suggests a destination and, when useful, a clearer name for each loose file in a folder. Files already inside subfolders stay where they are.
- Filters by file type, and can send those files to any folder or subfolder you already have.
- Marks risky moves, such as files of a software project or an unfinished download, and leaves them in place until you allow them.
- Finds exact duplicates and always keeps at least one copy of each group. You choose **Keep All**, **Review Folder** or **Trash**.
- Shows every change before it happens. It never overwrites a file or empties the Trash.
- Works without AI or an account. To follow typed instructions, it uses Google Gemini with your own key, or a local model through [Ollama](https://ollama.com).

## Install the app

You need a Mac with Apple Silicon.

1. Download the [disk image (`.dmg`)](https://github.com/folderpilot/FolderPilot/releases/download/v0.1.0b2/FolderPilot-0.1.0b2-macos-arm64.dmg) and open it.
2. Drag **FolderPilot** to **Applications**, eject the disk image and open the app. macOS blocks it the first time because this beta is not signed by Apple.
3. Go to **System Settings → Privacy & Security**, find the FolderPilot message and choose **Open Anyway**. You only do this once per version.

Only download the app from this repository.

## Try it with sample files

This runs FolderPilot from source with a new set of sample files. You need Python 3.10 or later.

1. Choose **Code → Download ZIP** on GitHub and open the ZIP in Downloads.
2. Open **Terminal**, paste this line and press Return:

   ```sh
   sh "$HOME/Downloads/FolderPilot-main/tools/run_macos_demo.sh"
   ```

The first run installs the Python dependencies inside the extracted folder. In the app, choose what to do under **Review duplicates…**, select **Apply changes…**, then try **History / Undo…**.

## Good to know

- Files sent to the Trash are recovered from the macOS Trash, not with Undo.
- Suggestions can be wrong, with or without AI. Read the plan before you approve it.
- Don't change the folder from another app while FolderPilot is applying a plan.
- Gemini is optional, runs on Google's servers and requires you to be 18 or older. You use your key at your own risk. See [Privacy](PRIVACY.md).
- VoiceOver has not been fully tested yet.

## Learn more

- [Guide](docs/GUIDE.md): Gemini, local AI, personal rules, duplicates, command line and limits
- [Privacy](PRIVACY.md): what stays on your Mac
- [Security](SECURITY.md): report a problem privately
- [Contributing](CONTRIBUTING.md) and [changelog](CHANGELOG.md)

## License

FolderPilot is released under the [MIT License](LICENSE). The app also includes Qt and other components under their own licenses, listed in [third-party notices](THIRD_PARTY_NOTICES.md).
