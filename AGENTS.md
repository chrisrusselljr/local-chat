# Local Chat, for coding agents

A Mac app for chatting with a language model that runs on the Mac itself. This file is
for you, the agent. People start at [README.md](README.md).

## Set it up for someone

Aim for the shortest way to a first answer. Tell them what each step does.

1. **Check the Mac.** It needs an Apple chip, macOS 13 or newer, 8 GB of memory (16 GB
   for a recommended model) and 9 to 42 GB of free disk space. Stop here otherwise: there is no
   Intel, Windows or Linux version. [Something else?](README.md#something-else) lists
   apps that work there.

   ```bash
   uname -m; sw_vers -productVersion; sysctl -n machdep.cpu.brand_string hw.memsize; df -h ~
   ```

2. **Install the app** (30 MB, nothing else needed). This also updates it.

   ```bash
   curl -fsSL https://raw.githubusercontent.com/chrisrusselljr/local-chat/main/install.sh | zsh
   ```

3. **Get a model.** The app now shows one that suits the Mac, with a Download button. That
   is the easiest way. To do it for them, list what suits this Mac:

   ```bash
   "/Applications/Local Chat.app/Contents/Resources/local-chat-model"
   ```

   Then ask before you download, naming the size and the licence: models are 3 to 37 GB,
   and the suggested ones are Apache 2.0. Add a name from the list, in quotes, or a
   Hugging Face link to download it. It can be stopped and run again to continue.

4. **Check that it works.** This prints `"state": "ready"` once the model has loaded.
   `missing` means there is no model yet, and `error` comes with the reason.

   ```bash
   curl -s "$(cat ~/Library/Application\ Support/Local\ Chat/address)/api/state"
   ```

5. **Connect Claude**, if they want to call the model from there:
   [docs/use-from-claude.md](docs/use-from-claude.md).

Tell them if their Mac will be slow: [docs/performance.md](docs/performance.md) has
numbers. Do not turn off Gatekeeper or other protections, and leave accounts and keys
to them.

## Change the code

```bash
make test      # all tests, about 20 seconds, no model needed
make install   # build the app and put it in Applications; needs Apple's command line tools
make dev       # run from source at http://127.0.0.1:8091 with separate data; quit the app first
```

- Read [docs/architecture.md](docs/architecture.md) before changing how replies, long
  chats or the queue work. The reasons are there.
- Python 3.11+ with its standard library only, plain JavaScript modules, and Swift. There
  are no packages and no build step for the interface. Keep it that way.
- Python is formatted with `black`. Match the style around you, and prefer removing code.
- Every fix comes with a test that fails without it. `tests/ui` drives the real interface
  in the web engine the app uses.
- Words in the app are short and plain, and say what to do next.
- Text from the model, web pages and files is untrusted. Edits and commands need the
  person's approval, and nothing may weaken that.
- Never read, print or commit anything from `~/Library/Application Support/Local Chat`.
  Those are someone's private chats and keys.
