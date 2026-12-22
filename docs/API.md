# Disc Detective's commands, for a front end

Disc Detective's app is one front end to the program's commands. Anything it does, another
front end can do the same way. You can ask for a command in two ways, and both give the
same answer:

- **the command line**: `disc-detective COMMAND [WORDS] [OPTIONS]`, one command per run.
  Its answer is printed as JSON (`--json`; the lookups always print JSON), or its
  progress as JSON lines (`--events`).
- **`disc-detective serve`**: a long-running process that takes requests as JSON lines on
  stdin and sends events as JSON lines on stdout. This is how the app runs everything.

The program reads no settings of its own. Everything a command needs comes in its words:
where the case files are (`--db`), the API keys, the copy of VLC or FFmpeg to use. The
case files, the downloaded data and the logs are kept in `~/.disc_detective` unless you
say otherwise (`DISC_DETECTIVE_HOME`, `--db`, `--imdb-dir`, `--discdb-dir`).

Every answer and event carries `"api": 1`. That number goes up only when something changes
in a way an existing front end would notice.

## serve

```
in   {"id": 7, "cmd": ["scan", "E:\\", "--skip", "credits"], "state": {...}}
     {"cancel": 7}
     {"release": "E:\\"}
     {"bye": true}
out  {"api": 1, "event": "ready", "version": "0.5"}
     {"api": 1, "id": 7, "job": "scan", "event": "step", "step": "identify", "t": 0.4}
     ...
     {"api": 1, "id": 7, "job": "scan", "event": "done", "result": {...}, "t": 41.2}
```

- `cmd` is a command line: the same words, in the same order, as you would type after
  `disc-detective`. `id` is yours to choose, and each event for that request carries it.
- `state` is optional. It holds an earlier step's report, the same thing a `--state` file
  holds (see [Steps](#steps)).
- `{"cancel": id}` calls a request off. That request ends with an `error` event whose
  code is `cancelled`.
- `{"bye": true}`, or closing stdin, stops the process.
- `serve --notes` sends the log's lines as `note` events (`level`, `text`, and the `id`
  of the request they belong to) instead of writing them to the log files.

**Order.** One laser reads the disc, so the requests that read it run one at a time, in
the order they came. These are the steps, `makemkv` and `rip`:

- A second disc request waits for the first to finish.
- If another Disc Detective is using the drive, the request ends with `drive-busy`.

Other requests don't wait for the disc:

- The case-file requests (`case`, `answer`, `label`, `suggested`) run in order on their own
  queue. An answer saved during a rip is saved straight away.
- The other lookups each run at once, on their own thread, so a download holds up nothing.

**Kept between requests.** Only the Blu-ray unlock, which otherwise takes about 14 seconds
each time. It changes how soon an answer comes, never what the answer is. Anything else
a command needs from an earlier one, you hand to it in its request.

The unlock is let go when its disc leaves the drive:

- Before each disc request, serve checks that every disc it keeps unlocked is still in its
  drive, and lets go of any that isn't.
- `{"release": "E:\\"}` lets go of that drive's disc straight away, and `{"release": true}`
  lets go of all of them. Send it when you see a disc ejected. For an encrypted disc read
  through MakeMKV's library, that also stops the MakeMKV helper the library started.

## Events

| event | fields | meaning |
|---|---|---|
| `step` | `step` | a step began: `identify`, `program`, `menus`, `detect`, `disc-menus`, `credits`, `lab`, ... |
| `progress` | `stage`, `k`, `n` | a long stage, `k` of `n` (a menu crawl's; `download` for data downloads) |
| `status` | `text`, `tone` | a line for the user, in the language the program was started in |
| `notice` | `what` | something to tell the user, in your own words (`unsupported`, `no-vlc`, `no-makemkv`, `other-disc`, ...) |
| `found` | `what`, ... | a result as it settles (`match`: what the disc was identified as; `titles`: what Detect titles named) |
| `identified` | `report` | a scan's disc is known (your case files or TheDiscDB name it): its report so far, to show at once. The scan goes on (the cover's words, menus, credits); its titles aren't settled until `done` |
| `error` | `code`, `message` | the request ended without an answer |
| `done` | `result` | the request's answer |

Every event carries `t`, the seconds since the request began. A request ends with exactly
one `done` or one `error`.

## Exit codes and error codes

| code | exit | meaning |
|---|---|---|
| `failed`, `stopped` | 1 | it went wrong; the log has the details |
| `bad-request` | 2 | words the command doesn't take, or too few of them |
| `disc-removed` | 3 | the disc was taken out |
| `drive-busy` | 4 | another request, or another Disc Detective, is reading the drive |
| (a rip that saved only some titles) | 5 | |
| `other-disc` | 6 | the disc in the drive isn't the one the request is about |
| `unknown-disc` | 7 | the disc isn't in your case files, or the words don't name a disc |
| `no-makemkv` | 1 | MakeMKV's command-line tool wasn't found |
| `cancelled` | 130 | called off |

The message never includes a traceback. Tracebacks go to `errors.log`.

## Steps

A scan is a series of steps. Each step can be run on its own, and each gives back the
disc's report:

| command | what it does |
|---|---|
| `scan DISC` | every step the options allow (`--steps`, `--skip`, `--detect-when`, `--detect-formats`) |
| `identify DISC` | the disc read and identified, with no optional step |
| `menus DISC` | a look at the disc's menus for its name |
| `detect DISC` | Detect titles: the menus read for the disc's titles |
| `credits DISC` | the rating card and credits read for the film |
| `makemkv DISC --makemkv-log FILE` | MakeMKV's reading of every title, saved |
| `rip DISC --to DIR [--titles IDS] [--extras]` | the titles ripped and named for Plex |

`DISC` is a drive (`E:`) or a folder holding a disc's files.

To build one step on another, hand the report on:

- On the command line, write it with `--save FILE` and read it back with `--state FILE`.
- In `serve`, pass it as the request's `state`.

A step given a report for the disc in the drive doesn't run the earlier steps again. Given
another disc's report, it ignores the report, sends a `notice` saying `other-disc`, and
identifies the disc first.

Every step's report says whether the disc's menus can be read without VLC
(`menus_without_vlc`), so a front end knows whether to warn that VLC is missing.

## Your case files

`DISC` here is the disc's fingerprint, or its first few characters (`3EBA9FFF`), or its
drive or folder. None of these commands read more of the disc than its fingerprint.

| command | answer |
|---|---|
| `case DISC` | `{hash, found, disc, titles, labels, series, discdb}`: what the case files and TheDiscDB's index hold for it |
| `answer DISC "Title (Year)"` / `--forget` | `{hash, truth}`: your answer saved (or forgotten); next time the disc is known at once |
| `label DISC TITLE [--type T] [--name N] [--season S] [--episode E]` / `--clear` | `{hash, title_id, label}`: your label for one title |

On the command line these print a line for a person to read. Add `--json` to get the
answer as JSON.

## Lookups

| command | answer |
|---|---|
| `data-info` | what data is downloaded: TheDiscDB's index, IMDb's, its credits, and whether any of it is out of date |
| `data-update [--data imdb,discdb] [--force]` | downloads or refreshes it (`progress` events with stage `download`) |
| `data-refresh` | rebuilds IMDb's credits and the rating-card numbers if they're out of date |
| `film-credits IMDB_ID` | `{imdb_id, count}`: the film's people added to your case files |
| `find TEXT` | `{matches, imdb}`: IMDb's films and shows whose titles match |
| `posters IMDB_ID...` | `{posters: {imdb id: file}}`: small posters |
| `episode SERIES SEASON EPISODE` | `{name}`: the episode's name (TVmaze, else IMDb; `--episode-order`) |
| `discdb-lists` | `{submit, improve, online}`: discs TheDiscDB doesn't have, and those you could label better |
| `tmdb-id DISC` | `{hash, imdb_id, tmdb}`: the disc's TMDB id, kept |
| `packet DISC [ROOT] [--packet-dir DIR]` | a TheDiscDB packet built from MakeMKV's saved reading |
| `packet-labels DISC` | `{hash, reading, entries}`: what a packet would say of each title |
| `suggested DISC TITLE [--type ... ]` / `--clear` | `{hash, title_id, submitted}`: an edit you've sent TheDiscDB, kept until its data has it |
| `reading DISC` | `{hash, saved, whole, short, listed}`: MakeMKV's saved reading of the disc (uses the request's state for its titles) |
| `drives [DRIVE...] [--probe] [--models]` | `{drives, states, models}`: the optical drives; `--probe` adds each one's state (`ready`, `empty`, `busy`) and its disc's label |
| `disc-check PATH HASH` | `{path, same}`: whether the disc there is the one with that fingerprint |
| `version [--check]` | `{version, newer, checked, error}`: this version, and a newer one if one has been seen; `--check` asks GitHub first |
| `tools [KEY...] [--makemkvcon F] [--vlc DIR] [--ffmpeg F] [--tesseract F]` | `{tools: {key: {path, chosen, chosen_ok, broken}}}`: where MakeMKV, VLC, FFmpeg and Tesseract are |
| `key-test tmdb\|gemini\|subdl` | `{ok, model, error}`: whether the key (`--tmdb-key`, `--gemini-key`, `--subdl-key`) works |
| `ask-ai IMAGE` | `{text, model, answer, error}`: Gemini asked which film the picture is from, using the clues in the disc's report (the request's state) |

A key that doesn't work, or a website that can't be reached, is an answer (`ok: false`,
`error`), not a failed request.

Every request may carry `--ffmpeg` and `--tesseract`. They set the copy used from then on
in that process, and an empty value goes back to the one found.

## What stays in a front end

The program doesn't do these, so a front end does them itself:

- its windows;
- its settings, turned into the commands' words;
- previews, played in VLC or ffplay;
- installing VLC, FFmpeg or Tesseract, by launching their publishers' installers with
  the user's consent;
- showing what it's been told.

`tests/test_separation.py` holds the app to this, and `tests/test_parity.py` checks that
`serve` and the command line answer alike.
