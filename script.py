# cron_delete - Deletes files after a certain period of time
# V0.1 - 28.12.2026 - https://hemmouda.com/cron_delete

import logging
import os
import re
import shutil
import sqlite3
import tkinter as tk
from dataclasses import dataclass
from functools import cached_property
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOG_PATH = ROOT / "app.log"
DB_PATH = ROOT / "record.sqlite3"

# OS metadata files, never tracked.
IGNORED = {".DS_Store", "Thumbs.db", "desktop.ini"}

# Validates a whole folder name: optional "a" (ask), then number-unit pairs.
NAME_RE = re.compile(r"\s*(a)?\s*((?:\d+\s*[dwmy]\s*)+)", re.IGNORECASE)
# Extracts each (number, unit) pair from a validated name.
PART_RE = re.compile(r"(\d+)\s*([dwmy])", re.IGNORECASE)


@dataclass(frozen=True)
class Period:
    """A length of time."""

    days: int = 0
    weeks: int = 0
    months: int = 0 # 1 month = 30.5 days
    years: int = 0 # 1 year = 365.25 days

    @classmethod
    def parse(cls, text: str) -> "Period":
        """Build a Period from validated number-unit pairs, e.g. "2m 1w"."""

        units: dict[str, str] = {"d": "days", "w": "weeks", "m": "months", "y": "years"}

        values: dict[str, int] = {} # Period fields found in the text, e.g. {"months": 2, "weeks": 1}.
        for number, unit in PART_RE.findall(text):
            unit = units[unit.lower()]
            if unit in values:
                raise ValueError("REPEATED UNIT")
            values[unit] = int(number)

        if not any(values.values()):
            raise ValueError("PERIOD IS ZERO")

        period = cls(**values)
        # Trial run: reject periods that would go past Python's max date (year 9999).
        try:
            period.add_to(date.today())
        except OverflowError:
            raise ValueError("PERIOD TOO LARGE") from None
        return period

    def __str__(self) -> str:
        """Format from big to small, skipping zeros, e.g. "1 year 2 months"."""

        parts = [
            (self.years, "year"),
            (self.months, "month"),
            (self.weeks, "week"),
            (self.days, "day"),
        ]
        return " ".join(f"{n} {unit}{'s' if n > 1 else ''}" for n, unit in parts if n)

    def add_to(self, start: date) -> date:
        """Return start shifted forward by this period."""
        days = round(self.days + 30.5 * self.months + 365.25 * self.years)
        return start + timedelta(weeks=self.weeks, days=days)


@dataclass(frozen=True)
class Folder:
    """A period folder and its deletion settings."""

    name: str
    ask: bool
    period: Period

    @classmethod
    def parse(cls, name: str) -> "Folder":
        """Build a Folder from its name, e.g. "a2m1w"."""
        match = NAME_RE.fullmatch(name)
        if not match:
            raise ValueError("INVALID FORMAT")

        return cls(name=name, ask=bool(match[1]), period=Period.parse(match[2]))


@dataclass
class Record:
    """A tracked file or folder and its deletion date."""

    path: str  # Relative to ROOT, e.g. "1w/foo.txt"
    delete_date: date

    @property
    def full_path(self) -> Path:
        return ROOT / self.path

    @cached_property
    def folder(self) -> Folder:
        return Folder.parse(Path(self.path).parts[0])

    @property
    def exists(self) -> bool:
        return os.path.lexists(self.full_path)  # Doesn't follow links

    @property
    def is_due(self) -> bool:
        return date.today() >= self.delete_date

    def delete(self) -> bool:
        """Delete the item without following links. Return True on success."""

        path = self.full_path
        try:
            # Only real folders are recursed into. Links are just files.
            if path.is_dir() and not is_link(path):
                shutil.rmtree(path)
            elif path.is_dir() and not path.is_symlink():
                path.rmdir()  # Windows junction: removes only the link
            else:
                path.unlink()
        except OSError as error:
            logging.error("Could not delete %s: %s", self.path, error)
            return False

        logging.info("Deleted %s", self.path)
        return True


def is_link(path: Path) -> bool:
    """True for symlinks and Windows junctions."""
    return path.is_symlink() or path.resolve() != path.parent.resolve() / path.name


def load(db: sqlite3.Connection) -> list[Record]:
    """Create the table if needed and return its records."""

    db.execute(
        """
        CREATE TABLE IF NOT EXISTS record (
            path TEXT PRIMARY KEY,     -- File or folder, relative to the root
            delete_date TEXT NOT NULL  -- Deletion date (YYYY-MM-DD)
        )
        """
    )

    return [
        Record(path, date.fromisoformat(when))
        for path, when in db.execute("SELECT path, delete_date FROM record")
    ]


def sync(db: sqlite3.Connection, records: list[Record]) -> None:
    """Replace the table's contents with the in-memory records."""

    db.execute("DELETE FROM record")
    db.executemany(
        "INSERT INTO record (path, delete_date) VALUES (?, ?)",
        [(r.path, r.delete_date.isoformat()) for r in records],
    )


def remove_missing(records: list[Record]) -> None:
    """Drop and log records whose item is no longer on disk."""

    for record in [r for r in records if not r.exists]:
        logging.warning("Not found, removing record: %s", record.path)
        records.remove(record)


def reject_folder(folder: Path, reason: str) -> None:
    """Prefix an unparsable folder with '.' and append the reason."""

    target = ROOT / f".{folder.name} - {reason}"
    count = 2
    while os.path.lexists(target):
        target = ROOT / f".{folder.name} - {reason} ({count})"
        count += 1

    try:
        folder.rename(target)
        logging.warning("Renamed '%s' to '%s'", folder.name, target.name)
    except OSError as error:
        logging.error("Could not rename '%s': %s", folder.name, error)


def scan_for_new(records: list[Record]) -> None:
    """Record new items in the period folders, renaming unparsable ones."""

    known: set[str] = {r.path for r in records}

    for path in list(ROOT.iterdir()):
        if path.name.startswith(".") or is_link(path) or not path.is_dir():
            continue

        try:
            folder = Folder.parse(path.name)
        except ValueError as error:
            reject_folder(path, str(error))
            continue

        try:
            items: list[Path] = list(path.iterdir())
        except OSError as error:
            logging.error("Could not read '%s': %s", folder.name, error)
            continue

        for item in items:
            relative_path = item.relative_to(ROOT).as_posix()
            if item.name in IGNORED or relative_path in known:
                continue
            record = Record(relative_path, folder.period.add_to(date.today()))
            records.append(record)
            logging.info("Added %s, due %s", record.path, record.delete_date)

def ask_user(due: list[Record], records: list[Record]) -> None:
    try:
        window = tk.Tk()
    except tk.TclError as error:
        logging.error("Cannot open window, will ask next run: %s", error)
        return

    window.title("cron_delete - hemmouda.com/cron_delete")
    window.minsize(480, 160)
    label = tk.Label(window, wraplength=440, padx=20, pady=20)
    label.pack()
    buttons = tk.Frame(window, pady=10)
    buttons.pack()
    queue = iter(due)
    current: Record = None

    def show_next() -> None:
        nonlocal current
        current = next(queue, None)
        if current is None:
            window.destroy()
            return

        period = current.folder.period
        later = period.add_to(date.today())
        label.config(text=f"This item is due for deletion:\n\n{current.path}\n\nDelete it?")
        no_button.config(text=f"No, ask me again in {period} ({later:%d_%m_%Y})")

    def on_yes() -> None:
        if current.delete():
            records.remove(current)
        show_next()

    def on_no() -> None:
        current.delete_date = current.folder.period.add_to(date.today())
        logging.info("Postponed %s to %s", current.path, current.delete_date)
        show_next()

    tk.Button(buttons, text="Yes, delete", command=on_yes).pack(side=tk.LEFT, padx=10)
    no_button = tk.Button(buttons, command=on_no)
    no_button.pack(side=tk.LEFT, padx=10)

    show_next()
    window.mainloop()


def process(records: list[Record]) -> None:
    """Delete or ask about due items."""

    due: list[Record] = [r for r in records if r.is_due]
    if not due:
        logging.info("Nothing to delete")
        return

    to_ask: list[Record] = []
    for record in due:
        if record.folder.ask:
            to_ask.append(record)
        elif record.delete():
            records.remove(record)

    if to_ask:
        ask_user(to_ask, records)


def main() -> None:
    logging.basicConfig(
        filename=LOG_PATH,  # Created if missing, always appended to
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",  # Includes milliseconds
        encoding="utf-8",
    )
    with LOG_PATH.open("a", encoding="utf-8") as log:
        log.write("\n")
    logging.info("========== NEW RUN ==========")

    db = sqlite3.connect(DB_PATH, timeout=0, isolation_level=None)
    try:
        try:
            # Held for the whole run, so two instances can't overlap.
            db.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as error:
            logging.warning("Database unavailable, exiting: %s", error)
            return

        # We work on Record instances, then sync them to the DB once done.
        records = load(db)

        try:
            remove_missing(records)
            scan_for_new(records)
            process(records)
        finally:
            sync(db, records)
            db.execute("COMMIT")

    except Exception:
        logging.exception("Run failed")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()