# Local Chat

**Your own private AI, on your own Mac.** It is free, needs no account and works offline.
Nobody keeps your chats, tracks you or trains on what you type. Use it on its own or next to
Claude.

**[Download for Mac](https://github.com/chrisrusselljr/local-chat/releases/latest/download/Local-Chat.zip)**
(30 MB) · then click **Download** next to the model, and chat. [Steps](#install)

![Local Chat, a Mac app running a local LLM, plans a bug fix, asks before it edits and runs the tests](docs/images/demo.webp)

*A real task on a small demo project. It took 73 seconds, and is replayed here at an even pace.*

### What you need

| | Required |
|---|---|
| **Mac** | Apple chip: M1 or newer. Check in the Apple menu › **About This Mac**, next to **Chip** |
| **macOS** | 13 Ventura or newer |
| **Memory** | 8 GB at least, for a small model. **16 GB or more for the recommended ones** |
| **Free disk space** | 9 GB for the small model, 15 to 42 GB for the recommended ones |
| **Internet** | To download the app and a model. After that only for searches, if you use them |

**Does not work on** Intel Macs, Windows, Linux, iPhone or iPad. [Something else?](#something-else)
lists apps that do. Whether it will be *fast* depends on the chip:
[Will it be fast on my Mac?](#will-it-be-fast-on-my-mac)

[Install](#install) · [Will it be fast on my Mac?](#will-it-be-fast-on-my-mac) ·
[Features](#features) · [First steps](#first-steps) · [Shortcuts](#shortcuts) ·
[Privacy](#privacy) · [Troubleshooting](#troubleshooting) · [Contribute](#contribute)

| Working on a project | Writing something to paste |
|---|---|
| ![A finished coding task with its checklist and steps, in dark mode](docs/images/task.png) | ![A short email in a block with its own Copy button, in light mode](docs/images/chat.png) |

## Why run your own?

- **It answers.** Hosted models turn down a lot of questions, [harmless ones
  included](https://arxiv.org/abs/2405.20947). The main models suggested here seldom do, and
  the app adds no filter of its own.
- **It is free.** No subscription, no limits, no price per message. You pay with disk space
  and battery.
- **Nobody keeps your chats.** Big AI companies [train on what people
  type](https://hai.stanford.edu/news/be-careful-what-you-tell-your-ai-chatbot) unless they
  opt out, where they can. Here your chats stay on your Mac.
- **It is yours.** It works on a plane, and nobody can change it, limit it or take it away.

People use their own for straight answers, for health, legal or personal questions they would
rather not upload, for private code, and for **security testing**, which is why I made it. It
also works [next to Claude](docs/use-from-claude.md), which can hand it work.

**An answer is not always right.** A model that fits on a laptop is less capable than the
largest hosted ones, and it can be confidently wrong. Check what matters, and read a command
before you approve it. What you do with an answer is up to you, and so is staying within the
law.

Macs with 8 GB, and most without a Pro or Max chip, are offered a small regular model, which
still says no to some things. [Models](docs/models.md) has every choice.

## Features

- **Chat that is easy to reuse.** Copy gives you the answer alone: formatted in Mail,
  Docs and Notes, clean text in Messages, columns in a spreadsheet. A prompt it writes
  for another assistant copies in one piece, Markdown and code blocks included.
- **Say it instead.** Dictate, and the model turns your ramble into a clear message for
  you to check, question and exclamation marks included. macOS does the listening, on this Mac.
- **It suggests what to ask next.** After a reply, a likely next message waits in the empty
  box. Return sends it, Tab lets you edit it, and typing replaces it. To turn this off, use
  the ••• menu at the top of a chat.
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
- **AI agents can run it.** Claude, or any app that speaks MCP, can ask your local model, leave
  it working, and find, read and tidy the chats it started, from this Mac or another one.
  Your own chats and every approval stay with you. See
  [Use it from Claude](docs/use-from-claude.md).

## Install

1. **[Download Local Chat](https://github.com/chrisrusselljr/local-chat/releases/latest/download/Local-Chat.zip)**,
   open the zip, and drag the app to Applications.
2. **Open it.** The first time, macOS says it could not check the app, because this free
   project is not registered with Apple. If you trust it, click **Done**, go to **System
   Settings › Privacy & Security**, scroll down, and click **Open Anyway**.
3. **Click Download** next to the model it suggests for your Mac. Chat opens by itself
   when the model has arrived. You can quit in between; it continues when you reopen the app.

![The first window: one suggested model with a Download button](docs/images/setup.png)

Everything it needs is inside the app. Before a download starts, it checks that your Mac
can run models and has the memory and disk space, and it tells you if one will be slow.

**In Terminal instead**, this does steps 1 and 2, and later updates the app:

```bash
curl -fsSL https://raw.githubusercontent.com/chrisrusselljr/local-chat/main/install.sh | zsh
```

**With a coding agent**, say: *“Set up github.com/chrisrusselljr/local-chat for me.”* It
finds its instructions in [AGENTS.md](AGENTS.md).

| Your connection | 3.4 GB | 9.3 GB | 17 GB | 37 GB |
|---|---|---|---|---|
| 100 Mbit/s | 5 min | 12 min | 23 min | 50 min |
| 500 Mbit/s | 1 min | 3 min | 5 min | 10 min |

Later, if you want them:

- **A newer version.** The sidebar tells you when there is one. Click it, or the
  version number in the corner below your chats. Your chats and models stay.
- **Another model.** Click the model's name in the message box, then **Add a model…**. You
  can paste the link of any GGUF model on Hugging Face. See [Models](docs/models.md).
- **GitHub search.** `brew install gh`, then `gh auth login`.
- **Better web search.** Choose **Local Chat › Web Search Key…** and paste a free
  [Tavily](https://app.tavily.com) key.
- **Use it from Claude.** Claude can hand work to your local model through MCP. See
  [Use it from Claude](docs/use-from-claude.md).

To remove it, delete the app and `~/Library/Application Support/Local Chat`, which holds
your chats and models.

## Will it be fast on my Mac?

| Your Mac | Suggested model | What to expect |
|---|---|---|
| 64 GB or more | Qwen4 35B Uncensored | Fast, and the most capable. 39 tokens a second on an M1 Max |
| 32 to 48 GB, with a Pro or Max chip or an M5 | Inkling 2 Mini Uncensored | Good answers, at reading pace. 22 tokens a second on an M1 Max |
| 16 to 24 GB, with a Pro chip or an M5 | Inkling 2 Mini Uncensored, compact | 8 to 17 tokens a second, estimated |
| M1 to M4 without Pro or Max, 16 GB or more | Qwen3.5 4B, regular | Quick, for simple tasks. The compact Inkling fits, but is slow |
| 8 GB | Qwen3.5 4B, regular | Simple tasks only. It is often wrong about harder ones |

A token is about three quarters of a word. Only the M1 Max with 64 GB was measured. The
rest is calculated, so [your results](docs/performance.md#measure-your-mac) are welcome.
[Performance](docs/performance.md) has the numbers for each effort setting.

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
| ↩ in an empty box | Allow the step it asks about, or send the suggested message |
| ⇥ or → in an empty box | Put the suggested message in the box, to edit it |
| ⌘↩ | Send now: the reply stops and keeps what it wrote. The next one covers your new message and what was unfinished. In an empty box, it sends the first message waiting |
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
switch **Web** off. Once a day it asks GitHub if there is a newer version. GitHub sees
your IP address, as any website does, and nothing about you or your chats. To turn that
off, untick **Local Chat › Check for Updates Daily**. Commands you approve run as you, without a sandbox.

## Troubleshooting

| What you see | What to do |
|---|---|
| “Local Chat” Not Opened | macOS asks this once: see step 2 of [Install](#install) |
| “No model” | Click **Add a model** |
| A download stops | Click **Continue**. It goes on from where it was |
| The model does not start | Very new models need a newer llama.cpp than the one inside the app. Run `brew install llama.cpp`, and the app uses whichever is newer. Then press **Retry** |
| The Mac feels slow | Quit the app or switch to a smaller model. The model also leaves memory after 10 idle minutes |
| The image button is greyed out | The model needs its `mmproj` file next to it to see images |
| GitHub search does not work | Run `brew install gh`, then `gh auth login` |
| GitHub asks to wait | It allows 10 code searches a minute. The app waits up to a minute and tries again, or tells you how long it takes |

## Something else?

These are good too, and some do more. Checked on their own pages in December 2026.

| App | Download, needs | First model | Better when |
|---|---|---|---|
| **Local Chat** | 30 MB, Apple chip, macOS 13 | Chosen for your Mac, and seldom refuses if it is one of the bigger ones | You want that ready-made, in a simple app |
| [LM Studio](https://lmstudio.ai) | 702 MB, Apple chip, macOS 14 | You choose | You want many settings, or Windows and Linux. Closed source |
| [Ollama](https://ollama.com) | 239 MB, macOS 14 | Regular or in the cloud | You have an **Intel Mac**, or connect other apps |
| [Jan](https://jan.ai) | 116 MB, Apple chip, macOS 13.6 | Chosen for you | You want cloud models too, or Windows and Linux |
| [Llama](https://github.com/ggml-org/Llama-macOS) | 1.3 MB plus its engine, Apple chip, macOS 15 | Regular, matched to your Mac | You want a menu bar app by the makers of llama.cpp |

## Contribute

Fixes, ideas, and speed results from other Macs are welcome: see
[Contributing](CONTRIBUTING.md). To build it yourself, you need Apple's command line tools
(`xcode-select --install`):

```bash
git clone https://github.com/chrisrusselljr/local-chat.git && cd local-chat && make install
```

[How it works](docs/architecture.md) explains the parts and the decisions behind them. The
server uses only Python's standard library, the interface is plain JavaScript, and the
window is a small Swift program.

## Who made it

Local Chat is by [Chris Russell Jr.](https://www.chrisrusselljr.com), a software engineer
who builds AI agents. [The story behind it](https://www.chrisrusselljr.com/blog/why-i-run-my-own-ai-on-my-mac/)
is on the blog.

For what comes next, follow on [GitHub](https://github.com/chrisrusselljr),
[LinkedIn](https://www.linkedin.com/in/chrisrusselljr/) or
[X](https://x.com/chrisrusselljr), or subscribe to the
[blog's feed](https://www.chrisrusselljr.com/rss.xml).

## Licence

[MIT](LICENSE). It includes [other open source projects](docs/third-party.md). Models are
not included, and each has its own licence. What a model writes, and what you do with it,
is up to you: the bigger ones seldom decline a question, and they can be wrong.
