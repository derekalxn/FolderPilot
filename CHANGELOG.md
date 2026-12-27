# Changelog

## 0.1.0b1 — First public beta (not released yet)

- Menus, shortcuts and confirmations that work from the keyboard. Command-Return analyzes; Command-Shift-Return applies after approval.
- Clearer duplicate review, with the choice for each group visible in the list.
- Undo removes the empty folders its batch created.
- Finder tags and other metadata changes no longer block applying a plan or Undo. Edited files still do.
- New folders that differ only in letter case are planned as one folder.
- History and preferences are readable only by your own account on the Mac.
- Text files with older Windows encodings, or an accent at the read limit, are analyzed.
- An interruption before a move starts no longer stays listed for inspection.
- Dark mode: readable primary buttons and visible check boxes. The organization mode selector shows its arrow again.
- The app includes its license and third-party notices, and no longer bundles unused Qt modules.
- Known limits: Apple Silicon only, not signed or notarized by Apple, and AI is optional and local through Ollama.
- Simpler main window: engine badge, one primary action, quiet tools row, empty state, contextual conflict action and narrower layout.

## 0.1.0.dev12 — Development preview

Development version, not published. On December 16, the Cocoa suite passed 227/227.

### Added

- Unified review for organization, renaming and exact duplicate decisions, with one approval and a shared history batch.
- Optional local vision for JPEG, PNG, WebP and the first page of eligible PDFs.
- Journal reconciliation after interruption, conservative handling of ambiguous state and evidence from Undo recovery tests.
- Guided local runtime detection, reconnection, model selection and authorized download/update.
- macOS local bundle, bundle smoke test and CI workflow definition.

### Improved

- Cache reuse for bounded text and image preparation in RAM, with validated response reuse and recoverable cache metadata.
- Protection of descriptive names and saved filename preferences when the current instruction only changes destinations.
- Learning filters for source identity, explicit rules, approved corrections and Undo.

### Continuous development

- Compile exact routes for literal filenames and explicit extension lists. Preserve their destinations when the model supplies a name. Pass literal semantic destinations separately for classification.
- Add an eight-profile holdout laboratory with same-fixture comparisons and 10, 50 and 100 file routing checks.
- Expose opt-in visual analysis in the desktop workflow and interrupt the client's Ollama connection when cancelling.
- Verify macOS Trash using one newly created synthetic duplicate and check the retained and trashed copies by hash.
- Recognize recurring project names across extensions from approved moves. Suggest a folder-specific editable rule only when the observed destinations agree.
- Expand a model's short destination to the complete path if it uniquely matches a destination explicitly stated by the user. Leave ambiguous folder names alone.
- Bound repeated filename context on larger collections while preserving every file in the active batch.
- Apply filename preservation before validating model-generated names. Unsafe paths and malformed decisions remain rejected.
- Verify denied permissions, ENOSPC during Undo, a real child-process exit after rename, and corrupt visual inputs.


### Final optimization pass

- Use a validated category-code vector for eligible explicit category lists that preserve filenames. Retain full proposals for open-ended, preference-driven and visual analysis.
- Resolve unambiguous project titles locally against explicitly listed project destinations.
- Record held-out text and 20-case visual evaluations and verify the local Apple Silicon ZIP.
