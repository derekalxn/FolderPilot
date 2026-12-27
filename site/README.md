# FolderPilot beta landing page

Two static pages for the beta: `index.html` (landing) and `download.html` (install steps), sharing `style.css`, plus `assets/`. No build step and no dependencies besides the Inter font from Google Fonts.

## Preview locally

```sh
python3 -m http.server --directory site 8000
```

Then open http://localhost:8000.

## Before publishing

- The download and GitHub links point to `github.com/derekalxn/FolderPilot`. They only work for visitors once this repository is public and the `0.1.0b1` release is published.
- `assets/preview.png` is a resized copy of `docs/organization-preview.png`. Update both together if the main window changes.
- To host on Netlify, use `site` as the publish directory with no build command. Nothing is deployed automatically from this branch.

## Logo files

- `assets/logo.svg`: favicon and source of the icon.
- `assets/favicon-32.png`: PNG favicon for browsers without SVG icons.
- `assets/apple-touch-icon.png`: 180 × 180, full square (iOS rounds the corners).
- `assets/social-card.png`: 1200 × 630 image for link previews. Add the `og:image` tag with the full address once the site has a domain; link previews need an absolute URL.
