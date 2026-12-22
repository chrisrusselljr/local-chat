# Local Chat

A Mac app for chatting with a language model that runs on your own computer. It opens
from an icon, works offline, and keeps every chat on your Mac.

| Working on a project | Writing something to paste |
|---|---|
| ![A coding task with its checklist and steps, in dark mode](docs/images/task.png) | ![An email draft with a list and a table, in light mode](docs/images/chat.png) |

- **Chat that is easy to reuse.** Copy gives you the answer alone: formatted in Mail,
  Docs and Notes, clean text in Messages, columns in a spreadsheet. A prompt it writes
  for another assistant copies in one piece, Markdown and code blocks included.
- **Say it instead.** Dictate, and the model turns your ramble into a clear message for
  you to check. macOS does the listening, on this Mac.
- **Keep typing while it answers.** Messages queue up, in several chats at once, and an
  urgent one can go first.
- **You always see what it is doing.** A checklist for bigger jobs, one line per step,
  and its thinking, folded away until you want it.
- **Works on your files.** Open a folder and it can read, edit and run a project. Every
  edit and command asks first, with a diff.
- **Knows what already exists.** Searches GitHub and the web, reads the actual code and
  pages, and links its sources. GitHub access is read-only.
- **Long conversations.** When a chat gets long, it is condensed between messages, so
  you rarely wait and decisions are not forgotten. Come back later and you are where you
  stopped reading.
- **A tidy history.** Archive what is done, search everything, and get a deleted chat
  back for 30 days.
- **Your choice of model and effort.** Switch models from the message box. Pick Fast,
  Balanced or Deep.
- **Claude can call it.** Ask Claude to use your local model, and the exchange shows up
  in the app. See [Use it from Claude](docs/claude.md).

## Install

You need an Apple silicon Mac with macOS 13 or newer, [Homebrew](https://brew.sh), and
Apple's command line tools (`xcode-select --install`).

1. Install what it runs on. `gh` is optional and adds GitHub search.

   ```bash
   brew install llama.cpp python gh
   ```

2. Build the app, put it in Applications, and add a shortcut to the Desktop.

   ```bash
   make install
   ```

3. Open **Local Chat**. It asks for a model the first time: see
   [Models](docs/models.md) for which one to get and where to put it.

For GitHub search, sign in once with `gh auth login`. For better web search, choose
**Local Chat › Web Search Key…** and paste a free [Tavily](https://app.tavily.com) key.

## Shortcuts

| Keys | What they do |
|---|---|
| ⌘N | New chat |
| ⌘K | Search chats |
| ⌃⌘S | Show or hide the sidebar |
| ↩ / ⇧↩ | Send / new line. During a reply, the message waits its turn |
| ⌘↩ | Send now: the reply stops, keeps what it wrote, and yours is answered |
| ⌘D | Dictate. Right-click the microphone to keep your exact words |
| ⇧⌘C | Copy the last code block, or the last reply as Markdown |
| ⌃⌘A | Archive the chat |
| ⌘-click, ⇧-click | Choose several chats to archive or delete |
| ↑ in an empty box | Edit your last message |
| Esc | Stop the reply |

## Privacy

Chats, images and backups of edited files stay in `~/Library/Application Support/Local
Chat`, readable only by your account. The app listens only on your Mac and refuses
requests from websites. Only searches and the pages it opens leave the Mac, and you can
switch **Web** off. Commands you approve run as you, without a sandbox.

## Work on it

```bash
make dev    # run from source at http://127.0.0.1:8091, with separate data
make test   # about 10 seconds; no model needed
```

`bench/` measures what tests cannot: what a very long chat remembers, how steady the page
is while text streams in, and whether dictation keeps your meaning. Each file says how to
run it.

There are no packages to install: the server uses Python's standard library, the
interface is plain JavaScript, and the window is one Swift file.
[How it works](docs/architecture.md) explains the parts and the decisions behind them.
