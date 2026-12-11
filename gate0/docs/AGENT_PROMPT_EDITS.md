# Agent prompt edits: interruptions and long answers (proposed 16 Nov 2026)

Edits 1 to 4 below were applied to agent version 15 on 16 Nov (the draft was committed as 15). Apply any new change to the **draft** only, test with a real call,
then commit a new version and pin it (`SARVAM_APP_VERSION` in Render, and the inbound deployment, which must be paused to edit).

## What was seen on a real call
1. The farmer spoke while the agent was talking and the agent carried on instead of stopping and answering.
2. When the farmer said "understood" early (before the agent had finished), the agent kept talking.

## Why a prompt change helps, and what it cannot do
Stopping the audio the moment the farmer speaks is done by Sarvam's voice detection, not by the prompt (settings below). What the
prompt controls is how long each turn is, what the agent does with an interruption once it hears it, and what it does when the
farmer says "understood" in the middle of the weather. Long turns make a missed interruption feel much worse, so the prompt asks
for short turns. These edits are general rules for how the agent speaks, not a patch for one sentence.

## Prompt edits (exact `old_text` to `new_text`, state `start`)

### 1. New section "HOW YOU SPEAK" before "WHAT YOU KNOW FOR THIS CALL"
old_text:
```
\n\nWHAT YOU KNOW FOR THIS CALL\n
```
new_text:
```
\n\nHOW YOU SPEAK\n- Keep every turn short: one or two short sentences (about 20 words), in simple spoken words. Never read out a long paragraph.\n- Give information in small pieces and let the farmer answer between them.\n- If the farmer starts speaking while you are speaking, stop at once, listen to everything they say, and answer what they just said. Do not finish your old sentence and do not go back to it unless they ask.\n- Never repeat anything you have already said unless they ask you to.\n\nWHAT YOU KNOW FOR THIS CALL\n
```

### 2. Weather given in two short parts, and what to do if the farmer says "understood" in the middle
old_text:
```
and then give the weather update right away, in short natural sentences: the place, today's lowest and highest temperature, wind speed, chance of rain and humidity, using exactly the figures above. Do not ask whether it is a good time to talk. Then ask once whether they understood it.
```
new_text:
```
and then give the weather update right away, in two short parts: first the place and today's lowest and highest temperature; then the wind speed, chance of rain and humidity, using exactly the figures above. Do not ask whether it is a good time to talk. If the farmer says they understood, or says okay, while you are still giving it, stop at once: do not start again and do not repeat what you already said; say any of the facts you have not yet said in one short sentence, and then ask once whether they have any question. When all of it has been given, ask once whether they understood it.
```

### 3. "Understood / okay" at any point
old_text:
```
   - Understood / okay: ask once, in simple words, whether they have any other question about this weather. Do not end the call until they say they are clear and have nothing more to ask.
```
new_text:
```
   - Understood / okay (at any point): do not repeat or add to what you said. If some facts were not given yet, give them in one short sentence. Then ask once, in one short sentence, whether they have any other question about this weather. Do not end the call until they say they are clear and have nothing more to ask.
```

### 4. Interruptions
old_text:
```
   - If the farmer interrupts, answer the new question instead of repeating your earlier answer.
```
new_text:
```
   - If the farmer interrupts you, stop speaking immediately, then answer only the new question in one or two short sentences instead of repeating your earlier answer.
```

Nothing else in the prompt changes: the farmer-calling-back branch, the callback rules, the strict limits, the closing and every Hindi,
Kannada and Telugu phrase stay as they are. Native-speaker review of the language lines is still pending.

## Voice detection (draft change to try, `interaction_config.vad_config.speech_frame_config`)
Version 14 already has `volume_threshold -45`, `silence_duration_frames 6`, `analysis_frame_size 8`, and the interruption still did not stop the
voice. The allowed values are `volume_threshold` in -50, -45, -40, -35, -25, -20 (more negative should be more sensitive) and
`silence_duration_frames` in 4, 6, 9, 12 (`analysis_frame_size` is that number plus 2).
- Try `volume_threshold -50` and leave the rest. A phone line is quiet, so a more sensitive threshold lets a soft voice count as speech.
- `num_initial_ignored_frames` cannot be changed through the connector; if the voice only fails to stop in the first seconds of a
  sentence, ask Sarvam what its default is and whether it can be shortened.
- Too sensitive a threshold can let line noise or an echo of the agent's own voice cut it off: test once on speaker and once with earphones.
- If the voice still does not stop, that is Sarvam's platform behaviour and should go to Sarvam support with a call id and the time.

## How to test
Three calls, each on a real phone: (1) interrupt the agent in the middle of the weather with a question; (2) say "understood" while
it is still giving the weather; (3) say nothing until the end. Check that the agent stops and answers, that it does not start the
weather again, and that `understood_weather` is still recorded as `yes` on the dashboard.


## Found in the first real tests (17 Nov), to apply when the Sarvam connector is back
1. **Farmer details missing on an incoming call, and weather invented.** The cohort push to the inbound line was failing (HTTP 422), so the agent had a blank name and
   no weather and still spoke weather figures. Fix the push first (the "call-back line" note now carries Sarvam's reason). In the prompt, add to WHAT YOU KNOW:
   "Never say a temperature, wind speed, chance of rain, humidity, place or name that is not written in the values above. If a value is empty, say nothing about it."
2. **Silence after the greeting, then the call ends.** The agent has an inactivity nudge at 5 s ("Hey, are you still on the call?") and ends the call after consecutive
   nudges. A farmer needs longer to answer a long greeting on a phone line. Change the nudges to a first nudge at about 12 s and a second at about 20 s, and end only after
   three, not one or two. In the prompt, replace the rule "Only says hello, stays silent...: repeat your greeting once. If there is still no real reply, say the normal goodbye
   and end" with: wait; after the first silence ask once "Can you hear me?" in the call's language; end only after a third silence, with the normal goodbye.
3. **Voice threshold.** Version 15 has `volume_threshold -50` (more sensitive). If line noise or the agent's own echo is being taken for speech, the farmer's real words can be missed and
   the agent thinks they are silent. Put it back to -45 and test the silence again before touching anything else.
4. **An unknown or inactive caller.** The agent ends the call after one sentence (already in version 15); the line still answers it. Stopping the answer itself is for Sarvam.


## Edits ready for v17 (19 Nov), APPLIED 19 Nov: committed as v17, inbound deployment moved to v17 (draft only, then commit, pause, move, resume)
These replace the 17 Nov silence item 2. The existing script is adjusted, nothing new is written.

1. **Silence (decided 19 Nov).** If the farmer is silent for 7 seconds the agent asks "are you there?"; after 10 more seconds of silence it asks again;
   if there is still no reply it ends the call politely. In Sarvam's silence nudges (`configure_silence_nudges`): first nudge at 7 s, second at 10 s after
   the first, end the interaction after the second nudge goes unanswered. In the prompt, replace the bullet that starts
   "Only says hello, stays silent, or you cannot hear them" with:
   "Only says hello, stays silent, or you cannot hear them: do not give the weather. When the farmer has been silent for about 7 seconds, ask once, in the
   call's language, whether they are there (Hindi \"क्या आप वहाँ हैं?\", Kannada \"ನೀವು ಅಲ್ಲಿದ್ದೀರಾ?\", Telugu \"మీరు అక్కడ ఉన్నారా?\", English \"Are you there?\"),
   then wait about 10 seconds. If they are still silent, ask once more. If there is still no reply, say politely that they may be busy and that we will call
   them again later (Hindi \"लगता है आप व्यस्त हैं। हम आपको बाद में फ़ोन करेंगे।\", Kannada \"ನೀವು ಬ್ಯುಸಿ ಇರಬಹುದು. ನಾವು ನಂತರ ಕರೆ ಮಾಡುತ್ತೇವೆ.\",
   Telugu \"మీరు బిజీగా ఉండవచ్చు. మేము తర్వాత కాల్ చేస్తాము.\", English \"You may be busy. We will call you later.\"), say the normal goodbye from CLOSING and
   end the call. Never end the call before the second 'are you there' has had its 10 seconds."
   The call then counts as not reached, so the retry rules call the farmer again later.
2. **Already served today.** In the bullet "if we already gave them today's weather and they understood it", say in one short sentence that today's weather was
   already shared and the next update comes tomorrow, say the normal goodbye and end; do not give the weather again, even if asked. The backend `completed`
   context says the same (PR 63). This dry-ran clean on the draft (prompt sha 8d50c31a735deb9d).


## Agent v19 (21 Nov): patient with a slow farmer, fast checks, no hang-up while the farmer is talking
APPLIED to the draft on 21 Nov (the Sarvam connector was first on another workspace). Found in real calls on 20 Nov: the agent waited 9 to 10 s before
"are you there" (7 s set, plus speech and delay); farmers take about 11 s to start answering; and in one call (20 Nov, 19:21) a farmer's long sentence with
pauses was answered in pieces, then the agent ended the call in the same turn as its refusal, before the last words were heard.
1. **Silence nudges** (end the call after the last): 3 s "Are you there in the call?", then 3 s "Are you still there in the call?", then 4 s
   "You may be busy. We will call you later. Thank you, have a good day from Agrythm." (changed on 22 Nov from 5/4/4 at the team's request.) Sarvam's nudge
   timer is one setting for every pause, so it cannot tell "the farmer is thinking" from "the farmer was asked if they are there". Calls on 20 Nov showed
   farmers taking about 11 s to start answering, so a slow farmer may now hear both questions: if that happens, raise the first two values. The real delay is
   the setting plus about 2 to 3 s of speech and processing.
2. **Prompt, silence bullet:** after any question or turn the agent waits quietly at least 3 s unless the farmer speaks and never replies to half a
   sentence; it asks "are you there in the call" at about 3 s, waits about 3 s, asks "are you still there in the call", waits about 4 s, then the polite
   goodbye. If the farmer starts to speak at any moment, even during "are you there" or the goodbye, it stops, listens and answers.
3. **Prompt, CLOSING and STRICT LIMITS:** the agent never ends the call while the farmer is speaking; it listens to everything, answers first if the last
   words were a question or something new, and ends only after a clear closing (or after refusing an off-topic request twice).
4. **Not changed:** the voice setting `silence_duration_frames` (6): raising it to 9 would stop the agent answering half a sentence but slows every answer.
   `volume_threshold` stays -45.


## Agent v20 draft (23 Nov): the silence question was mistranslated
Found in the 23 Nov test call (v19): Sarvam machine-translates the silence-nudge text, and "Are you there in the call?" became Kannada "ನೀವು ಕರೆ ಮಾಡಿದ್ದೀರಾ?",
which means "Did you make the call?" (the dashboard's English line showed "Have you made a call?"). The other languages were fine.
- Nudge text (English, translated by Sarvam on save): 3 s "Hello, are you there? Can you hear me?", 3 s "Hello, are you still there? Can you hear me?", 4 s the polite
  goodbye (unchanged). Read back after saving: Kannada "ಹಲೋ, ನೀವು ಇದ್ದೀರಾ? ನಾನು ಹೇಳ್ತಿರೋದು ನಿಮಗೆ ಕೇಳಿಸ್ತಿದೆಯಾ?", Hindi, Telugu and the rest read correctly.
- Prompt: the two "are you there" phrases (Hindi, Kannada, Telugu, English) in the silence bullet match the nudge text.
- Lesson: after changing any nudge or intro text, read the saved translations back (`agents get`, config.interaction_config.nudge_config) before committing a version.
- Known and not changed: the dashboard's "Show English" uses Sarvam's translate API on the stored text; it renders "Chetan Dabke's assistant" as "an assistant"
  in places. Sarvam's own interaction record carries a better English line per turn (`en_text`) and could be used instead.

### The goodbye must not promise a call (23 Nov, same draft)
Found in a second test call: the farmer said "I understood" while the weather was being read, was asked if they had any questions, and stayed silent. The silence
timer ended the call with "We will call you later", but the dashboard (correctly) showed Completed: the farmer had understood, the weather email was sent, and no retry
is planned. The silence goodbye is one fixed text for every silence in a call, so it cannot know whether a retry will follow.
- New final nudge (and the matching prompt phrase): "You may be busy, so I will end the call now. Thank you, have a good day from Agrythm." No promise of a later call.
- A farmer who never spoke is still retried by the normal rules (up to 3 attempts a day), without being told in the call.
- Translations were read back after saving: Kannada, Hindi, Telugu and the rest are correct.


## Agent draft after v20 (23 Nov): openings chosen by the backend for incoming calls
The backend now sends an opening per caller with the roster (`initial_bot_message`), see DECISIONS.md. One prompt sentence was added to HOW THE CALL GOES, step 1,
after "Wait for the answer and do not give any weather yet.": if the first message already said today's weather was shared, that the farmer does not need it, that
the calls are stopped or that the number is only for registered farmers, the agent says nothing more on its own and asks nothing; if the farmer speaks it answers in
one short sentence (never giving the weather again), says the goodbye and ends; if the farmer is silent the silence rules end the call. Commit it as the next version, move the deployment (paused) and set `SARVAM_APP_VERSION`.


## v24 (8 Dec 2026): ask who it is only on the farmer's first calls
Asked by the team lead (user): asking "Am I speaking with ...?" on every morning call frustrates a farmer who has heard us
many times. Committed as **version 24** of "Agrythm connect - Weather info".
- Intro (every language regenerated by Sarvam): "Namaste, I am Chetan Dabke's assistant, calling from Agrythm." It no
  longer asks the name itself. Calls a farmer makes to us keep their own openings (set per call by the backend).
- New inputs `identity_check` (yes/no, default yes) and `call_topic` (for example "today's weather for Halbarga").
- On our own call, after the farmer's hello: with `identity_check=yes` (the farmer's first 3 answered calls of any kind,
  `GATE0_IDENTITY_CHECK_CALLS`) the agent asks "Am I speaking with <farmer>?" (a second time only if unclear) and then
  gives the weather as before. With `no` it never asks who it is; it asks "Do you have a few minutes to hear today's
  weather for <village>?" and gives the weather after a yes, or takes a callback time.
- Tested by text chat on 8 Dec: `no` → "Do you have a few minutes to hear today's weather for Halbarga?" → yes → the five
  facts → "Did you understand?"; `yes` → "Am I speaking with Ravi?" → "Thank you, Ravi ji" and the weather. Not yet tested
  on a real phone call.
- To use it: set `SARVAM_APP_VERSION=24` and `SARVAM_WEATHER_IDENTITY=on` together (Render for production, `gate0/.env`
  locally). The switch without version 24 would make every weather call fail (Sarvam refuses undeclared details); version
  24 without the switch asks the name on every call, as before.

## v25 (9 Dec 2026): no honorific after any name
Asked by the team lead (user): the agent said "ji" to everyone. Committed as **version 25** (v24 plus this).
- Step 3 of HOW THE CALL GOES no longer says "name + जी / ಅವರೇ / గారు". It now says: say the farmer's name only when
  asking whether you are speaking with them; never add "ji" or any other honorific after a name, for the farmer,
  Chetan Dabke or anyone else; show respect through polite verb forms and a calm tone.
- "Chetan Dabke ji's automated AI assistant" is now "Chetan Dabke's automated AI assistant".
- Tested by text chat on the draft in Hindi: no "जी" anywhere. Test values reset to empty before the commit.
- In use locally (`SARVAM_APP_VERSION=25` with `SARVAM_WEATHER_IDENTITY=on` in `gate0/.env`). Production stays on its
  own version until Render's two settings are changed together.

## v26 (10 Dec 2026): unknown callers are welcomed (guardrails GR-01, GR-02, GR-20)
- A caller with no farmer name is welcomed and asked whether they would like to register; the agent takes name, village and crop one at a time and says our team will help them get started.
- Documents or fees: only name, village and crop are needed for now; the agent invents no document list or fee and notes the question for the team.
- Registered with another phone: name and village only, never a phone number; no weather or field detail on that call.
- Never says "this number is only for registered farmers".
- Known issue (also in v25): in a Sarvam text chat with an empty name, the first reply may still ask "Am I speaking with Ramesh?" (an invented name; "Ramesh" is nowhere in the prompt). After the caller answers, the agent follows the registration steps. To check on a real incoming call before the inbound line is moved off v23.

## v27 (10 Dec 2026): an unknown caller never gets weather
- Chat tests showed v23 (the incoming line) and v26 inventing a full weather report for a caller whose number is not known, once the caller gave a name or insisted.
- v27 lists the call's values in quotes at the top, so an empty value is visible as "", says example names and places are never real values, removes the Halbarga example, and gives a fixed answer when an unknown caller asks for weather: "I'm sorry, I can't share the weather on this number yet. Our team will check your details and get back to you."
- Retest passed (see `docs/sarvam_kb/Guardrail_Chat_Tests_10Dec2026.md`). The incoming line still runs v23 until the team moves it.

## v28 (10 Dec 2026): a proper ending after "bye"
- Found by the user: after the farmer said "bye" the agent said only the fixed goodbye and the call ended.
- The closing turn now has three parts: "Okay, sure.", what comes next ("The next weather update will come tomorrow
  morning", the agreed call-back time, or "Our team will contact you" for an unknown caller who gave details), then the
  goodbye. Chat-tested. The outgoing weather call uses it once `SARVAM_APP_VERSION=28` is set; the incoming line is
  still on v23 until the team moves it.
