# Local Chat

A Mac app for chatting with a language model that runs on your own computer. It opens
from an icon, works offline, and keeps every chat on your Mac. There is no account and no
subscription: you download a model once, and it is yours to use.

[What it is for](#what-it-is-for) · [Features](#features) · [Install](#install) ·
[First steps](#first-steps) · [Shortcuts](#shortcuts) · [Privacy](#privacy) ·
[Troubleshooting](#troubleshooting) · [Work on it](#work-on-it)

![Local Chat plans a bug fix, asks before it edits and runs the tests](docs/images/demo.webp)

*A real task on a small demo project. It took 73 seconds, and is replayed here at an even pace.*

| Working on a project | Writing something to paste |
|---|---|
| ![A finished coding task with its checklist and steps, in dark mode](docs/images/task.png) | ![A short email in a block with its own Copy button, in light mode](docs/images/chat.png) |

## What it is for

- **Writing you will paste somewhere else:** emails, notes, and prompts for other
  assistants.
- **Private questions** about text, screenshots and files you would rather not upload.
- **Small coding jobs** in a folder on your Mac, where you approve each change.
- **Finding what already exists** on GitHub and the web before you build it.

A model that fits on a laptop is less capable than the largest hosted ones, and it can be
wrong. Check facts that matter, and read a command before you approve it.

## Features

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
  in the app. See [Use it from Claude](docs/use-from-claude.md).

## Install

You need an Apple silicon Mac with macOS 13 or newer, [Homebrew](https://brew.sh), and
Apple's command line tools (`xcode-select --install`). The model has to fit in memory with
room to spare: it has been used on a Mac with 64 GB, with models of 17 to 36 GB. With less
memory, choose a smaller one.

1. Install what it runs on. `gh` is optional and adds GitHub search.

   ```bash
   brew install llama.cpp python gh
   ```

2. In a copy of this repository, build the app and put it in Applications.

   ```bash
   make install
   ```

3. Open **Local Chat**. It asks for a model the first time: see
   [Models](docs/models.md) for which one to get and where to put it.

For GitHub search, sign in once with `gh auth login`. For better web search, choose
**Local Chat › Web Search Key…** and paste a free [Tavily](https://app.tavily.com) key.

## First steps

1. **Ask something.** Type and press ↩. The first answer after opening the app takes
   longer, while the model loads.
2. **Take the answer with you.** **Copy** keeps the formatting, and **Copy Markdown** gives
   you the source. A code block has its own Copy button.
3. **Work on a project.** Choose **Folder**, pick one, and ask for a change. You see the
   diff before anything is saved.
4. **Pick the effort.** Fast answers straight away, Balanced thinks for a moment, and Deep
   is for hard problems.
5. **Tidy up.** Point at a chat to archive or delete it. Both are kept under **Archived and
   deleted**, deleted ones for 30 days.

## Shortcuts

| Keys | What they do |
|---|---|
| ⌘N | New chat |
| ⌘K | Search chats |
| ⌃⌘S | Show or hide the sidebar |
| ↩ / ⇧↩ | Send / new line. During a reply, the message waits its turn |
| ↩ in an empty box | Allow the step it asks about |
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

## Troubleshooting

| What you see | What to do |
|---|---|
| “No model” | Put a `.gguf` file in the models folder: see [Models](docs/models.md) |
| The model does not start | Run `brew upgrade llama.cpp`, as new models need a recent version, then press **Retry** |
| The Mac feels slow | Quit the app or switch to a smaller model. The model also leaves memory after 10 idle minutes |
| The image button is greyed out | The model needs its `mmproj` file next to it to see images |
| GitHub search does not work | Run `gh auth login` in Terminal |
| GitHub asks to wait | It allows 10 code searches a minute. The app waits up to a minute and tries again, or tells you how long it takes |

## Work on it

```bash
make dev    # run from source at http://127.0.0.1:8091, with separate data
make test   # about 20 seconds; no model needed
```

Quit the app before `make dev`, as both use the same port for the model, and put a model in
`~/.local-chat-dev/models`. A link to the app's own folder will do.

`bench/` measures what tests cannot: what a very long chat remembers, how steady the page
is while text streams in, and whether dictation keeps your meaning. Each file says how to
run it.

There are no packages to install: the server uses Python's standard library, the
interface is plain JavaScript, and the window is a small Swift program.
[How it works](docs/architecture.md) explains the parts and the decisions behind them.
