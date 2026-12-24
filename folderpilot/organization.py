"""Conservative, local-only folder recognition based on names and extensions."""
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
import re
import os
import stat
import unicodedata

CATEGORIES = {
    'Documents': 'pdf doc docx txt rtf odt md pages epub',
    'Spreadsheets': 'xls xlsx csv tsv numbers ods',
    'Presentations': 'ppt pptx key odp',
    'Images': 'jpg jpeg png gif heic webp tif tiff bmp raw dng',
    'Videos': 'mp4 mov avi mkv webm m4v',
    'Audio': 'mp3 wav aac flac m4a aiff',
    'Archives': 'zip rar 7z tar gz bz2',
    'Creative': 'psd ai aep prproj blend fig sketch xd indd afphoto afdesign afpub drp fcpbundle svg',
    'Code': 'py js ts html css json xml swift cpp c h java sql ipynb',
}
EXTENSIONS = {ext: cat for cat, exts in CATEGORIES.items() for ext in exts.split()}
ALIASES = {
    'Documents': ('documentos', 'docs', 'document'),
    'Spreadsheets': ('hojas de cálculo', 'excel', 'sheets'),
    'Presentations': ('presentaciones', 'slides', 'diapositivas'),
    'Images': ('imágenes', 'fotos', 'photos', 'fotografía', 'pictures'),
    'Videos': ('vídeos', 'video', 'películas', 'movies'),
    'Audio': ('música', 'music', 'sonido', 'sounds'),
    'Archives': ('comprimidos', 'archivos comprimidos', 'compressed'),
    'Creative': ('diseño', 'design', 'creative files', 'archivos creativos'),
    'Code': ('código', 'source code', 'programación'),
    'Other': ('otros', 'misc', 'miscellaneous'),
}
MIN_SAMPLES = 3
MIN_PERCENT = 80


def key(name):
    return unicodedata.normalize('NFC', name).casefold()


def label_key(name):
    plain = ''.join(c for c in unicodedata.normalize('NFKD', name.casefold()) if not unicodedata.combining(c))
    return re.sub(r'[\W_]+', ' ', plain).strip()


NAMED = {label_key(name): cat for cat, aliases in ALIASES.items() for name in (cat, *aliases)}


def classify(path):
    return EXTENSIONS.get(Path(path).suffix.lower().lstrip('.'), 'Other')


def allowed_folder_name(name):
    # Avoid hidden paths and dotted directory names (including macOS packages).
    return bool(name and name == name.strip() and not name.startswith('.') and
                '.' not in name and '/' not in name and '\\' not in name and
                ':' not in name and len(os.fsencode(name)) <= 240 and
                not any(ord(c) < 32 or ord(c) == 127 for c in name))


@dataclass(frozen=True)
class FolderProfile:
    name: str
    named_category: str | None
    counts: dict
    total: int

    def supports(self, category):
        count = self.counts.get(category, 0)
        return (category != 'Other' and self.named_category is None and
                count >= MIN_SAMPLES and count * 100 >= self.total * MIN_PERCENT)


@dataclass(frozen=True)
class Route:
    folder: str
    explanation: str


def profile_folders(entries, index):
    profiles = []
    for path in entries:
        if not allowed_folder_name(path.name) or len(index[key(path.name)]) != 1:
            continue
        try:
            if not stat.S_ISDIR(path.lstat().st_mode):
                continue
            named = NAMED.get(label_key(path.name))
            counts = Counter()
            if named is None:
                for child in path.iterdir():
                    if not child.name.startswith('.') and stat.S_ISREG(child.lstat().st_mode):
                        counts[classify(child)] += 1
            profiles.append(FolderProfile(path.name, named, dict(counts), sum(counts.values())))
        except OSError:
            # An unreadable or changing folder supplies no reliable evidence.
            continue
    return profiles


def choose_route(category, index, profiles, mode='hybrid'):
    if key(category) in index:
        return Route(category, f'Standard category: {category} (existing name takes priority).')
    if mode == 'standard':
        return Route(category, f'Standard category: {category}.')
    named = [p for p in profiles if p.named_category == category]
    if len(named) == 1:
        return Route(named[0].name, f'Recognized folder name: {category}.')
    if len(named) > 1:
        return Route(category, 'Multiple matching folder names; standard category proposed. Review destination.')
    inferred = [p for p in profiles if p.supports(category)]
    if len(inferred) == 1:
        p = inferred[0]
        return Route(p.name, f'Existing folder pattern: {p.counts[category]}/{p.total} visible files classified as {category}. Review destination.')
    if len(inferred) > 1:
        return Route(category, 'Multiple matching folder patterns; standard category proposed. Review destination.')
    return Route(category, f'No reliable existing match; standard category: {category}.')
