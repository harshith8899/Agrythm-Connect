# How to set up WhatsApp messages with MSG91 (second option)

> **We use Meta directly** (decided 4 Dec 2026): see "META_WhatsApp_Setup". This guide is kept in case we move to
> MSG91 later, for example if its startup credits are approved.

After a call, Agrythm Connect can send the farmer a **WhatsApp message**. The code is ready and switched off. It
switches on when the steps below are done. Until then, nothing changes (the weather message still goes by email).

**What the farmer gets on WhatsApp:**
- after a **weather call**: today's weather for their village;
- after a **visit acknowledgement call**: "the agronomist visited your field, your advisory is coming";
- after an **advisory call**: the approved advisory steps in writing (product, dose, how and when).
- **Demo (test) farmers never get a message.** Only real farmers do, and only if they agreed to be contacted.

---

## Part A: Get the free startup credits (do this first, with a NEW account)
MSG91 gives startups **up to 10,000 WhatsApp messages a month for 6 months**. It is only for **new** accounts, so do
this before anything else.

1. **Check we qualify.** Agrythm must be linked to one of MSG91's partner incubators or investors (the list is on
   msg91.com/startups: for example NSRCEL, AIC-ISB, Kerala Startup Mission, India Accelerator, Wadhwani Foundation,
   91 SpringBoard). If our incubator is on the list, ask them for a short confirmation or referral.
2. **Sign up at msg91.com with a company email** (e.g. name@agrythm.com). Gmail, Yahoo or Outlook addresses are
   refused automatically.
3. **Put the MSG91 badge on the Agrythm website** with the words "Communication Partner" (MSG91 gives the badge).
4. **Apply** on msg91.com/startups (the "Apply Now" button). Choose the **WhatsApp** option for the startup balance.
   Have ready: company name, website, incubator or investor name, what we send (transactional messages to farmers
   after calls), and roughly how many a month (for example 8,000).
5. The credits are for **transactional** messages only (no advertising). Ours are all transactional.

## Part B: Set up WhatsApp in MSG91 (one time)
1. **Complete KYC** in MSG91: company documents (certificate of incorporation, GST or PAN, director's ID).
2. **Meta Business account:** Agrythm needs a Meta (Facebook) Business account. Meta may ask to verify the business
   (same documents). MSG91 guides this when you add WhatsApp.
3. **Choose a phone number for WhatsApp messages.** It must be a number that is **not already on WhatsApp** (a new SIM
   or a landline that can receive a call or SMS for the code). This becomes our sender number.
4. In MSG91, go to **WhatsApp → Add number**, connect the Meta Business account, and verify the number.
5. **Set the display name** to "Agrythm" (Meta checks it matches the business).
6. **Add money or the startup balance.** Prices: ₹500 a month for the number (₹0 for the first 2 months), and
   ₹0.115 per message, plus GST. See the pricing document.

## Part C: Create the 6 message templates
In MSG91, go to **WhatsApp → Templates → Create**. For each template below choose:
**Category: Utility**, **Language: English**, and type the **name** and **text** exactly as written. `{{1}}`, `{{2}}`
and so on are the blanks Agrythm Connect fills in. Meta approves templates, usually within minutes to a day.

| Template name | Sent after | Text |
|---|---|---|
| agrythm_weather_update | a weather call the farmer understood | Hello {{1}}, thank you for speaking with us today. Today's weather for {{2}}: temperature {{3}} to {{4}} degrees Celsius, wind up to {{5}} km/h, chance of rain {{6}} percent, humidity {{7}} percent. Team Agrythm |
| agrythm_weather_missed_call | weather calls nobody answered | Hello {{1}}, we tried to call you today but could not reach you. Today's weather for {{2}}: temperature {{3}} to {{4}} degrees Celsius, wind up to {{5}} km/h, chance of rain {{6}} percent, humidity {{7}} percent. Team Agrythm |
| agrythm_weather_callback | the callback the farmer asked for | Hello {{1}}, thank you for speaking with us at {{8}}. Today's weather for {{2}}: temperature {{3}} to {{4}} degrees Celsius, wind up to {{5}} km/h, chance of rain {{6}} percent, humidity {{7}} percent. Team Agrythm |
| agrythm_weather_callback_missed | a callback nobody answered | Hello {{1}}, we called you back at {{8}} as you asked, but could not reach you. Today's weather for {{2}}: temperature {{3}} to {{4}} degrees Celsius, wind up to {{5}} km/h, chance of rain {{6}} percent, humidity {{7}} percent. Team Agrythm |
| agrythm_visit_acknowledgement | a visit acknowledgement call | Hello {{1}}, {{2}} from Agrythm visited your {{3}} field on {{4}}. Your crop advisory is being prepared and we will send it to you soon. Team Agrythm |
| agrythm_crop_advisory | an advisory call | Hello {{1}}, here is the advisory for your {{2}} crop, approved by {{3}}: {{4}} Please follow it as advised. For any doubt, please contact your agronomist. Team Agrythm |

Template names to copy exactly:
- agrythm_weather_update
- agrythm_weather_missed_call
- agrythm_weather_callback
- agrythm_weather_callback_missed
- agrythm_visit_acknowledgement
- agrythm_crop_advisory

What fills the blanks:
- Weather: {{1}} farmer's name, {{2}} village, {{3}} lowest and {{4}} highest temperature, {{5}} wind, {{6}} rain
  chance, {{7}} humidity, {{8}} the time of the callback.
- Visit: {{1}} name, {{2}} agronomist, {{3}} crop, {{4}} visit date.
- Advisory: {{1}} name, {{2}} crop, {{3}} agronomist who approved it, {{4}} the approved steps in short, e.g.
  "1. Mancozeb 75% WP; 2.5 g per litre of water; spray on the leaves; within 2 days." Only an **approved** advisory is
  ever sent.

When Meta asks for **sample values**, use: Ravi, Halbarga, 21, 32, 14, 30, 65, 5:00 PM (weather); Ravi, Chetan Dabke,
Ginger, 04 Dec 2026 (visit); Ravi, Ginger, Chetan Dabke, "1. Mancozeb 75% WP; 2.5 g per litre of water; spray on the
leaves; within 2 days." (advisory).

## Part D: Switch it on in Agrythm Connect
1. In MSG91, open **API → Auth key** and copy the key. **Never put it in git, chat or email.**
2. Ask the developer to add these settings (on the computer: `gate0/.env`; on the server: Render → Environment):
   ```
   GATE0_WHATSAPP=msg91
   MSG91_AUTHKEY=<the key>
   MSG91_WHATSAPP_NUMBER=91XXXXXXXXXX   (our WhatsApp sender number: 91 and 10 digits)
   GATE0_WHATSAPP_TEST_TO=<one team phone>   (for the first tests: every message goes only to this phone)
   ```
3. **Test:** make a call to a real farmer you added (your own phone). The WhatsApp arrives on the test phone.
   In the dashboard's message log it shows as **whatsapp, sent**.
   If MSG91 refuses it (for example the template is not approved yet), the log says why, and for weather messages
   the email is sent instead.
4. When all 6 templates work, remove `GATE0_WHATSAPP_TEST_TO` so messages go to each farmer's own number.

## Not done yet
- Templates in Hindi, Kannada and Telugu (English for now).
- Read receipts: today "sent" means MSG91 accepted the message, not that the farmer read it.
- SMS for farmers without WhatsApp (needs the DLT registration, ACK-72).
- Please confirm with the client that agreeing to calls also covers WhatsApp messages.

---
For developers: `backend/weathercall/adapters/msg91_whatsapp.py` (MSG91 "Send WhatsApp template" API,
docs.msg91.com/whatsapp/template-bulk), `messages.py` (template texts and values; a test checks they match),
`service.py` (`_send_message`, `send_whatsapp_once`), `visits.py` (`_whatsapp_after`). Tests: `tests/test_whatsapp.py`.
