# Models

Local Chat runs any chat model in GGUF format that your version of llama.cpp supports.

## Add one

1. In the app, click the model's name in the message box, then **Add a model…**.
2. Download a **Q4** `.gguf` file from one of the links. For a model that sees images,
   also get the file whose name starts with `mmproj`. If a name ends in
   `-00001-of-00002`, get every part.
3. Choose **Open models folder**, make a folder there, and put the files in it.

It appears in the menu the next time you open it. One model is in memory at a time, and
switching between two large ones took 12 to 17 seconds. After 10 idle minutes the model
leaves memory. It returns when you start typing.

## Which one

Sizes and licences were checked on Hugging Face in December 2026. The file must fit in
memory with room to spare: on a 64 GB Mac, stay under about 40 GB.

| Model | Q4 size | Licence | Good to know |
|---|---|---|---|
| [Qwen4 35B A3B Uncensored](https://huggingface.co/OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF) | 36 GB | Apache 2.0 | What this app was tuned and tested with. Sees images |
| [Inkling 2 Mini Uncensored](https://huggingface.co/AtomicChat/Inkling-2-Mini-Uncensored-GGUF) | 17 GB | Apache 2.0 | Half the size, sees images, and three to four times slower here. Needs llama.cpp build 12600 or newer. Choose the file ending in `AD-Q4_K` |
| [Qwen4 35B A3B](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF) | 35 GB | Apache 2.0 | The original, which refuses more |
| [Muse Glimmer 1.5 30B](https://huggingface.co/unsloth/Muse-Glimmer-1.5-30B-GGUF) | 16 GB | Apache 2.0 | Meta's newest. Sees images. All 30B are used for every word, so expect it to be slower |
| [Gemma 4 26B A4B](https://huggingface.co/unsloth/gemma-4-26B-A4B-it-GGUF) | 17 GB | Apache 2.0 | Google's, from April. Half the size of Qwen, about as fast here, and tested for chat, prompts, dictation and GitHub search |
| [gpt-oss 20B](https://huggingface.co/ggml-org/gpt-oss-20b-GGUF) | 12 GB | Apache 2.0 | OpenAI's. Text only, for Macs with less memory |

Qwen4 35B Uncensored and Inkling 2 Mini have been tested with everything the app can do:
chat, effort, images, files, commands, plans, web, GitHub, rewording and long chats. On a
busy M1 Max, finding and fixing a bug took Qwen 17 seconds and Inkling 68. Gemma 4 26B was
tested without files and commands. The others have not been tried.

Popular models that do **not** fit in 64 GB: GLM 5.3 Flash (over 150 GB) and DeepSeek
V4.1 Flash (over 200 GB). Mistral 5 Nano (53 GB) loads only with everything else closed.

## Effort

| Setting | What it does |
|---|---|
| Fast | Answers straight away |
| Balanced | Thinks briefly first. Adds a second or two with Qwen4 |
| Deep | Thinks for longer. For maths, tricky code and planning |

Models under about 8B tend to ramble when they think. Use Fast with those.
