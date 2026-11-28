import sqlite3
import random
from datetime import date
import os
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes

TOKEN = os.getenv("BOT_TOKEN", "").strip()

db = sqlite3.connect(os.getenv("DB_PATH", "flygift.db"), check_same_thread=False)
db.execute("""
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY,
 points INTEGER DEFAULT 0,
 daily TEXT,
 referred INTEGER DEFAULT 0,
 plays INTEGER DEFAULT 0,
 play_date TEXT
)
""")
db.commit()

def add_user(uid):
    db.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
    db.commit()

def menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🎮 العب واربح", callback_data="play"),
         InlineKeyboardButton("🎁 الهدية اليومية", callback_data="daily")],
        [InlineKeyboardButton("💰 رصيدي", callback_data="balance"),
         InlineKeyboardButton("👥 دعوة الأصدقاء", callback_data="ref")],
        [InlineKeyboardButton("🏆 المتصدرون", callback_data="rank"),
         InlineKeyboardButton("🎁 متجر الجوائز", callback_data="shop")]
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    add_user(user.id)

    if context.args:
        try:
            ref = int(context.args[0])
            if ref != user.id:
                add_user(ref)
                cur = db.execute("UPDATE users SET referred=1 WHERE id=? AND referred=0", (user.id,))
                if cur.rowcount:
                    db.execute("UPDATE users SET points=points+50 WHERE id=?", (ref,))
                    db.commit()
        except ValueError:
            pass

    await update.message.reply_text(
        f"🚀 أهلاً بك في FLY GIFT يا {user.first_name}!\n\n"
        "اجمع النقاط من اللعب والدعوات واستبدلها بطلب الجوائز 🎁",
        reply_markup=menu()
    )

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    add_user(uid)
    today = str(date.today())

    if q.data == "balance":
        points = db.execute("SELECT points FROM users WHERE id=?", (uid,)).fetchone()[0]
        msg = f"💰 رصيدك الحالي: {points} نقطة"

    elif q.data == "daily":
        last = db.execute("SELECT daily FROM users WHERE id=?", (uid,)).fetchone()[0]
        if last == today:
            msg = "⏳ أخذت هديتك اليومية اليوم. ارجع باچر!"
        else:
            db.execute("UPDATE users SET points=points+20,daily=? WHERE id=?", (today, uid))
            db.commit()
            msg = "🎁 مبروك! حصلت على 20 نقطة هدية يومية."

    elif q.data == "play":
        row = db.execute("SELECT plays,play_date FROM users WHERE id=?", (uid,)).fetchone()
        plays = row[0] if row[1] == today else 0
        if plays >= 10:
            msg = "⏳ وصلت الحد اليومي للعب. ارجع باچر!"
        else:
            win = random.randint(1, 10)
            db.execute("UPDATE users SET points=points+5,plays=?,play_date=? WHERE id=?",
                       (plays+1, today, uid))
            db.commit()
            msg = f"🎮 ربحت {win} في اللعبة وحصلت على 5 نقاط! ({plays+1}/10)"

    elif q.data == "ref":
        bot = await context.bot.get_me()
        msg = f"👥 رابط دعوتك:\nhttps://t.me/{bot.username}?start={uid}\n\nكل صديق جديد يسجل من رابطك يمنحك 50 نقطة."

    elif q.data == "rank":
        rows = db.execute("SELECT id,points FROM users ORDER BY points DESC LIMIT 10").fetchall()
        msg = "🏆 أفضل اللاعبين:\n\n" + "\n".join(
            f"{i+1}. اللاعب {r[0]} — {r[1]} نقطة" for i, r in enumerate(rows)
        )

    elif q.data == "shop":
        msg = ("🎁 متجر FLY GIFT\n\n"
               "⭐ Telegram Stars — قريباً\n"
               "🎁 هدايا تيليگرام — قريباً\n\n"
               "طلبات الجوائز الفعلية تحتاج تمويل وتأكيد من إدارة البوت.")

    else:
        msg = "اختيار غير معروف."

    await q.edit_message_text(msg, reply_markup=menu())

def main():
    if not TOKEN:
        print("لم يتم إدخال التوكن.")
        return
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(buttons))
    print("FLY GIFT يعمل الآن...")
    app.run_polling()

if __name__ == "__main__":
    main()

