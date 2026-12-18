# Terminal UI

Heybe includes a full-screen terminal UI built from the same Typer command tree
as the CLI. It is intended for browsing commands, reading their parameters,
and preparing arguments interactively.

## Launch

```bash
heybe                       # opens the TUI in an interactive terminal
heybe tui                   # opens the TUI explicitly
```

Running `heybe` without a command opens the TUI only when stdin/stdout are an
interactive terminal. Without a TTY it prints help, and with `--json` it prints
the command catalog as JSON instead.

`heybe tui` exits with status `2` when it cannot open an interactive session,
including non-TTY environments, `--no-input`, and `--json`. Global flags passed
to the launch command are preserved when the selected command runs.

## Interface

The screen starts with a **main menu of command groups** such as `dev`, `media`,
`music`, `files`, `system`, `notify`, `scripts`, `jobs`, `tools`, and `config`.
Selecting a group opens its command list. Selecting a command shows its
summary, synopsis, parameters, and an arguments input with a live command
preview.

Parameter details show whether each parameter is required or optional and the
default value for optional parameters, matching the CLI help. The Kilim logo is
rendered behind the command detail as dim colored ASCII art. Detail text wraps
to the available pane width and scrolls when longer than the pane.

[![Command groups main menu](assets/tui/command-groups.png)](assets/tui/command-groups.png){ .tui-shot }

*Main menu with command groups and the Kilim logo behind the command detail
pane.*

## Keys

| Key | Action |
| --- | --- |
| `Up` / `Down` | Move through groups or commands |
| `Enter` on a group | Open the group's command list |
| `Enter` on a command | Focus the arguments input |
| `Esc` | Clear search, return focus to the list, or go back to the group menu |
| `Enter` in search | Return focus to the list |
| `Enter` in arguments | Run the selected command |
| `Ctrl+R` | Run the selected command from anywhere |
| `/` or `Ctrl+F` | Focus the search box |
| `Tab` | Move focus between the list, detail pane, arguments, and search |
| `PageUp` / `PageDown` | Scroll the focused command detail pane |
| `Ctrl+C` | Copy selected text, or cancel and exit with status `130` when nothing is selected |
| `Ctrl+Y` / `Cmd+C` | Copy selected text, or copy the current command line when nothing is selected |

Drag with the mouse to select text, then press `Ctrl+C` or `Ctrl+Y`. Detail
pane selections exclude the ASCII-art logo. Long command details also respond
to the mouse wheel.

## Search

Search filters the current level: groups on the main menu, or commands inside
an opened group. Type in the search box to filter by group or command path,
summaries, parameter names, parameter help, or option flags. Multiple
space-separated terms must all match. Matches in group or command paths are
ranked first; otherwise results keep their registered module order.

When nothing matches, the detail pane reports that no entries were found and
disables the arguments input. Clear the search or press `Esc` from the list to
restore the current level.

## Arguments and execution

Selecting a command fills the arguments placeholder with any required
positionals and options. Type the remaining arguments using shell-style
quoting, for example:

```text
video.mov --stream 2
"my video.mov" --stream 2
```

The preview updates as you type. Arguments are parsed with `shlex.split`; an
unbalanced quote shows an error in the preview instead of running the command.

Running a command closes the TUI and dispatches the selected command and
arguments through the normal CLI, so output modes, error handling, exit codes,
and terminal-restoring commands such as `heybe config edit` behave the same as
when invoked directly. Cancelling with `Ctrl+C` exits with status `130`.

## Configuration

The `config set` and `config unset` commands are available from the command
browser. Search for `config` at the main menu, open the Config group, then
search for `set`. Focus the arguments input and enter a dotted key and value:

```text
music.library ~/Music
music.cookie_file ~/cookies.txt
tools.ffmpeg /usr/local/bin/ffmpeg
```

Use `config unset KEY` to reset a setting to its default or PATH lookup. See
[Configuration](configuration.md) for all keys.

Textual is imported only when the TUI launches, so normal CLI commands do not
pay its startup cost.
