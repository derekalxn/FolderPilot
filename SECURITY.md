# Security

## Reporting a problem

Please do not open a public issue for a security or data-safety problem. Use GitHub's private vulnerability reporting on this repository (Security tab → Report a vulnerability). Include the FolderPilot version, macOS version and a reproduction that uses only synthetic files.

Data-safety problems include anything that could move, rename, overwrite or delete a file without approval, lose Undo history, or send data somewhere the [privacy notes](PRIVACY.md) do not describe.

## Design guarantees

- AI output is untrusted. Models only propose; FolderPilot validates every path and name and executes only after you approve.
- FolderPilot never overwrites files and never deletes permanently. Duplicates go to a review folder or the macOS Trash.
- Every move is journaled before it runs, and interrupted operations are reconciled on the next launch.
- API keys live in the macOS Keychain only.

## Supported versions

Only the latest preview receives fixes.
