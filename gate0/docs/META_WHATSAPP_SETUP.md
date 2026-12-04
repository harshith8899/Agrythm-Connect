# How to set up WhatsApp messages directly with Meta

After a call, Agrythm Connect can send the farmer a **WhatsApp message**. We send it **straight through Meta's
WhatsApp Cloud API** (decided 4 Dec 2026): no company in between, no monthly fee, only Meta's price per message
(about ₹0.115 for our messages, plus GST). The code is ready and switched off until the steps below are done.

**What the farmer gets on WhatsApp:**
- after a **weather call**: today's weather for their village;
- after a **visit acknowledgement call**: "the agronomist visited your field, your advisory is coming";
- after an **advisory call**: the approved advisory steps in writing (product, dose, how and when).
- **Demo (test) farmers never get a message.** Only real farmers do, and only if they agreed to be contacted.

You need: the company documents (certificate of incorporation, GST or PAN, a director's ID), a company email, the
Agrythm website address, a payment card, and **a new phone number that is not on WhatsApp** (a new SIM is easiest).

---

## Step 1: Meta Business account (business portfolio)
1. Go to **business.facebook.com**, log in with a Facebook account of someone from Agrythm, and **create a business
   portfolio** named **Agrythm**, with the company email and website.
2. Open **Settings → Security Center → Business verification** and **start verification** with the company documents.
   It can take a few days. You can do Steps 2 to 5 while it runs.
   (Until the business is verified, Meta lets us message only about 250 different people a day. That is enough to test.)

## Step 2: Create the Meta app
1. Go to **developers.facebook.com**, log in with the same account, then **My Apps → Create app**.
2. Choose the use case for **WhatsApp** (connect with customers through WhatsApp), name it "Agrythm Connect", and
   link it to the **Agrythm** business portfolio.
3. In the app, open **WhatsApp → API Setup**. Meta creates a **WhatsApp Business Account** for us here.

## Step 3: Add our sender number
1. In **WhatsApp → API Setup**, click **Add phone number**.
2. Enter the display name **Agrythm**, category (for example Agriculture), and the new number.
3. Verify the number with the code Meta sends by SMS or call.
4. On the same page, copy the **Phone number ID** (a long number shown under the phone number; it is not the phone
   number itself). The developer needs it.

## Step 4: Payment
1. Open **WhatsApp Manager** (business.facebook.com → WhatsApp accounts) → **Payment settings / Billing**.
2. Add a **payment card**, currency **INR**. Meta charges only for messages delivered (no monthly fee).

## Step 5: Create the 6 message templates
In **WhatsApp Manager → Message templates → Create template**, for each template choose **Category: Utility**,
**Language: English**, and type the **name** and **text** exactly as written. {{1}}, {{2}} and so on are the blanks
Agrythm Connect fills in. Meta usually approves within minutes to a day.

Template names to copy exactly:
- agrythm_weather_update
- agrythm_weather_missed_call
- agrythm_weather_callback
- agrythm_weather_callback_missed
- agrythm_visit_acknowledgement
- agrythm_crop_advisory

The texts (type them exactly):

| Template name | Sent after | Text |
|---|---|---|
| agrythm_weather_update | a weather call the farmer understood | Hello {{1}}, thank you for speaking with us today. Today's weather for {{2}}: temperature {{3}} to {{4}} degrees Celsius, wind up to {{5}} km/h, chance of rain {{6}} percent, humidity {{7}} percent. Team Agrythm |
| agrythm_weather_missed_call | weather calls nobody answered | Hello {{1}}, we tried to call you today but could not reach you. Today's weather for {{2}}: temperature {{3}} to {{4}} degrees Celsius, wind up to {{5}} km/h, chance of rain {{6}} percent, humidity {{7}} percent. Team Agrythm |
| agrythm_weather_callback | the callback the farmer asked for | Hello {{1}}, thank you for speaking with us at {{8}}. Today's weather for {{2}}: temperature {{3}} to {{4}} degrees Celsius, wind up to {{5}} km/h, chance of rain {{6}} percent, humidity {{7}} percent. Team Agrythm |
| agrythm_weather_callback_missed | a callback nobody answered | Hello {{1}}, we called you back at {{8}} as you asked, but could not reach you. Today's weather for {{2}}: temperature {{3}} to {{4}} degrees Celsius, wind up to {{5}} km/h, chance of rain {{6}} percent, humidity {{7}} percent. Team Agrythm |
| agrythm_visit_acknowledgement | a visit acknowledgement call | Hello {{1}}, {{2}} from Agrythm visited your {{3}} field on {{4}}. Your crop advisory is being prepared and we will send it to you soon. Team Agrythm |
| agrythm_crop_advisory | an advisory call | Hello {{1}}, here is the advisory for your {{2}} crop, approved by {{3}}: {{4}} Please follow it as advised. For any doubt, please contact your agronomist. Team Agrythm |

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

If Meta changes a template to **Marketing**, tell the developer: we reword it (marketing costs about 7 times more).

## Step 6: A permanent access key (token)
1. In **business.facebook.com → Settings → Users → System users**, click **Add**: name "agrythm-connect", role **Admin**.
2. **Assign assets** to it: the app "Agrythm Connect" (full control) and the WhatsApp account (full control).
3. Click **Generate token**, choose the app, expiry **Never**, and tick the permissions
   **whatsapp_business_messaging** and **whatsapp_business_management**.
4. Copy the token **once** (Meta shows it only once). **Never put it in git, chat or email.**

## Step 7: Switch it on in Agrythm Connect
1. The developer adds these settings (on the computer: `gate0/.env`; on the server: Render → Environment):
   ```
   GATE0_WHATSAPP=meta
   META_WA_TOKEN=<the token from Step 6>
   META_WA_PHONE_NUMBER_ID=<the Phone number ID from Step 3>
   GATE0_WHATSAPP_TEST_TO=<one team phone>   (first tests: every message goes only to this phone)
   ```
2. **Test:** call a real farmer you added (your own phone): a weather call, a visit call, an advisory call. Each
   WhatsApp arrives on the test phone, and the dashboard's message log shows **whatsapp, sent**. If Meta refuses one
   (for example the template is not approved yet), the log says why, and for weather messages the email goes instead.
3. When all 6 work, remove `GATE0_WHATSAPP_TEST_TO` so messages go to each farmer's own number.

## Good to know
- **Price:** about ₹0.115 per message plus 18% GST, nothing else. 1,000 farmers × 8 messages a month ≈ **₹1,086** a month.
- "Sent" means Meta accepted the message, not that the farmer read it (read receipts need a webhook: later).
- Not done yet: Hindi, Kannada and Telugu templates; SMS for farmers without WhatsApp (ACK-72).
- Please confirm with the client that agreeing to calls also covers WhatsApp messages.
- MSG91 still works as a second option (`GATE0_WHATSAPP=msg91`, see "MSG91_WhatsApp_Setup").

---
For developers: `backend/weathercall/adapters/meta_whatsapp.py` (Graph API `POST /{version}/{phone-number-id}/messages`,
default version v25.0, supported until 29 Jul 2028; `META_WA_API_VERSION` to change), chosen in
`msg91_whatsapp.make_whatsapp`. Optional: `META_WA_LANGUAGE` (default `en`, must match the template language),
`META_WA_TEMPLATES`. Tests: `tests/test_meta_whatsapp.py`.
