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
summary, synopsis, parameters, and a separate input field for each parameter
with checkboxes for boolean flags and a live command preview.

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
| `Enter` on a command | Focus its first input field, or run immediately when it has no parameters |
| `Space` on a flag checkbox | Toggle the flag |
| `Enter` in a value field | Run the selected command |
| `Esc` | Clear search, return focus to the list, or go back to the group menu |
| `Enter` in search | Return focus to the list |
| `Ctrl+R` | Run the selected command from anywhere |
| `/` or `Ctrl+F` | Focus the search box |
| `Tab` / `Shift+Tab` | Move focus between the list, detail pane, form fields, and search |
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
disables the arguments form. Clear the search or press `Esc` from the list to
restore the current level.

## Arguments and execution

Selecting a command builds a form with one labeled input for every positional
argument and value option, and one checkbox for every boolean flag. Labels show
required or optional status, metavar, default values, and when an input accepts
multiple values. Optional fields left blank are omitted so CLI defaults apply.

[![Per-parameter argument fields](assets/tui/parameter-fields.png)](assets/tui/parameter-fields.png){ .tui-shot }

*Per-parameter fields for `dev json format`, with a checked `--sort-keys` flag
and live command preview.*

Use `Tab` and `Shift+Tab` to move between fields, type values, and press `Space`
on a focused flag checkbox to include or remove that flag. Press `Enter` in a
value field or `Ctrl+R` from anywhere to run the command. Commands without
parameters run as soon as you press `Enter` in the command list.

Each field is parsed with shell-style quoting (`shlex.split`). Enter values
without the option flag: put `video.mov` in the `INPUTS` field and `2` in the
`STREAM` field. Quote values containing spaces, such as `"my video.mov"`.

For repeatable options such as `--env`, enter each value separated by spaces in
its field; the preview repeats the option flag for each value
(`--env A=1 --env B=2`). Multi-value positional inputs accept the same
space-separated tokens. The preview updates as you type and uses `shlex.join`,
showing the exact command line that will run. Unbalanced quotes or extra values
show an error in the preview instead of running the command.

Long-running commands such as `scripts run`, `music sync-all`,
`music sync-device`, and `files checksum` show `--notify` as a checkbox for
sending an ntfy completion alert; see [Notifications](notify.md).

[![Repeatable option values and flag checkboxes](assets/tui/flag-checkboxes.png)](assets/tui/flag-checkboxes.png){ .tui-shot }

*`scripts add` with repeatable `--env` values and a checked `--force` flag.*

[![Narrow terminal form layout](assets/tui/narrow-config-set.png)](assets/tui/narrow-config-set.png){ .tui-shot }

*`config set` in a narrow terminal; focusing fields scrolls the form and
preview into view.*

Running a command closes the TUI and dispatches the selected command and
arguments through the normal CLI, so output modes, error handling, exit codes,
and terminal-restoring commands such as `heybe config edit` behave the same as
when invoked directly. Cancelling with `Ctrl+C` exits with status `130`.

## Configuration

The `config set` and `config unset` commands are available from the command
browser. Search for `config` at the main menu, open the Config group, then
search for `set`. Enter a dotted key in the `KEY` field and its value in the
`VALUE` field, then press `Enter` or `Ctrl+R`:

```text
music.library ~/Music
music.cookie_file ~/cookies.txt
tools.ffmpeg /usr/local/bin/ffmpeg
```

Use `config unset KEY` to reset a setting to its default or PATH lookup. See
[Configuration](configuration.md) for all keys.

Textual is imported only when the TUI launches, so normal CLI commands do not
pay its startup cost.
