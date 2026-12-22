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

Say it in your own words: “ask my local model to summarise this”. Claude gets two tools:

- `ask_local_model` sends a prompt and returns the answer. It can continue an earlier
  chat, work in a folder, search the web, and set the effort.
- `check_local_reply` collects an answer that took longer than 100 seconds.

The app opens by itself if needed. Each exchange is a normal chat in its sidebar, and
edits and commands wait for your approval there. Claude cannot approve them. The one
exception is a chat you have set to **Doesn't ask**, for as long as it stays in that folder.
