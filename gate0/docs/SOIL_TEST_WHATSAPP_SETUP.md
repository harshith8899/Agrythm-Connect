# Soil test messages on WhatsApp: how to set it up

The **Pre-onboarding** page is in the Mock Trust AI dashboard. Until the steps below are done, every message is only
**simulated**: the page works, but nobody gets a message.

## What it does
1. Upload an Excel or CSV list, or paste numbers. The page shows who will get a message and who is left out, and why.
2. Each farmer gets a private WhatsApp message: which tests to do, and by when.
3. Farmers who have not sent a report are reminded on day 1, day 3, the day before and the last day, and once after it.
   Messages go out from 9:00 to 19:00 only. A farmer who replies STOP gets no more.
4. A photo or PDF the farmer sends back is saved under his name. Somebody marks it **Good** or **Not usable**.
5. **Download all** gives an Excel list and all the reports.

## Testing with our own phones
We do **not** put a personal number on the WhatsApp system as the sender: it would usually stop working in the normal WhatsApp
app. Instead, **Meta's free test number sends** and **our personal phones receive** (up to 5).

1. Do steps 1, 2 and 6 of `META_WHATSAPP_SETUP.md` (business account, app, access key).
2. In the Meta app, open **WhatsApp, API Setup**. Choose the test number under **From**, copy its **Phone number ID**, and add our
   personal numbers under **To**. Each phone gets a code to confirm.
3. Put the settings in `gate0/.env` and run, in `gate0/backend`: `python -m weathercall.whatsapp_setup`. It checks the settings
   and creates the English templates; run it again to see whether Meta has approved them. `--test` sends a first message.
4. In Render, Environment, add:

| Name | Value |
|---|---|
| `META_WA_TOKEN` | the access key |
| `META_WA_PHONE_NUMBER_ID` | the test number's ID |
| `META_WA_APP_SECRET` | Meta app, App settings, Basic, App secret |
| `META_WA_VERIFY_TOKEN` | any word you choose |
| `PREONBOARDING_WHATSAPP` | `on` |

Leave `GATE0_WHATSAPP` as it is: that one switches on the WhatsApp messages after calls.

5. In the Meta app, **WhatsApp, Configuration, Webhook**: address `https://agrythm-connect.onrender.com/api/whatsapp/webhook`, verify
   token the same word as above. Then subscribe to **messages**.
6. Run the new `gate0/supabase/wake_cron.sql` in Supabase, so the sleeping server wakes up for reminders.

**When the corporate number arrives:** add it (step 3 of `META_WHATSAPP_SETUP.md`), create the templates in its account if it is a
different one, and change `META_WA_PHONE_NUMBER_ID`. Start with 5 to 10 farmers.

## The templates
Category **Utility**. One template has one name and four languages. Copy the text exactly. Hindi, Kannada and Telugu are
**drafts**: a native speaker must read them first, and a change must be made in the code too (`preonboarding.py`).

Sample values: Ravi; pH, EC, organic carbon; 21 Dec 2026.

### agrythm_soil_test_start

**Kannada (kn)**

```text
ನಮಸ್ಕಾರ {{1}}, Agrythm ಭೇಟಿಗೆ ಧನ್ಯವಾದಗಳು. ಮುಂದಿನ ಹೆಜ್ಜೆ ನಿಮ್ಮ ಹೊಲದ ಮಣ್ಣಿನ ಪರೀಕ್ಷೆ. ದಯವಿಟ್ಟು ಈ ಪರೀಕ್ಷೆಗಳನ್ನು ಮಾಡಿಸಿ: {{2}}. ವರದಿಯ ಫೋಟೋ ಅಥವಾ PDF ಅನ್ನು {{3}} ರೊಳಗೆ ಇಲ್ಲೇ WhatsApp ನಲ್ಲಿ ಕಳುಹಿಸಿ. ಸಂದೇಶಗಳನ್ನು ನಿಲ್ಲಿಸಲು STOP ಎಂದು ಕಳುಹಿಸಿ.
```

**Hindi (hi)**

```text
नमस्ते {{1}}, Agrythm से मिलने के लिए धन्यवाद। अगला कदम आपके खेत की मिट्टी की जाँच है। कृपया ये जाँचें करवाएँ: {{2}}। रिपोर्ट की फ़ोटो या PDF {{3}} तक यहीं WhatsApp पर भेजें। संदेश बंद करने के लिए STOP लिखें।
```

**Telugu (te)**

```text
నమస్తే {{1}}, Agrythm ను కలిసినందుకు ధన్యవాదాలు. తదుపరి దశ మీ పొలం మట్టి పరీక్ష. దయచేసి ఈ పరీక్షలు చేయించండి: {{2}}. రిపోర్ట్ ఫోటో లేదా PDF ను {{3}} లోపు ఇక్కడే WhatsApp లో పంపండి. సందేశాలు ఆపడానికి STOP అని పంపండి.
```

**English (en)**

```text
Hello {{1}}, thank you for meeting Agrythm. The next step is a soil test of your field. Please get these tests done: {{2}}. Send us a photo or PDF of the report here on WhatsApp by {{3}}. Reply STOP to get no more messages.
```

### agrythm_soil_test_reminder

**Kannada (kn)**

```text
ನಮಸ್ಕಾರ {{1}}, ಮಣ್ಣಿನ ಪರೀಕ್ಷೆಯ ನೆನಪೋಲೆ. ದಯವಿಟ್ಟು ವರದಿಯ ಫೋಟೋ ಅಥವಾ PDF ಅನ್ನು {{2}} ರೊಳಗೆ ಇಲ್ಲೇ ಕಳುಹಿಸಿ. ಸಂದೇಶಗಳನ್ನು ನಿಲ್ಲಿಸಲು STOP ಎಂದು ಕಳುಹಿಸಿ.
```

**Hindi (hi)**

```text
नमस्ते {{1}}, मिट्टी की जाँच की याद दिला रहे हैं। कृपया रिपोर्ट की फ़ोटो या PDF {{2}} तक यहीं भेजें। संदेश बंद करने के लिए STOP लिखें।
```

**Telugu (te)**

```text
నమస్తే {{1}}, మట్టి పరీక్ష గురించి గుర్తు చేస్తున్నాము. దయచేసి రిపోర్ట్ ఫోటో లేదా PDF ను {{2}} లోపు ఇక్కడే పంపండి. సందేశాలు ఆపడానికి STOP అని పంపండి.
```

**English (en)**

```text
Hello {{1}}, a reminder about your soil test. Please send us a photo or PDF of the report here by {{2}}. Reply STOP to get no more messages.
```

### agrythm_soil_test_overdue

**Kannada (kn)**

```text
ನಮಸ್ಕಾರ {{1}}, ನಿಮ್ಮ ಮಣ್ಣಿನ ಪರೀಕ್ಷೆಯ ವರದಿ ನಮಗೆ ಇನ್ನೂ ಬಂದಿಲ್ಲ. ಕೊನೆಯ ದಿನ {{2}} ಆಗಿತ್ತು. ವರದಿ ಸಿಕ್ಕ ಕೂಡಲೇ ಫೋಟೋ ಅಥವಾ PDF ಅನ್ನು ಇಲ್ಲೇ ಕಳುಹಿಸಿ. ಸಂದೇಶಗಳನ್ನು ನಿಲ್ಲಿಸಲು STOP ಎಂದು ಕಳುಹಿಸಿ.
```

**Hindi (hi)**

```text
नमस्ते {{1}}, आपकी मिट्टी की जाँच की रिपोर्ट हमें अभी नहीं मिली है। इसकी तारीख {{2}} थी। रिपोर्ट मिलते ही उसकी फ़ोटो या PDF यहीं भेजें। संदेश बंद करने के लिए STOP लिखें।
```

**Telugu (te)**

```text
నమస్తే {{1}}, మీ మట్టి పరీక్ష రిపోర్ట్ మాకు ఇంకా అందలేదు. గడువు {{2}}. రిపోర్ట్ రాగానే ఫోటో లేదా PDF ను ఇక్కడే పంపండి. సందేశాలు ఆపడానికి STOP అని పంపండి.
```

**English (en)**

```text
Hello {{1}}, we have not received your soil test report yet. It was due on {{2}}. Please send us a photo or PDF here when you have it. Reply STOP to get no more messages.
```
