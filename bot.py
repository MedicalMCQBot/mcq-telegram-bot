import os
import re
import asyncio
import logging
from pathlib import Path
from typing import List, Dict, Optional

import fitz  # PyMuPDF
from fastapi import FastAPI, Request
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHANNEL_ID = os.environ["CHANNEL_ID"]  # e.g. @my_mcq_channel or -1001234567890
ADMIN_USER_ID = int(os.environ["ADMIN_USER_ID"])
WEBHOOK_URL = os.environ["WEBHOOK_URL"].rstrip("/")
WEBHOOK_PATH = "/telegram/webhook"

app = FastAPI(title="MCQ Telegram Bot")
telegram_app = Application.builder().token(BOT_TOKEN).build()


def is_admin(update: Update) -> bool:
    user = update.effective_user
    return bool(user and user.id == ADMIN_USER_ID)


def extract_pdf_text(pdf_path: str) -> str:
    doc = fitz.open(pdf_path)
    try:
        return "\n".join(page.get_text("text") for page in doc)
    finally:
        doc.close()


def parse_questions(text: str) -> List[Dict]:
    """
    Parses the common format:
      1. Question text...
      A. option
      B. option
      ...
    and an answer key near the end such as:
      1 D
      2 B
      3 B
    """
    # Normalize common PDF artifacts without changing the actual question content.
    text = text.replace("\r", "\n")
    text = re.sub(r"\n[ \t]*دنهم يجان[ \t]*\n", "\n", text, flags=re.I)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    # Detect answer-key lines. Supports "1 D", "14 A.", "29 A".
    answer_key = {}
    for m in re.finditer(r"(?m)^\s*(\d{1,3})\s+([A-E])\.?\s*$", text):
        answer_key[int(m.group(1))] = m.group(2).upper()

    # Find question starts: "1." / "18-" / "27A..." variants.
    starts = list(re.finditer(r"(?m)^\s*(\d{1,3})\s*[\.\-]\s*", text))
    questions = []

    for i, m in enumerate(starts):
        number = int(m.group(1))
        start = m.end()
        end = starts[i + 1].start() if i + 1 < len(starts) else len(text)
        block = text[start:end].strip()

        # Ignore answer-key-only blocks.
        if not block or number in answer_key and re.fullmatch(
            r"(?is)\s*[A-E]\.?\s*", block
        ):
            continue

        # If the block contains the answer key, cut it off.
        key_pos = re.search(r"(?m)^\s*1\s+D\.?\s*$", block)
        if key_pos and number > 1:
            block = block[:key_pos.start()].strip()

        option_matches = list(
            re.finditer(r"(?m)^\s*([A-E])\s*[\.\)]\s*", block)
        )
        if len(option_matches) < 2:
            continue

        question_text = block[: option_matches[0].start()].strip()
        options = {}

        for j, om in enumerate(option_matches):
            letter = om.group(1).upper()
            opt_start = om.end()
            opt_end = option_matches[j + 1].start() if j + 1 < len(option_matches) else len(block)
            value = block[opt_start:opt_end].strip()
            value = re.sub(r"\s+", " ", value)
            if value:
                options[letter] = value

        # Skip malformed question blocks.
        if not question_text or len(options) < 2:
            continue

        questions.append(
            {
                "number": number,
                "question": re.sub(r"\s+", " ", question_text),
                "options": options,
                "answer": answer_key.get(number),
            }
        )

    # Remove duplicate numbers while preserving first occurrence.
    unique = []
    seen = set()
    for q in questions:
        if q["number"] not in seen:
            unique.append(q)
            seen.add(q["number"])

    return unique


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("⛔ هذا البوت مخصص للمشرف.")
        return

    await update.message.reply_text(
        "🤖 جاهز!\n\n"
        "أرسل لي ملف PDF يحتوي على MCQs وAnswer Key، "
        "وسأقرأه وأجهز الأسئلة للنشر كـ Quiz Polls."
    )


async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    await update.message.reply_text(f"🆔 Telegram User ID: {user.id}")


async def handle_pdf(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.message.reply_text("⛔ غير مصرح لك باستخدام البوت.")
        return

    document = update.message.document
    if not document:
        return

    if not document.file_name.lower().endswith(".pdf"):
        await update.message.reply_text("❌ أرسل ملف PDF فقط.")
        return

    status = await update.message.reply_text("📥 استلمت الملف... جاري استخراج الأسئلة.")

    workdir = Path("/tmp/mcq_bot")
    workdir.mkdir(parents=True, exist_ok=True)
    pdf_path = workdir / document.file_name

    try:
        tg_file = await context.bot.get_file(document.file_id)
        await tg_file.download_to_drive(str(pdf_path))

        text = extract_pdf_text(str(pdf_path))
        questions = parse_questions(text)

        if not questions:
            await status.edit_text(
                "❌ لم أستطع استخراج الأسئلة من هذا الـPDF.\n"
                "إذا كان الملف عبارة عن صور ممسوحة Scan، سنضيف OCR في النسخة القادمة."
            )
            return

        missing = [q["number"] for q in questions if not q["answer"]]
        if missing:
            await status.edit_text(
                f"⚠️ تم استخراج {len(questions)} سؤال، لكن لا توجد إجابة واضحة "
                f"لبعض الأسئلة: {missing[:20]}"
            )
            return

        await status.edit_text(
            f"✅ تم استخراج {len(questions)} سؤال.\n"
            f"🚀 سأبدأ نشرها كـ Quiz Polls في القناة..."
        )

        for q in questions:
            letters = sorted(q["options"].keys())
            option_texts = [q["options"][letter] for letter in letters]

            correct_letter = q["answer"]
            if correct_letter not in q["options"]:
                await update.message.reply_text(
                    f"⚠️ السؤال {q['number']}: الإجابة {correct_letter} "
                    "غير موجودة ضمن الخيارات، تم تخطيه."
                )
                continue

            correct_index = letters.index(correct_letter)

            question_title = f"Q{q['number']}. {q['question']}"
            # Telegram quiz question limit is handled conservatively.
            if len(question_title) > 300:
                question_title = question_title[:297] + "..."

            # Telegram poll option/question text has length limits.
            safe_options = []
            for option in option_texts:
                option = option.strip()
                safe_options.append(option[:100])

            await context.bot.send_poll(
                chat_id=CHANNEL_ID,
                question=question_title,
                options=safe_options,
                type="quiz",
                correct_option_id=correct_index,
                is_anonymous=True,
            )

            # Small delay to avoid rapid-fire posting.
            await asyncio.sleep(1.5)

        await update.message.reply_text(
            f"🎉 انتهى النشر!\n"
            f"تمت معالجة {len(questions)} سؤال."
        )

    except Exception as exc:
        logger.exception("PDF processing failed")
        await status.edit_text(f"❌ حدث خطأ أثناء معالجة الملف:\n{exc}")
    finally:
        try:
            pdf_path.unlink(missing_ok=True)
        except Exception:
            pass


telegram_app.add_handler(CommandHandler("start", start))
telegram_app.add_handler(CommandHandler("myid", myid))
telegram_app.add_handler(MessageHandler(filters.Document.PDF, handle_pdf))


@app.get("/")
async def health():
    return {"status": "ok", "service": "MCQ Telegram Bot"}


@app.post(WEBHOOK_PATH)
async def telegram_webhook(request: Request):
    data = await request.json()
    update = Update.de_json(data, telegram_app.bot)
    await telegram_app.process_update(update)
    return {"ok": True}


@app.on_event("startup")
async def startup():
    await telegram_app.initialize()
    await telegram_app.start()
    await telegram_app.bot.set_webhook(f"{WEBHOOK_URL}{WEBHOOK_PATH}")
    logger.info("Webhook set to %s%s", WEBHOOK_URL, WEBHOOK_PATH)


@app.on_event("shutdown")
async def shutdown():
    try:
        await telegram_app.bot.delete_webhook()
    finally:
        await telegram_app.stop()
        await telegram_app.shutdown()
