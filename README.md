# cron_delete &nbsp; ![DEVELOPMENT STATUS: version 0.1](https://badgen.net/badge/DEVELOPMENT%20STATUS/version%200.1/green)

Drop files in a folder, and they get deleted after a specific period.

I don't like cluttering my PC, so I wanted something that would automatically delete files (or entire folders) that I know I won't need after a certain period of time, or that I want gone if I end up not needing them after a while.

## Usage:

Create a root folder (for example `cron_delete`), and put the [script](script.py) in it. Then create your period folders next to the script, and name them after how long their content should live:

```
cron_delete/
├── script.py
├── 1w/         deleted after 1 week
├── 2m 3d/      deleted after 2 months and 3 days
└── a1y/        asks you first, after 1 year
```

- Supported periods are `d` days, `w` weeks, `m` months (30.5 days) and `y` years (365.25 days).
- Order, spaces and case don't matter.
- Start the period folder's name with `a` if you want to be asked before anything gets deleted.

The countdown for each individual file or folder inside the period folders starts when the script first notices them, not when the period folder is created.

> **Note:** files in the root folder are ignored. If a period folder's name can't be parsed, it gets renamed to start with a `.`, followed by the reason, and is ignored from then on.

## How-to:

1. Download [script.py](script.py) and, preferably, place it in its own folder.

2. Run `crontab -e` and add this to run the script, for example, every day at 10 AM:
```
0 10 * * * /usr/bin/python3 /path/to/cron_delete/script.py
```
Pick a time when you're usually logged in and your PC is awake, otherwise cron skips that run. Alternatively, use `launchd` with `StartCalendarInterval` on macOS, which runs a job missed during sleep once the PC wakes, or `anacron` on Linux, which catches up on missed daily jobs.

3. Create your period folders and drop stuff in them.

Everything that happens is logged in `app.log`.

> **Note:** it should run cross-platform, Windows included <!-- ew -->, but it has only been tested on macOS. On Windows, crontab obviously won't work, so use whatever is available to you.

## Requirements:
- `python 3.10` or newer, with `tkinter`
