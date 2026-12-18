# Field notes assistant: what it can do and what it cannot do

**Sprint 2 · 18 Dec 2026 · Harshith**

You talk to the assistant in chat. It works with Mock Trust AI and the Agrythm Connect dashboard.

## How it behaves
- It never guesses. If something is missing, it asks you.
- Before it changes anything, it reads the change back to you.
- It makes the change only after you say yes.
- It hides phone numbers in its answers (******1234).
- It tells you when a call is real. A real call rings a farmer and costs credits.

## What it can do

### Farmers
| You can say | What happens |
|---|---|
| "Show Chetan's farmers." | It lists the farmers and their plots. |
| "Show plot 190/8." | It shows the crop, variety, planting date, soil test and last visit. |
| "Add Ramesh, Hokrana B, Kannada, watermelon, plot 45/2, Chetan." | It adds the farmer after your yes. |
| "Change Ramesh's phone." | It changes the phone after your yes. |
| "Remove plot 45/2." | It removes the plot. The old calls stay. |
| "Import the pink rows from my Excel file." | It shows the plots first. It imports after your yes. |

### Visits and advice
| You can say | What happens |
|---|---|
| "Plot 190/8 has standing water. Record the visit." | It records the visit. Agrythm Connect then calls the farmer. |
| "Advice for 190/8: drain the water today." | It saves the advice as a draft. No call yet. |
| "Approve the advice for 190/8." | It approves it. This starts the advice call. |
| "Products are ready for Ramesh. Bill Rs 1250. Pickup." | It tells the farmer the products are ready. |

### Calls
| You can say | What happens |
|---|---|
| "How did today's calls go?" | It lists the calls and their results. |
| "Show only weather calls from yesterday." | It filters the calls. |
| "Show me Ramesh's last call." | It shows the result and the full conversation. |
| "Give that call in English." | It shows the English translation. |
| "Get the recording of that call." | It saves the audio as a file on the laptop and tells you where. |
| "Call Ramesh now with his advice." | It places the call after your yes. |
| "Cancel all waiting calls." | It cancels them after your yes. |
| "Stop all calls to Ramesh." | It stops them. It asks you why first. |
| "Start Ramesh's calls again." | It starts them again. |

### Problems and messages
| You can say | What happens |
|---|---|
| "What is waiting for Chetan?" | It lists the escalations and the reason for each. |
| "Give this escalation to Kavya." | It assigns it after your yes. |
| "Close this escalation. I called him back." | It closes it after your yes. |
| "Did Ramesh get his WhatsApp?" | It shows which messages went out, and why one did not. |
| "Any alerts?" | It shows the dashboard alerts. |

### Settings
| You can say | What happens |
|---|---|
| "What time are the calls set for?" | It shows all the settings. |
| "Put all of the day's calls at 7 PM." | It changes the setting after your yes. |
| "Are calls real or simulated?" | It tells you. It also shows the credits left. |
| "Switch to real calls." | It warns you about the cost. It switches after your yes. |

## What it cannot do
- **It cannot play a recording in the chat.** It saves the audio as a file instead. You can also play it in the dashboard.
- **It has no recording for simulated calls.** No real call happened, so there is no audio.
- **It cannot use the live system yet.** It works only with the local demo on the laptop. The live system needs a sign-in first.
- **It cannot work if the demo is not running.** Start the demo first.
- **It cannot take a file you attach in chat.** For Excel import, the file must be on the laptop.
- **It cannot make up farmers or values.** If it does not know, it asks you.

## Where the call audio is kept
- The audio stays with Sarvam, our calling provider. It is not in our database.
- Our database keeps the result, the summary and the conversation text.
- The dashboard fetches the audio from Sarvam each time you play it.
- The assistant keeps a copy only of the recordings you ask for. The copy is in `mock-trust-ai/data/recordings` on the laptop.
