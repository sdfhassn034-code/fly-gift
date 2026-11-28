import os
import random
import sqlite3
import logging
from datetime import date
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, ContextTypes
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("flygift")

TOKEN = (
    os.getenv("BOT_TOKEN", "").strip()
    or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    or os.getenv("TOKEN", "").strip()
)
DB_PATH = os.getenv("DB_PATH", "flygift.db")
db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.row_factory = sqlite3.Row


def setup_database():
    # Keep the existing users table and its points/referral history.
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
    db.execute("""
        CREATE TABLE IF NOT EXISTS user_profiles (
            user_id INTEGER PRIMARY KEY,
            first_name TEXT DEFAULT '',
            username TEXT DEFAULT ''
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS quiz_state (
            user_id INTEGER PRIMARY KEY,
            correct_answer INTEGER NOT NULL,
            day TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS user_items (
            user_id INTEGER NOT NULL,
            item_id TEXT NOT NULL,
            purchased_at TEXT NOT NULL,
            PRIMARY KEY (user_id, item_id)
        )
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS shop_items (
            item_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            price INTEGER NOT NULL
        )
    """)
    items = [
        ("title_gold", "👑 لقب ذهبي", "يظهر ضمن مقتنيات حسابك داخل FLY GIFT", 100),
        ("badge_star", "⭐ شارة النجمة", "شارة افتراضية لمجموعتك", 150),
        ("title_legend", "💎 لقب الأسطورة", "لقب افتراضي مميز داخل البوت", 250),
    ]
    db.executemany(
        "INSERT OR IGNORE INTO shop_items(item_id,title,description,price) VALUES(?,?,?,?)",
        items,
    )
    db.commit()


def add_user(user):
    db.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (user.id,))
    db.execute(
        """INSERT INTO user_profiles(user_id, first_name, username)
           VALUES(?,?,?)
           ON CONFLICT(user_id) DO UPDATE SET
           first_name=excluded.first_name, username=excluded.username""",
        (user.id, user.first_name or "لاعب", user.username or ""),
    )
    db.commit()


def main_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎮 تحدّي الذكاء", callback_data="game"),
            InlineKeyboardButton("🎁 الهدية اليومية", callback_data="daily"),
        ],
        [
            InlineKeyboardButton("💰 رصيدي", callback_data="balance"),
            InlineKeyboardButton("👤 ملفي", callback_data="profile"),
        ],
        [
            InlineKeyboardButton("🛍 متجر النقاط", callback_data="shop"),
            InlineKeyboardButton("🎒 مقتنياتي", callback_data="inventory"),
        ],
        [
            InlineKeyboardButton("👥 دعوة الأصدقاء", callback_data="ref"),
            InlineKeyboardButton("🏆 المتصدرون", callback_data="rank"),
        ],
        [InlineKeyboardButton("🏅 مستواي وإنجازاتي", callback_data="achievements")],
        [InlineKeyboardButton("📋 المهام", callback_data="missions")],
    ])


def back_menu():
    return InlineKeyboardMarkup([[InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")]])


def points_of(uid):
    row = db.execute("SELECT points FROM users WHERE id=?", (uid,)).fetchone()
    return int(row["points"]) if row else 0


def level_info(points):
    levels = [
        (0, "🌱 مبتدئ"),
        (100, "🥉 جامع النقاط"),
        (250, "🥈 محترف"),
        (500, "🥇 ذهبي"),
        (1000, "👑 أسطورة"),
    ]
    current_index = 0
    for index, (minimum, title) in enumerate(levels):
        if points >= minimum:
            current_index = index
    minimum, title = levels[current_index]
    if current_index == len(levels) - 1:
        return title, "وصلت أعلى رتبة!", 100
    next_minimum = levels[current_index + 1][0]
    percent = min(100, int((points - minimum) * 100 / (next_minimum - minimum)))
    return title, f"التقدم للرتبة التالية: {points}/{next_minimum} نقطة", percent


def achievement_lines(uid, points):
    achievements = []
    milestones = [
        (50, "🌟 أول 50 نقطة"),
        (100, "💫 جامع 100 نقطة"),
        (250, "💎 محترف 250 نقطة"),
        (500, "👑 ذهبي 500 نقطة"),
        (1000, "🏆 أسطورة 1000 نقطة"),
    ]
    for target, label in milestones:
        achievements.append(("✅ " if points >= target else "🔒 ") + label)
    owned = db.execute(
        "SELECT COUNT(*) AS n FROM user_items WHERE user_id=?", (uid,)
    ).fetchone()["n"]
    achievements.append(("✅ " if owned >= 1 else "🔒 ") + "🎒 أول مقتنى")
    return achievements


async def safe_edit(query, text, keyboard=None):
    try:
        await query.edit_message_text(text, reply_markup=keyboard)
    except BadRequest as exc:
        # Ignore old/unchanged callback message errors; don't crash the bot.
        if "message is not modified" not in str(exc).lower():
            logger.warning("Could not edit callback message: %s", exc)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    add_user(user)

    if context.args:
        try:
            ref_id = int(context.args[0])
            if ref_id != user.id:
                # Create the referrer row without changing their existing points.
                db.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (ref_id,))
                cur = db.execute(
                    "UPDATE users SET referred=1 WHERE id=? AND referred=0",
                    (user.id,),
                )
                if cur.rowcount:
                    db.execute(
                        "UPDATE users SET points=points+50 WHERE id=?",
                        (ref_id,),
                    )
                    db.commit()
        except (ValueError, TypeError):
            pass

    await update.message.reply_text(
        f"✨ أهلاً {user.first_name or 'بك'} في FLY GIFT ✨\n\n"
        "اجمع النقاط بالتحديات والهدية اليومية ودعوة الأصدقاء، "
        "واستبدلها بمقتنيات افتراضية داخل البوت.\n\n"
        f"💰 رصيدك: {points_of(user.id)} نقطة",
        reply_markup=main_menu(),
    )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "أهلاً بك في FLY GIFT!\n"
        "• الهدية اليومية: 20 نقطة كل يوم.\n"
        "• تحدّي الذكاء: حتى 10 محاولات يومياً، و5 نقاط للإجابة الصحيحة.\n"
        "• دعوة صديق جديد: 50 نقطة.\n"
        "• متجر النقاط: مقتنيات افتراضية داخل البوت.\n\n"
        "استخدم /start لفتح القائمة."
    )


async def handle_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    # Answer promptly so Telegram doesn't leave the button spinner running.
    try:
        await query.answer()
    except BadRequest as exc:
        logger.info("Callback answer expired: %s", exc)

    user = query.from_user
    add_user(user)
    uid = user.id
    today = date.today().isoformat()
    action = query.data or ""

    if action == "home":
        await safe_edit(query, "✨ FLY GIFT\nاختار القسم اللي تريده من القائمة:", main_menu())
        return

    if action == "balance":
        await safe_edit(
            query,
            f"💰 رصيدك الحالي\n\n⭐ {points_of(uid)} نقطة",
            back_menu(),
        )
        return

    if action == "achievements":
        points = points_of(uid)
        level, progress_text, percent = level_info(points)
        achievements = achievement_lines(uid, points)
        filled = percent // 10
        bar = "🟪" * filled + "⬛" * (10 - filled)
        msg = (
            "🏅 مستواي وإنجازاتي\n\n"
            f"رتبتك الحالية: {level}\n"
            f"{progress_text}\n"
            f"{bar} {percent}%\n\n"
            "🎖 إنجازاتك:\n" + "\n".join(achievements)
        )
        await safe_edit(query, msg, back_menu())
        return

    if action == "profile":
        profile = db.execute(
            "SELECT first_name, username FROM user_profiles WHERE user_id=?",
            (uid,),
        ).fetchone()
        owned = db.execute(
            "SELECT COUNT(*) AS n FROM user_items WHERE user_id=?", (uid,)
        ).fetchone()["n"]
        username = f"@{profile['username']}" if profile["username"] else "غير محدد"
        await safe_edit(
            query,
            "👤 ملفي الشخصي\n\n"
            f"الاسم: {profile['first_name']}\n"
            f"المعرف: {username}\n"
            f"النقاط: {points_of(uid)} ⭐\n"
            f"الرتبة: {level_info(points_of(uid))[0]}\n"
            f"المقتنيات: {owned} 🎒",
            back_menu(),
        )
        return

    if action == "daily":
        row = db.execute("SELECT daily FROM users WHERE id=?", (uid,)).fetchone()
        if row and row["daily"] == today:
            msg = "⏳ أخذت هديتك اليومية اليوم. ارجع باچر!"
        else:
            db.execute(
                "UPDATE users SET points=points+20, daily=? WHERE id=?",
                (today, uid),
            )
            db.commit()
            msg = "🎁 مبروك! حصلت على 20 نقطة هدية يومية."
        await safe_edit(query, msg + f"\n\n💰 رصيدك: {points_of(uid)} نقطة", back_menu())
        return

    if action == "game":
        row = db.execute(
            "SELECT plays, play_date FROM users WHERE id=?", (uid,)
        ).fetchone()
        plays = int(row["plays"] or 0) if row["play_date"] == today else 0
        if plays >= 10:
            await safe_edit(
                query,
                "⏳ وصلت إلى 10 تحديات اليوم. ارجع باچر لتحديات جديدة!",
                back_menu(),
            )
            return

        a = random.randint(2, 12)
        b = random.randint(2, 12)
        correct = a + b
        choices = {
            correct,
            correct + random.randint(1, 4),
            max(1, correct - random.randint(1, 4)),
        }
        while len(choices) < 3:
            choices.add(correct + random.randint(2, 8))
        choices = list(choices)
        random.shuffle(choices)
        db.execute(
            "UPDATE users SET plays=?, play_date=? WHERE id=?",
            (plays + 1, today, uid),
        )
        db.execute(
            """INSERT INTO quiz_state(user_id,correct_answer,day) VALUES(?,?,?)
               ON CONFLICT(user_id) DO UPDATE SET
               correct_answer=excluded.correct_answer, day=excluded.day""",
            (uid, correct, today),
        )
        db.commit()
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton(str(choice), callback_data=f"answer:{choice}") for choice in choices],
            [InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")],
        ])
        await safe_edit(
            query,
            f"🧠 تحدّي الذكاء\n\nكم يساوي {a} + {b} ؟\n\n"
            f"المحاولة {plays + 1}/10\n⭐ الإجابة الصحيحة = 5 نقاط",
            keyboard,
        )
        return

    if action.startswith("answer:"):
        try:
            chosen = int(action.split(":", 1)[1])
        except ValueError:
            await safe_edit(query, "اختيار غير صالح.", back_menu())
            return
        state = db.execute(
            "SELECT correct_answer,day FROM quiz_state WHERE user_id=?", (uid,)
        ).fetchone()
        if not state or state["day"] != today:
            await safe_edit(query, "انتهى هذا التحدّي. افتح تحدّياً جديداً.", back_menu())
            return
        db.execute("DELETE FROM quiz_state WHERE user_id=?", (uid,))
        if chosen == int(state["correct_answer"]):
            db.execute("UPDATE users SET points=points+5 WHERE id=?", (uid,))
            db.commit()
            msg = "🎉 إجابة صحيحة! حصلت على 5 نقاط."
        else:
            db.commit()
            msg = f"مو صحيح هالمرة. الإجابة الصحيحة هي {state['correct_answer']}."
        await safe_edit(query, msg + f"\n\n💰 رصيدك: {points_of(uid)} نقطة", back_menu())
        return

    if action == "ref":
        bot = await context.bot.get_me()
        link = f"https://t.me/{bot.username}?start={uid}"
        await safe_edit(
            query,
            "👥 رابط دعوتك\n\n"
            f"{link}\n\n"
            "كل صديق جديد يبدأ البوت من رابطك يمنحك 50 نقطة مرة واحدة.",
            back_menu(),
        )
        return

    if action == "rank":
        rows = db.execute(
            """SELECT u.id,u.points,p.first_name
               FROM users u LEFT JOIN user_profiles p ON p.user_id=u.id
               ORDER BY u.points DESC,u.id ASC LIMIT 10"""
        ).fetchall()
        lines = []
        for index, row in enumerate(rows, 1):
            name = row["first_name"] or f"لاعب {row['id']}"
            lines.append(f"{index}. {name} — {row['points']} ⭐")
        msg = "🏆 أفضل 10 لاعبين\n\n" + ("\n".join(lines) if lines else "لا يوجد لاعبون بعد.")
        await safe_edit(query, msg, back_menu())
        return

    if action == "shop":
        rows = db.execute(
            "SELECT item_id,title,description,price FROM shop_items ORDER BY price"
        ).fetchall()
        buttons = [
            [InlineKeyboardButton(
                f"{row['title']} — {row['price']} ⭐",
                callback_data=f"buy:{row['item_id']}",
            )]
            for row in rows
        ]
        buttons.append([InlineKeyboardButton("⬅️ القائمة الرئيسية", callback_data="home")])
        msg = (
            "🛍 متجر FLY GIFT\n\n"
            "اشترِ مقتنيات افتراضية باستخدام نقاطك. "
            "هذه العناصر للزينة داخل البوت ولا تمثل أموالاً أو جوائز نقدية.\n\n"
            + "\n".join(
                f"• {r['title']}: {r['description']} — {r['price']} نقطة"
                for r in rows
            )
        )
        await safe_edit(query, msg, InlineKeyboardMarkup(buttons))
        return

    if action.startswith("buy:"):
        item_id = action.split(":", 1)[1]
        item = db.execute(
            "SELECT item_id,title,price FROM shop_items WHERE item_id=?", (item_id,)
        ).fetchone()
        if not item:
            await safe_edit(query, "هذا العنصر غير موجود.", back_menu())
            return
        already = db.execute(
            "SELECT 1 FROM user_items WHERE user_id=? AND item_id=?",
            (uid, item_id),
        ).fetchone()
        if already:
            await safe_edit(query, "هذا العنصر موجود بمقتنياتك من قبل 🎒", back_menu())
            return
        balance = points_of(uid)
        if balance < int(item["price"]):
            await safe_edit(
                query,
                f"نقاطك ما تكفي لشراء {item['title']}.\n"
                f"السعر: {item['price']} ⭐\nرصيدك: {balance} ⭐",
                back_menu(),
            )
            return
        db.execute("UPDATE users SET points=points-? WHERE id=?", (item["price"], uid))
        db.execute(
            "INSERT INTO user_items(user_id,item_id,purchased_at) VALUES(?,?,?)",
            (uid, item_id, today),
        )
        db.commit()
        await safe_edit(
            query,
            f"🎉 تم شراء {item['title']} بنجاح!\n"
            f"💰 رصيدك المتبقي: {points_of(uid)} نقطة",
            back_menu(),
        )
        return

    if action == "inventory":
        rows = db.execute(
            """SELECT s.title,s.description FROM user_items u
               JOIN shop_items s ON s.item_id=u.item_id
               WHERE u.user_id=? ORDER BY u.purchased_at DESC""",
            (uid,),
        ).fetchall()
        if rows:
            msg = "🎒 مقتنياتي\n\n" + "\n".join(
                f"• {row['title']} — {row['description']}" for row in rows
            )
        else:
            msg = "🎒 ما عندك مقتنيات بعد. زور متجر النقاط حتى تجمع مقتنياتك الأولى!"
        await safe_edit(query, msg, back_menu())
        return

    if action == "missions":
        row = db.execute("SELECT daily FROM users WHERE id=?", (uid,)).fetchone()
        daily_status = "✅ مكتملة" if row and row["daily"] == today else "⬜ غير مكتملة"
        play_row = db.execute(
            "SELECT plays,play_date FROM users WHERE id=?", (uid,)
        ).fetchone()
        plays = int(play_row["plays"] or 0) if play_row["play_date"] == today else 0
        await safe_edit(
            query,
            "📋 مهام اليوم\n\n"
            f"{daily_status} — استلام الهدية اليومية (+20 نقطة)\n"
            f"🎮 {plays}/10 — جرّب تحديات الذكاء\n"
            "👥 — شارك رابط دعوتك مع أصدقائك\n\n"
            "تتجدد الهدية ومحاولات التحدي يومياً.",
            back_menu(),
        )
        return

    await safe_edit(query, "ما فهمت هذا الاختيار. ارجع للقائمة الرئيسية.", back_menu())


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error("Unhandled bot error", exc_info=context.error)


def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN is missing. Set it in the hosting environment variables.")
    setup_database()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CallbackQueryHandler(handle_button))
    app.add_error_handler(error_handler)
    logger.info("FLY GIFT is starting...")
    app.run_polling()


if __name__ == "__main__":
    main()
