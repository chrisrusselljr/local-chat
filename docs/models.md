# Models

| Model | Download | Memory | Licence | Good to know |
|---|---|---|---|---|
| [Qwen4 35B Uncensored](https://huggingface.co/OpenUncensored/Qwen4-35B-A3B-Uncensored-GGUF) | 36.9 GB | 64 GB | Apache 2.0 | The best here: fast, capable, sees images |
| [Inkling 2 Mini Uncensored](https://huggingface.co/AtomicChat/Inkling-2-Mini-Uncensored-GGUF) | 17.2 GB | 32 GB | Apache 2.0 | Half the size, sees images, writes at about half the speed |
| The same, compact (`AD-IQ2_M`) | 9.3 GB | 16 GB | Apache 2.0 | Squeezed harder to fit. Fine for chat and writing |
| [Qwen3.5 4B](https://huggingface.co/unsloth/Qwen3.5-4B-GGUF) | 3.4 GB | 8 GB | Apache 2.0 | For Macs too small or slow for the others, or to start at once |

The app suggests the best one that fits your Mac and is not too slow on it. The first two
were tested with everything the app does: files, commands, images, web, GitHub, dictation
and long chats. The other two were tested for chat only.

## Add another

In the app, click the model's name in the message box, then **Add a model…**.

- **Paste a link.** Any GGUF model on [Hugging Face](https://huggingface.co/models?library=gguf)
  works if llama.cpp supports it. The app lists its sizes and proposes Q4, the usual
  choice. It adds the file that lets the model see images, if there is one.
- **Use a file you have.** Open the models folder from the same place, make a folder
  there, and put the `.gguf` file in it. For images, add the file whose name starts with
  `mmproj`. If a name ends in `-00001-of-00002`, add every part.

One model is in memory at a time. After 10 idle minutes it leaves memory, and it returns
when you start typing. To remove a model, delete its folder in the models folder.

Behind a mirror? The app follows the `HF_ENDPOINT` setting, as Hugging Face's own tools do.

## Why the bigger ones seldom refuse

Most models are trained to turn some questions down. The Qwen4 and Inkling models above are
versions whose publishers removed that training, which is what “Uncensored” in their names
means. Local Chat adds no filter
of its own.

It does not make a model smarter. Tests of other models changed this way found
[anything from no loss to a clear one](https://arxiv.org/abs/2512.13655), depending on the
method and the subject. An answer can still be wrong, however sure it sounds. For security
testing, stay with systems you own or are authorised to test.

Prefer an original? [Qwen4 35B](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF) works
the same way: paste its link. Qwen3.5 4B in the list is an original too.

## Effort

| Setting | What it does |
|---|---|
| Fast | Answers straight away |
| Balanced | Thinks briefly first |
| Deep | Thinks for longer. For maths, tricky code and planning |

Models under about 8B tend to ramble when they think. Use Fast with those.
