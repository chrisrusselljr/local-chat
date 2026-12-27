# Performance

## Measured

On a MacBook Pro with an M1 Max and 64 GB, in December 2026, through the same code as the
app. *First word* and *whole email* are for a five-sentence email. Other programs were
running, as on any Mac in use.

| Model | Effort | Tokens a second | First word | Whole email |
|---|---|---|---|---|
| **Qwen4 35B Uncensored**, Q4_K_M | Fast | 39 | 0.2 s | 3 s |
| | Balanced | 37 | 3 s | 7 s |
| | Deep | 39 | 6 s | 10 s |
| **Inkling 2 Mini Uncensored**, AD-Q4_K | Fast | 22 | 5 s | 14 s |
| | Balanced | 22 | 8 s | 18 s |
| | Deep | 20 | 28 s | 39 s |
| **Inkling 2 Mini Uncensored, compact**, AD-IQ2_M | Fast | 22 | 6 s | 17 s |
| | Balanced | 23 | 7 s | 17 s |
| | Deep | 22 | 27 s | 37 s |
| **Qwen3.5 4B**, Q4_K_M | Fast | 43 to 65 | 0.4 s | 4 s |

Inkling always thinks a little before it answers, even on Fast. Qwen3.5 4B thinks in
circles for about 25 seconds on Balanced, so the app starts it on Fast.

| Model | Download | Memory in use | Loads in | Reads |
|---|---|---|---|---|
| Qwen4 35B Uncensored | 36.9 GB | 26 GB | 12 s | 410 tokens a second |
| Inkling 2 Mini Uncensored | 17.2 GB | 19 GB | 12 s | 130 tokens a second |
| Inkling 2 Mini Uncensored, compact | 9.3 GB | 11 GB | 13 s | 130 tokens a second |
| Qwen3.5 4B | 3.4 GB | 5 GB | 2 s | 500 tokens a second |

A token is about three quarters of a word. Reading matters when you paste something long
or open a project: 10,000 words take Qwen about half a minute, and Inkling almost two. The
app keeps what it has read, so this happens once per chat.

Qwen uses less than its file size, because 14 GB of the file is only looked up now and then
and macOS can leave it on the disk.

**Two chats at once.** With 48 GB of memory or more, two chats can write at the same time.
With Qwen4 35B, each writes about 33 tokens a second instead of 48 alone, so two short
stories were done after 9.3 seconds instead of 13. It takes 1.7 GB more memory. While one
chat reads something long, the other pauses for up to 1.1 seconds at a time. These numbers
come from one run each, with the model program alone.

## Estimated for other Macs

Writing speed depends mostly on how fast a chip reads memory. These are the numbers above,
scaled by that. **Nobody has measured them yet.** The app uses the same estimate to warn
you before you download something slow.

| Chip | Qwen4 35B (64 GB) | Inkling 2 Mini, either size (16 or 32 GB) | Qwen3.5 4B (8 GB) |
|---|---|---|---|
| M1 | – | 4 | 9 |
| M2, M3 | – | 6 | 14 |
| M4 | – | 7 | 16 |
| M5 | – | 8 | 21 |
| M1 Pro, M2 Pro | – | 11 | 28 |
| M3 Pro | – | 8 | 21 |
| M4 Pro | 27 | 15 | 38 |
| M5 Pro | 30 | 17 | 42 |
| M1 Max, M2 Max | 39 | 22 | 55 |
| M3 Max | 29 | 16 | 41 |
| M4 Max | 40 | 23 | 56 |
| M5 Max | 45 | 25 | 63 |

A “–” means that chip is not sold with enough memory. Below about 8 tokens a second you
wait for the words while you read. Long replies on a MacBook Air slow down further when it
gets warm.

On Macs with less than 48 GB, the app reads in smaller steps and keeps shorter chats in
memory (16,000 or 32,000 tokens instead of 64,000), so that the model fits. Reading is about
a quarter slower because of it. The needed graphics memory was measured with those settings:
about 10 GB for the compact Inkling, of the 11 GB that macOS allows on a 16 GB Mac.

## Measure your Mac

```bash
git clone https://github.com/chrisrusselljr/local-chat.git && cd local-chat
parts="/Applications/Local Chat.app/Contents/Resources/runtime"
PATH="$parts/llama:$PATH" "$parts/python/bin/python3" -B -m bench.models ~/Library/Application\ Support/Local\ Chat/models/*/*/*.gguf
```

Quit Local Chat first. It takes a few minutes per model. Please
[share the result](https://github.com/chrisrusselljr/local-chat/issues/new/choose) with your chip
and memory, and it goes in the table.
