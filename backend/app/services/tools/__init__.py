"""
The tools a model may call, and where they come from.

Every tool is reached over MCP, including the CV's own when the retrieval mode
offers one. A new capability is a new server rather than another branch in an
`if name == ...` chain, which is what adding one used to mean. The CV server
belongs to `services/knowledge/rag`, which builds it and hands it to
`open_tool_router` like any server built in code; this package does not know
the CV exists. It runs in this process over the SDK's in-memory transport: the
index it reads is built at startup and lives here, and putting it behind a
network hop or in its own container would add a moving part for no gain. Optional servers are declared in
`backend/tool-servers.json`, with their secrets in the environment: in-process
ones (GitHub statistics) switched on or off by `enabled`, and remote ones
(GitHub's own server) by whether their variables are set.

```
chat/model_tools.py   ModelTools      OpenAI-shaped: schemas, JSON arguments
  └─ provider.py      ToolProvider    the only contract the chat depends on
       └─ router.py   ToolRouter      public names, routing, policy per server
            └─ connection.py          one MCP session per server
                 ├─ knowledge/rag     in-process, while CV_KNOWLEDGE=rag
                 ├─ github_stats.py   in-process, optional (in_process.py)
                 └─ a remote server   streamable HTTP
```

Nothing above `provider.py` imports `mcp`, and nothing here imports `openai`.

**A dead remote server is left out; a dead required server stops startup.**
The CV's is required: the CV is what the chat is for. GitHub is something it can also do, and an outage there
should cost a hirer a capability rather than the conversation.

**Limits are enforced here as well as by the token.** A remote server's token
is the security boundary — GitHub's is read-only and scoped to public
repositories. The policy (`policy.py`) is something else: it keeps the model on
the owner's own work rather than any repository a hirer names, and caps what a
result can cost, since every tool result is resent to the model on every later
turn of the conversation.

**What a remote server returns is untrusted.** A file in a repository is text
somebody wrote, and the model reads it. Read-only access and the owner
allowlist are what limit what such text could talk the model into.
"""

from app.services.tools.assembly import open_tool_router
from app.services.tools.config import (
    InProcessServerConfig,
    RemoteServerConfig,
    ToolResultsBudget,
    ToolServerConfigError,
    ToolServersConfig,
    load_tool_servers,
)
from app.services.tools.mentions import unknown_tool_mentions
from app.services.tools.provider import (
    DEFAULT_PROGRESS_CODE,
    PROGRESS_CODES,
    ToolDescription,
    ToolOutcome,
    ToolProvider,
)
from app.services.tools.router import ToolRouter

__all__ = [
    "DEFAULT_PROGRESS_CODE",
    "PROGRESS_CODES",
    "ToolDescription",
    "ToolOutcome",
    "ToolProvider",
    "ToolRouter",
    "InProcessServerConfig",
    "RemoteServerConfig",
    "ToolResultsBudget",
    "ToolServerConfigError",
    "ToolServersConfig",
    "load_tool_servers",
    "open_tool_router",
    "unknown_tool_mentions",
]
