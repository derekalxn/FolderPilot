# FolderPilot brand guide

Follow this guide for any design work on FolderPilot: the app, the website, release notes, social posts and documents. If something isn't covered here, use the simplest existing version instead of changing the logo. The visual version of this guide is `brand/manual-de-identidad.html`.

## Name and tagline

- Write **FolderPilot**: one word, capital F and P. Never "Folder Pilot" or "Folderpilot". Lowercase is fine only in URLs and repository names.
- Tagline: **Your files. Understood.** Always in English, with both periods.

## Logo concept

An open folder with a check mark. The folder stands for the files FolderPilot understands and organizes. The check stands for the core step of the app: you review and approve the plan before anything moves. The back flap is the folder colour at 55% opacity, which gives depth without adding a third colour.

Geometry (64 × 64 viewBox):

```svg
<rect width="64" height="64" rx="14" fill="#4F46E5"/>
<path d="M12 20a4 4 0 0 1 4-4h9l4 4h19a4 4 0 0 1 4 4v3H12z" fill="#FFFFFF" fill-opacity="0.55"/>
<path d="M9 29h46l-4 18a4 4 0 0 1-4 3H16a4 4 0 0 1-4-3z" fill="#FFFFFF"/>
<path d="M23 38l6 6 11-11" stroke="#4F46E5" stroke-width="4" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
```

The mark alone (no square) uses viewBox `6 8 52 48`.

## Versions

Each comes as SVG and PNG in the `brand/` folder of the `claude/beta-landing-page` branch.

| File | Looks like | Use it for |
| --- | --- | --- |
| `folderpilot-logo` | Indigo square, white folder, indigo check | Main icon: app icon, favicon, social profiles, light backgrounds |
| `folderpilot-logo-light` | White square, indigo folder, white check | Indigo, dark or photo backgrounds. Used in the website nav |
| `folderpilot-logo-dark` | Deep indigo `#26254A` square, lavender `#A5A1FF` folder | Dark-mode interfaces |
| `folderpilot-mark` | Indigo folder, white check, transparent | Light backgrounds where no square is wanted |
| `folderpilot-mark-white` | White folder, translucent flap, black `#1D1D1F` check, transparent | Dark or indigo backgrounds |
| `folderpilot-lockup-light` | Indigo mark + "FolderPilot" in `#1D1D1F` | Headers, documents, slides on light backgrounds |
| `folderpilot-lockup-dark` | White mark with black check + "FolderPilot" in white | The same on dark or indigo backgrounds |

## Clear space and size

- Clear space: keep a margin equal to one quarter of the logo's width on every side. No text, image or edge inside it.
- Minimum size: 16 px for the icon. From 16 to 32 px use the full icon, not the mark alone.
- Lockup minimum: 120 px wide. Below that, use the icon.
- Icon corners: radius 14 on a 64 grid (about 22% of the side). For iOS touch icons, deliver a full square and let the system round it.

## Colour

These match the app's theme tokens in `folderpilot/theme.py`.

| Name | Hex | Role |
| --- | --- | --- |
| Indigo | `#4F46E5` | Logo, primary buttons, colour bands |
| Indigo hover | `#4338CA` | Primary button hover |
| Indigo night | `#7C78F0` | Accent in dark mode |
| Lavender | `#A5A1FF` | Folder in the dark logo |
| Deep indigo | `#26254A` | Background of the dark logo |
| Ink | `#1D1D1F` | Main text, black check in the white mark |
| Grey | `#6E6E73` | Secondary text |
| Mist | `#F5F5F7` | Light backgrounds |
| Night | `#161618` | Dark backgrounds |

Use indigo for the logo and the main action, and let white and greys do the rest.

## Typography

- **Inter** only, from Google Fonts.
- Inter ExtraBold (800) for the name and large titles. In the lockup files the name is already converted to outlines.
- Inter Regular (400) for body text. Medium (500) and SemiBold (600) for buttons and labels.

## Don't

- Stretch or squash the logo. Always scale it proportionally.
- Rotate it.
- Change its colours or invent new colour versions.
- Place it on low-contrast backgrounds. On indigo, use `logo-light` or `mark-white`.
- Add effects: shadows, glows, outlines or gradients.
- Change the typeface of the name or split it into two words.

## Website usage

Files live in `site/assets` on the `claude/beta-landing-page` branch.

| Place | Version | File |
| --- | --- | --- |
| Top nav | `logo-light` at 28 px on the indigo bar, next to the name in Inter ExtraBold white | Inline SVG in the HTML |
| Browser tab | Main logo | `logo.svg`, `favicon-32.png` |
| iPhone home screen | Main logo, full square, 180 × 180 | `apple-touch-icon.png` |
| Link previews | Lockup and tagline on indigo, 1200 × 630 | `social-card.png` |

```html
<link rel="icon" href="assets/logo.svg" type="image/svg+xml">
<link rel="icon" href="assets/favicon-32.png" sizes="32x32" type="image/png">
<link rel="apple-touch-icon" href="assets/apple-touch-icon.png">
<meta property="og:image" content="https://YOUR-DOMAIN/assets/social-card.png">
```

The `og:image` tag needs the site's full address, so add it once the site has a domain.

## App icon

The macOS icon is `packaging/macos/FolderPilot.icns`, made from `folderpilot/assets/logo.svg` with `packaging/macos/make_icon.py`.
