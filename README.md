# MCQ Telegram Quiz Bot

بوت Telegram يستقبل PDF يحتوي على MCQs وAnswer Key، ثم ينشر الأسئلة في القناة كـ Telegram Quiz Polls.

## Environment Variables

- `BOT_TOKEN`: التوكن الذي يعطيه BotFather.
- `CHANNEL_ID`: مثل `@your_channel_username` أو رقم القناة مثل `-1001234567890`.
- `ADMIN_USER_ID`: رقم Telegram User ID الخاص بك.
- `WEBHOOK_URL`: رابط Render للخدمة، مثل `https://mcq-telegram-bot.onrender.com`.

## التشغيل محليًا

```bash
pip install -r requirements.txt
uvicorn bot:app --host 0.0.0.0 --port 8000
```

## Render

أنشئ Web Service من GitHub، ثم أضف Environment Variables الأربعة.

يجب أن يكون البوت Admin في القناة مع صلاحية نشر الرسائل/الاستفتاءات.

## الاستخدام

1. أرسل `/start` للبوت.
2. أرسل PDF.
3. البوت يستخرج الأسئلة ومفتاح الإجابة.
4. ينشر كل سؤال كـ Quiz Poll في القناة.

`/myid` يعرض Telegram User ID الخاص بالحساب الذي أرسل الأمر.
