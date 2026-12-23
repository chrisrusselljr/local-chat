# Use it from Claude

Local Chat includes an [MCP](https://modelcontextprotocol.io) server, so Claude can hand
work to the model on your Mac: bulk rewording, a first draft, or a second opinion.

Claude sees what it asks and what comes back. For text that must stay on your Mac, type it
into Local Chat yourself.

## Connect

```bash
claude mcp add --scope user local-chat -- "/Applications/Local Chat.app/Contents/Resources/local-chat-mcp"
```

For the Claude desktop app's regular chats, add this to
`~/Library/Application Support/Claude/claude_desktop_config.json`, then restart Claude:

```json
{
  "mcpServers": {
    "local-chat": {
      "command": "/Applications/Local Chat.app/Contents/Resources/local-chat-mcp"
    }
  }
}
```

## Use

Say it in your own words: “ask my local model to summarise this”, or “start it on the report
and check back later”. Any app that speaks MCP gets the same tools:

| Tool | What it does |
|---|---|
| `ask_local_model` | Sends a prompt and returns the answer. It can continue a chat, show pictures, work in a folder, search the web, set the effort, or leave the model working |
| `check_local_reply` | Collects an answer that took longer than 100 seconds |
| `stop_local_reply` | Stops a reply, and drops the messages waiting behind it |
| `list_local_chats` | Lists or searches chats |
| `read_local_chat` | Reads a chat, with the steps the model took |
| `update_local_chat` | Renames or archives a chat, or changes its folder, web or effort |
| `delete_local_chat` | Deletes a chat, or restores it within 30 days |
| `local_chat_status` | Says what is running, what waits for you, and which models there are |
| `switch_local_model` | Loads another installed model |

The app opens by itself if needed, and each exchange is a normal chat in its sidebar.

## What stays yours

- **Your chats.** AI apps only see chats that an AI app started. Claude runs in the cloud, so
  what it reads leaves your Mac. To share the rest, choose **Let AI apps use all my chats**
  in the ••• menu at the top of a chat. The same menu takes it back.
- **Approvals.** Edits and commands wait for you in the app, and no AI app can approve them.
  The one exception is a chat that an AI app started and you have set to **Doesn't ask**, for
  as long as it stays in that folder. AI apps cannot turn that on, or write in your own
  chats that have it.
- **The rest.** Only you can delete a chat for good, save a search key or download a model.

## From another computer

Local Chat never listens on the network. An agent elsewhere can reach it through SSH, which
is part of macOS and encrypted.

1. On the Mac with Local Chat, turn on **System Settings › General › Sharing › Remote Login**
   for your user only. Stay logged in on that Mac.
2. Make sure `ssh you@your-mac.local` works from the other computer with a key, without
   asking for a password.
3. On the other computer, connect Claude through it:

   ```bash
   claude mcp add --scope user local-chat -- ssh you@your-mac.local "'/Applications/Local Chat.app/Contents/Resources/local-chat-mcp'"
   ```

Away from home, use a private network such as a VPN instead of opening a port on your router.
Folders and pictures are paths on the Mac that runs Local Chat. Claude on the web or a phone
cannot connect this way.
