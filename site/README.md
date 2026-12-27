# FolderPilot beta landing page

Two static pages for the beta: `index.html` (landing) and `download.html` (install steps), sharing `style.css`, plus `assets/`. No build step and no dependencies besides the Inter font from Google Fonts.

## Preview locally

```sh
python3 -m http.server --directory site 8000
```

Then open http://localhost:8000.

## Publishing

The `Website` workflow publishes this folder to https://derekalxn.github.io/FolderPilot/ when it changes on `main`. It needs a public repository with Settings → Pages → Source set to GitHub Actions.

- The download link needs a published `0.1.0b2` release.
- `assets/preview.png` is a resized copy of `docs/organization-preview.png`. Update both together if the main window changes.

## Logo files

- `assets/logo.svg`: favicon and source of the icon.
- `assets/favicon-32.png`: PNG favicon for browsers without SVG icons.
- `assets/apple-touch-icon.png`: 180 × 180, full square (iOS rounds the corners).
- `assets/social-card.png`: 1200 × 630 image for link previews. The `og:image` tags use the full address; change them if the site moves.
