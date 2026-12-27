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
