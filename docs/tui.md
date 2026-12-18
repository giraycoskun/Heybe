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

The screen has two panes:

- **Commands** on the left lists every built-in module command with a search
  box above it.
- **Command detail** on the right shows the command summary, synopsis,
  parameters, and an arguments input with a live command preview.

The Kilim logo is rendered behind the command detail as dim ASCII art. The
detail text wraps to the available pane width and scrolls when it is longer
than the pane, keeping its foreground content readable over the logo.

## Keys

| Key | Action |
| --- | --- |
| `Up` / `Down` | Move through the filtered command list |
| `/` or `Ctrl+F` | Focus the search box |
| `Enter` in search | Return focus to the command list |
| `Enter` on a command | Focus the arguments input |
| `Esc` | Clear an active search unless editing arguments, or return focus to the command list |
| `Enter` in arguments | Run the selected command |
| `Ctrl+R` | Run the selected command from anywhere |
| `Tab` | Move focus between the command list, detail pane, arguments, and search |
| `PageUp` / `PageDown` | Scroll the focused command detail pane |
| `Ctrl+C` | Cancel without running a command and exit with status `130` |

Long command details also respond to the mouse wheel.

## Search

Type in the search box to filter by module, command path, summary, parameter
name, parameter help, or option flags. Multiple space-separated terms must all
match. Matches in the command path are ranked first; otherwise results keep
their registered module order.

When nothing matches, the detail pane reports that no commands were found and
disables the arguments input. Clear the search or press `Esc` from the command
list to restore the full command list.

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
browser. Search for `config set`, focus the arguments input, and enter a dotted
key and value:

```text
music.library ~/Music
music.cookie_file ~/cookies.txt
tools.ffmpeg /usr/local/bin/ffmpeg
```

Use `config unset KEY` to reset a setting to its default or PATH lookup. See
[Configuration](configuration.md) for all keys.

Textual is imported only when the TUI launches, so normal CLI commands do not
pay its startup cost.
