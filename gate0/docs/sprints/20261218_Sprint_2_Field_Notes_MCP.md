# Field notes MCP: an assistant that reads and writes the field data

**Sprint 2 · 18 Dec 2026 · Harshith · From the meeting of 13 Dec ("MCP workflow for field notes") · Status: built**

## What it is
An MCP server, so an AI assistant (Claude Code, Claude Desktop) can work with Mock Trust AI and Agrythm Connect by chat,
for example "Sy 190/8 has leaf spots, record the visit" or "how did yesterday's calls go?".

Everything the Agrythm Connect dashboard and Mock Trust AI pages do can now be done by chat (user, 18 Dec 2026).

**Read**

| Tool | What it does |
|---|---|
| `list_farmers`, `get_farmer` | Farmers and plots, with advisory status; one plot's crop, variety, planting date, soil test, field work, visit, advisory |
| `list_calls` | Every call, newest first (weather, visit, advisory, after-spray, products-ready): status, outcome, summary, attempts, next try. Filter by farmer, call type, date; with the transcript if asked |
| `get_call` | One call and its whole transcript; in English too (the dashboard's translation) |
| `get_recording` | Saves the call's audio as a .wav file on the laptop and says where (a chat cannot play audio); simulated calls have none |
| `list_escalations` | Cases waiting for a person: the reason and the owner |
| `list_messages`, `list_alerts` | WhatsApp and email messages (sent or not, and why); the dashboard's alerts |
| `get_settings`, `get_status` | Every setting and its latest changes; Real or Simulated, what is set up, Sarvam credits |
| `list_fpo_orders` | The FPO's orders and whether the products are ready |

**Change** (each one read back first, done only after a yes)

| Tool | What it does |
|---|---|
| `record_visit`, `save_advisory`, `approve_advisory` | Visit with observations; advisory draft (custom or product); approve it (starts the advisory call) |
| `add_farmer`, `edit_farmer`, `remove_farmer` | A new farmer and plot; change details or the phone; remove a plot record (history stays) |
| `import_farmers` | The agronomist's Excel workbook on the laptop: shows the plots, imports after the yes |
| `change_settings` | Any setting, e.g. all the day's calls at one time (19:00), call mode |
| `set_calls_real` | Real or Simulated calls; says plainly that Real rings phones and costs credits |
| `call_now` | Weather, visit or advisory call now (a weather test call kept apart if asked); says first whether it is real |
| `cancel_calls`, `stop_calls` | Cancel one or all waiting calls; stop all calls to a farmer, or start them again |
| `update_escalation` | Assign, resolve (what was done), close (how it was checked) or reopen |
| `mark_products_ready` | FPO: products ready, bill amount, pickup or delivery; Agrythm Connect tells the farmer |

**Still not possible:** playing audio inside the chat (the file is saved instead), and the live system on Render
(the tool works with the local demo; the live one needs its own sign-in first).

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
- A phone may be typed in the chat (team decision, 18 Dec 2026); the tool masks it in everything it says back.
- It signs in to Agrythm Connect as the dashboard's admin: CONNECT_USER / CONNECT_PASSWORD, or the demo's own
  DEMO_ADMIN_USER / DEMO_ADMIN_PASSWORD in mock-trust-ai/.env. Recordings are saved in mock-trust-ai/data/recordings
  (not in git).

## How to use
Start the demo (`python mock-trust-ai/run_demo.py --local-farm-data`), then:
- **Claude Code / Claude Desktop:** the `agrythm-field` server in `.mcp.json` (runs on the computer itself).
- **ChatGPT / claude.ai:** they only reach servers on the internet. Run `python mock-trust-ai/mcp_server.py --http 8095`
  with a long `FIELD_MCP_SECRET` in `gate0/.env`, open an HTTPS tunnel to port 8095, and add the connector URL
  `https://<tunnel>/mcp` (ChatGPT: Settings, Apps and Connectors, developer mode; claude.ai: Settings, Connectors).

## Sign-in (18 Dec 2026)
- On the web nobody can use it without signing in. Connecting opens a page: enter your **Agrythm Connect login**.
- Only an administrator login works, because the tools can change settings and place calls.
- It acts as the person who signed in, never with the laptop's own login.
- It asks to sign in again after 12 hours, or when the server was restarted.
- Five wrong passwords stop new tries for 5 minutes. Only claude.ai, ChatGPT and apps on your own computer can connect.
- The old address with the secret in it no longer works. Remove the old connector and add the new one.
- On the laptop itself (Claude Code), it uses the login in `.env`, so keep the laptop locked.

## Still open
The live server on Render (it needs a sign-in for the assistant); Kannada observations.

## For developers
`mock-trust-ai/mcp_server.py`, `mock-trust-ai/mcp_auth.py` (OAuth 2.1 with PKCE; no packages needed), `.mcp.json`, tests `mock-trust-ai/tests/test_mcp_server.py`, `test_mcp_auth.py`.
