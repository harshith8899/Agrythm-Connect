# Field notes MCP: an assistant that reads and writes the field data

**Sprint 2 · 18 Dec 2026 · Harshith · From the meeting of 13 Dec ("MCP workflow for field notes") · Status: built**

## What it is
An MCP server, so an AI assistant (Claude Code, Claude Desktop) can work with Mock Trust AI and Agrythm Connect by chat,
for example "Sy 190/8 has leaf spots, record the visit" or "how did yesterday's calls go?".

| Tool | What it does |
|---|---|
| `list_farmers` | Farmers and plots, with advisory status; optional search |
| `get_farmer` | One plot: crop, variety, planting date, soil test, field work, visit, advisory |
| `list_calls` | Agrythm Connect's visit and advisory calls: status, outcome, summary, next try |
| `record_visit` | Visit done, with what was seen; Agrythm Connect then calls (or at the evening time) |
| `save_advisory` | Advisory draft: custom (advice in words) or product (steps) |
| `approve_advisory` | Approves it, which starts the advisory call; the assistant asks the person first |
| `add_farmer` | A new farmer and plot: name, village, call language, crop, agronomist; plot, phone, district, FPO optional |
| `edit_farmer` | Changes a farmer's or plot's details: name, language, village, district, agronomist, FPO, crop, variety, plot, active, phone |

## It asks, never guesses
- "The observation is leaf spots" with no farmer: it asks which farmer and which plot, with the list to choose from.
- A name with two plots: it asks which plot (survey/hissa). A name that matches nobody: it says so and asks again.
- Missing details (what was seen, custom or product, products and doses): it asks for them.
- Every change is read back first ("Record a visit to ... with: leaf spots?") and done only after a yes.

## Rules
- It uses the running local demo over its own web API and never opens a database.
- Phone numbers are hidden in everything it returns.
- A visit with no observations is refused (no observations, no call).
- A farmer with the same name and village already there: it asks whether this is another plot, so nobody is added twice.
- A new farmer's crop variety, stage and planting dates start empty (the page copies a demo farm to start from).
- A phone typed in the chat is part of that conversation, which goes to the AI provider. The tool masks it in what it
  says back, but cannot hide what was typed. For real farmers, add them without the phone and type the number on the
  Mock Trust AI page (Edit farmer), or use the Excel import.

## How to use
Start the demo (`python mock-trust-ai/run_demo.py --local-farm-data`), then:
- **Claude Code / Claude Desktop:** the `agrythm-field` server in `.mcp.json` (runs on the computer itself).
- **ChatGPT / claude.ai:** they only reach servers on the internet. Run `python mock-trust-ai/mcp_server.py --http 8095`
  with a long secret `FIELD_MCP_SECRET` in `gate0/.env`, open an HTTPS tunnel to port 8095, and add the connector URL
  `https://<tunnel>/mcp/<secret>` (ChatGPT: Settings, Apps and Connectors, developer mode; claude.ai: Settings, Connectors).

## Still open
The live server on Render (it needs a sign-in for the assistant); Kannada observations.

## For developers
`mock-trust-ai/mcp_server.py` (no packages needed), `.mcp.json`, tests `mock-trust-ai/tests/test_mcp_server.py`.
