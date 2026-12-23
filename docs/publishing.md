# Publishing

For whoever looks after the repository.

## A version

Set the version in `macos/Info.plist` and merge that. Write what is new for the people
using it in a file outside the repository. Then, on an Apple chip Mac with an up-to-date
`main`:

```bash
make release NOTES="$HOME/notes.md"
```

This runs the tests, builds the app, and publishes `Local-Chat.zip` with its checksum. If
a test fails, nothing is published. The README's download link and `install.sh` then serve
the new version, and apps in use tell their owners within a day.

A published version is final: GitHub does not let its tag or files change. To fix one,
release the next.

## Rules for `main`

Every change goes through a pull request, the owner's too, and `main` cannot be deleted or
rewritten. Both checks have to pass, and a pull request from someone else needs an
approval. GitHub does not let you approve your own, so the owner can merge without one.
Each becomes one commit on `main`, and its branch is deleted. These rules need a public
repository. Set them once:

```bash
gh api --method POST repos/chrisrusselljr/local-chat/rulesets --input .github/main-rules.json
```

## Without the macOS warning

People who download the zip have to choose **Open Anyway** once, because the app is not
notarised. Removing that takes an Apple Developer Program membership (99 US dollars a
year): sign `Local Chat.app` and the programs in its `runtime` folder with a Developer ID,
with the hardened runtime and microphone access, then notarise the zip. Homebrew's own
list of apps asks for the same.
