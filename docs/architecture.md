# How it works

```
Local Chat.app ── starts ──> python3 -m localchat ── starts ──> llama-server
 (AppKit window,              (chats, tools, context,            (the model,
  WebKit view)  <── HTTP ──>   streaming)            <── HTTP ──>  on the GPU)
                                     ^
Claude ── local-chat-mcp ────────────┘
```

The app contains its own Python and llama.cpp (`macos/helpers.sh`), so there is nothing
else to install. If Homebrew has a newer llama.cpp, that one is used. Each part stops when the one that started it quits, so nothing is left running.

| Path | What it does |
|---|---|
| `macos/main.swift` | Window, menus, folder and save panels, starting and stopping |
| `macos/dictation.swift` | Speech to text, with the recogniser built into macOS |
| `localchat/server.py` | HTTP API and static files, on 127.0.0.1 only |
| `localchat/engine.py` | Runs a reply: generate, use tools, repeat |
| `localchat/history.py` | Fits a conversation into the model's context |
| `localchat/model.py` | Starts llama-server and talks to it |
| `localchat/library.py` | Which models are installed, and which is chosen |
| `localchat/downloads.py` | What suits this Mac, and getting it from Hugging Face |
| `localchat/speed.py` | How fast a model will be on this Mac |
| `localchat/store.py` | Chats in one SQLite file |
| `localchat/dictation.py` | Rewords dictated speech into a clear message |
| `localchat/suggest.py` | Guesses your next message |
| `localchat/tools/` | Files, commands, web, GitHub, checklist |
| `localchat/mcp.py` | Lets Claude and other AI apps use Local Chat |
| `localchat/web/` | The interface |

## Decisions worth knowing

**One shape for messages.** A message is an ordered list of parts: text, thinking,
image, tool. The same list is stored, streamed, drawn, and replayed to the model, so
there is no translation between them to get wrong.

**A reply does not belong to a request.** It runs on its own thread. Anyone watching
gets a snapshot and then live events, so switching chats, reloading or losing the
connection never interrupts it.

**The model is held one step at a time.** With 48 GB of memory or more, two chats can write
at once, each in its own part of the model's memory. Others, and all chats on a smaller Mac,
take turns. The turn is given back while tools run or wait for your approval. A chat waiting
for you never blocks another one.

**Reading is what is slow.** An M1 Max reads about 400 tokens a second, so 50,000 tokens
take two minutes unless they are still in llama.cpp's cache, which needs the start of the
prompt to stay identical. That shapes the whole of `history.py`:

- Room is made rarely and in big steps, and what was removed is saved.
- Old tool output goes first, if that is enough. Otherwise the oldest messages become a
  summary.
- The summary is requested at the end of the conversation that is already cached. Your last
  message in it is kept word for word, as a long job can be summarised many times.
- It happens between messages, once a chat fills about two-thirds of the context, and the
  shorter chat is loaded in advance. A new message always interrupts it.
- An opened chat is read ahead, so the first message after a restart does not wait for it. For
  a new chat the model reads the instructions, which takes 5 seconds off the first answer.
- Side questions, such as the summary, rewording what you dictated or guessing your next
  message, are also asked at the end of the cached chat.

**The queue belongs to the chat, not the page.** Messages sent during a reply are stored
with the chat, and the server starts the next one itself. They survive a refresh and are
answered while you look elsewhere. After a Stop or an error they come back to the message
box, because the plan has probably changed.

**A message that cannot wait does not cancel the one before.** ⌘↩ cuts the reply short and
keeps what it wrote. Several of them are answered together, in the order they were sent. A
model tends to answer the last message only, so `to_model` adds a note after a reply that
was cut: cover what is unanswered, and where messages conflict, the newest wins. A reply
you stopped with Esc gets no such note.

**The page is patched, never rebuilt.** While a reply streams in, only what differs is
changed (`patch.js`), so selecting, scrolling a wide line and pressing Copy keep working.
Finished blocks are not touched again. Scrolling up lets go of the end at once.

**A prompt can hold code.** Models put a prompt in ``` and use ``` inside it. Read
strictly, that ends the block early. `fence.js` lets blocks of prose hold blocks of code.

**Small models need guard rails, not more prompting.** Repeating an identical look-up is
refused, and thinking has a token limit. When 12 tool calls in a row fail or bring nothing
new, or an answer repeats itself, the model is told to try another way. If that happens
twice in a row, the reply pauses and asks for you.

**A long job is not cut off.** A reply has no limit on steps or length. When the
context is full, or one answer reaches its length limit, a new message carries on from
there with the same plan, and what came before can be summarised. This happens before the
queue gets its turn.

**A suggestion is not trusted either.** Return sends it as your own words, and a web page in
the chat could have steered it. So it never contains a link, because links you wrote open
without asking. In a chat that does not ask before it acts, Return only fills it in. When a
reply asks about you there is no suggestion, and neither is there one that states facts
about you: models make them up.

**An AI app is a guest.** Its requests carry a header, and `App.check_agent` lets them use a
short list of routes, in chats that an AI app started. You can share the others. Another
program running as you could leave the header out, so this limits what a well-behaved AI app
does. It is not a wall against malware.

**Tools say what they will do before they do it.** Each call becomes an `Action` with a
title, a detail such as a diff, and a function. Anything that changes the Mac waits for a
yes. Edited files are backed up first. Files that look like secrets are off limits, web
pages on private addresses are refused, and with a folder open, a link the model made up
needs approval because it could carry file contents out.

**No framework and no packages.** The interface is small enough that plain modules stay
readable, and there is nothing to update or audit except two vendored libraries
(markdown-it and highlight.js).

## Tests

`make test` runs everything in parallel with a scripted model (`tests/support.py`).
`tests/test_ui.py` drives the real interface in WebKit, the engine the app uses.
