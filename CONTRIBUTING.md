# Contributing

Fixes, ideas and results from other Macs are welcome.

- **Something is wrong?** [Open an issue](https://github.com/chrisrusselljr/local-chat/issues/new/choose)
  with your Mac, its memory, the model, and what you saw. Leave private text out.
- **A security problem?** [Report it privately](https://github.com/chrisrusselljr/local-chat/security/advisories/new),
  not in an issue.
- **A bigger change?** Open an issue first, so nobody works for nothing.
- **How fast is it on your Mac?** [Measure it](docs/performance.md#measure-your-mac)
  and share the result.

## Make a change

You need an Apple silicon Mac, Python 3.11 or newer (`brew install python`), and Apple's
command line tools (`xcode-select --install`).

1. Fork the repository and make a branch.
2. Change one thing, with a test that fails without it.
3. Run `make test`, then `make install` and try it in the app.
4. Open a pull request that says what changed for the person using it.

Both checks have to pass before it can be merged. The conventions are in
[AGENTS.md](AGENTS.md), and [How it works](docs/architecture.md) explains the parts.
