# Licences

Local Chat is under the [MIT licence](../LICENSE). The app also contains the projects
below, unchanged apart from leaving out parts it does not use. Their full texts are in the
app, under **Local Chat › Open Source Licences**.

| Project | Used for | Licence |
|---|---|---|
| [llama.cpp](https://github.com/ggml-org/llama.cpp) | Running the model | MIT |
| [Libraries inside llama.cpp](licenses/llama-libraries.txt) | | MIT, Apache 2.0, BSD and public domain |
| [Python](https://www.python.org), as built by [python-build-standalone](https://github.com/astral-sh/python-build-standalone) | Running the app's server | PSF |
| [Libraries inside Python](licenses/python-libraries.txt), such as OpenSSL and SQLite | | Apache 2.0, BSD, MIT, zlib and public domain |
| [markdown-it](https://github.com/markdown-it/markdown-it) | Showing Markdown | MIT |
| [highlight.js](https://github.com/highlightjs/highlight.js) | Colouring code | BSD 3-Clause |

When `macos/helpers.sh` moves to a newer version of Python or llama.cpp, check these texts
too.

## Models

The app contains no models and this project hosts none. **Download** gets one from its
publisher's page on Hugging Face, unchanged. The licence is shown next to the button, with
a link to that page. By downloading a model you accept its terms.

The suggested models, and the originals they are based on, were all listed as Apache 2.0
when this was checked in December 2026. A link you paste can lead to a model with other
terms, for example no commercial use.
