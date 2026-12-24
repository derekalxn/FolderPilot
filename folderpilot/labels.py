"""Small text helpers shared by the desktop dialogs."""
from datetime import datetime, timezone


def count(number, singular, plural=None):
    return f'{number:,} {singular if number == 1 else plural or singular + "s"}'


def local_time(created):
    """Show SQLite's UTC CURRENT_TIMESTAMP in the user's time zone."""
    try:
        utc = datetime.strptime(created, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
        return utc.astimezone().strftime('%Y-%m-%d %H:%M:%S')
    except (ValueError, OSError, OverflowError):
        return created


def folder_summary(directories):
    """Explain what Undo did with the folders a batch had created."""
    removed = sum(row['state'] == 'removed' for row in directories)
    kept = len(directories) - removed
    notes = []
    if removed:
        notes.append(f'Removed {count(removed, "empty folder")} created by this batch.')
    if kept:
        notes.append(f'Kept {count(kept, "folder")} that {"is" if kept == 1 else "are"} not empty, changed or still needed.')
    return ' '.join(notes)
