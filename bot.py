import os
import json
import random
from datetime import date, timedelta
from aiohttp import web
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, LabeledPrice
from aiogram.enums import ParseMode
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

# Токен и URL из переменных окружения
TOKEN = os.getenv("MUSE_TOKEN")
WEBHOOK_URL = os.getenv("WEBHOOK_URL")

if not TOKEN or not WEBHOOK_URL:
    raise RuntimeError("Задай MUSE_TOKEN и WEBHOOK_URL в переменных окружения!")

bot = Bot(token=TOKEN)
dp = Dispatcher()

# Админ (твой Telegram ID — узнай через /me в боте)
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))  # замени 0 на свой ID

# База пользователей
USERS_FILE = "users.json"
PROMO_FILE = "promo_codes.json"

def load_users():
    if os.path.exists(USERS_FILE):
        with open(USERS_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_users(data):
    with open(USERS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def load_promos():
    if os.path.exists(PROMO_FILE):
        with open(PROMO_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}

def save_promos(data):
    with open(PROMO_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def get_or_create_user(user_id):
    users = load_users()
    uid = str(user_id)
    if uid not in users:
        users[uid] = {
            "plan": "free",
            "ideas_today": 0,
            "last_reset": date.today().isoformat(),
            "promo_activated": None,
            "total_ideas": 0
        }
        save_users(users)
    return users[uid]

def reset_daily_if_needed(user):
    today = date.today().isoformat()
    if user["last_reset"] != today:
        user["ideas_today"] = 0
        user["last_reset"] = today

def is_pro(user):
    if user["plan"] == "pro":
        return True
    if user["promo_activated"]:
        promo_date = date.fromisoformat(user["promo_activated"])
        if date.today() <= promo_date + timedelta(days=7):
            return True
    return False

def can_use_idea(user):
    reset_daily_if_needed(user)
    if is_pro(user):
        return True
    return user["ideas_today"] < 3

def use_idea(user):
    reset_daily_if_needed(user)
    if not is_pro(user):
        user["ideas_today"] += 1
    user["total_ideas"] += 1

# Загружаем идеи
with open("ideas.json", encoding="utf-8") as f:
    IDEAS = json.load(f)

CATS = {"web": "🌐 Веб", "python": "🐍 Python", "bots": "🤖 Боты"}

def format_idea(idea, cat):
    return (
        f"✨ *{idea['title']}*\n"
        f"🧩 `{idea['stack']}`  {idea['diff']}\n\n"
        f"{idea['desc']}\n\n"
        f"#{cat}"
    )

def idea_keyboard(cat, idx):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💾 В избранное", callback_data=f"save:{cat}:{idx}"),
         InlineKeyboardButton(text="🎲 Ещё", callback_data=f"rand:{cat}")],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="menu")]
    ])

def main_menu(user):
    remaining = "∞" if is_pro(user) else f"{3 - user['ideas_today']}/3"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"🎲 Дай идею ({remaining} осталось)", callback_data="rand:all")],
        [InlineKeyboardButton(text="🌐 Веб", callback_data="cat:web"),
         InlineKeyboardButton(text="🐍 Python", callback_data="cat:python"),
         InlineKeyboardButton(text="🤖 Боты", callback_data="cat:bots")],
        [InlineKeyboardButton(text="💡 Идея дня", callback_data="today"),
         InlineKeyboardButton(text="💾 Избранное", callback_data="saved")],
        [InlineKeyboardButton(text="👤 Мой статус", callback_data="status")],
        [InlineKeyboardButton(text="⭐ Купить Pro (99₽/мес)", callback_data="buy_pro")]
    ])

# ---------- команды ----------
@dp.message(Command("start"))
async def cmd_start(msg: types.Message):
    user = get_or_create_user(msg.from_user.id)
    await msg.answer(
        "👋 Привет. Я *Muse* — твоя муза для кода.\n\n"
        "Застрял на идее проекта? Нажми кнопку — получи готовую задумку "
        "с названием, стеком и описанием ✨\n\n"
        "Free: 3 идеи в день\n"
        "Pro: безлимит + детальные ТЗ",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=main_menu(user)
    )

@dp.message(Command("me"))
async def cmd_me(msg: types.Message):
    """Узнать свой Telegram ID (для ADMIN_ID)"""
    await msg.answer(f"Твой ID: `{msg.from_user.id}`", parse_mode=ParseMode.MARKDOWN)

@dp.message(Command("promo"))
async def cmd_promo(msg: types.Message):
    """Активация промокода: /promo CODE123"""
    args = msg.text.split()
    if len(args) < 2:
        return await msg.answer("Использование: `/promo CODE123`", parse_mode=ParseMode.MARKDOWN)
    
    code = args[1].upper()
    promos = load_promos()
    
    if code not in promos:
        return await msg.answer("❌ Промокод не найден")
    
    if promos[code]["used"]:
        return await msg.answer("❌ Промокод уже использован")
    
    user = get_or_create_user(msg.from_user.id)
    user["plan"] = "pro"
    user["promo_activated"] = date.today().isoformat()
    save_users(load_users())  # сохраняем
    
    promos[code]["used"] = True
    promos[code]["used_by"] = msg.from_user.id
    save_promos(promos)
    
    await msg.answer(
        f"✅ Промокод активирован!\n\n"
        f"Тариф: *Pro* на 7 дней\n"
        f"Безлимит идей + детальные ТЗ\n\n"
        f"Действует до: {(date.today() + timedelta(days=7)).strftime('%d.%m.%Y')}",
        parse_mode=ParseMode.MARKDOWN
    )

@dp.message(Command("status"))
async def cmd_status(msg: types.Message):
    user = get_or_create_user(msg.from_user.id)
    reset_daily_if_needed(user)
    
    plan = "⭐ Pro" if is_pro(user) else "🆓 Free"
    remaining = "∞" if is_pro(user) else f"{3 - user['ideas_today']} из 3"
    
    text = f"👤 *Твой статус:*\n\n"
    text += f"Тариф: {plan}\n"
    text += f"Идей сегодня: {remaining}\n"
    text += f"Всего идей получено: {user['total_ideas']}\n"
    
    if user["promo_activated"]:
        expiry = date.fromisoformat(user["promo_activated"]) + timedelta(days=7)
        text += f"\nПромо активен до: {expiry.strftime('%d.%m.%Y')}"
    
    await msg.answer(text, parse_mode=ParseMode.MARKDOWN)

@dp.message(Command("today"))
async def cmd_today(msg: types.Message):
    user = get_or_create_user(msg.from_user.id)
    if not can_use_idea(user):
        return await msg.answer(
            "⚠️ Лимит идей на сегодня исчерпан (3/3).\n\n"
            "Приходи завтра или активируй Pro через /promo",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⭐ Купить Pro", callback_data="buy_pro")]
            ])
        )
    
    all_ideas = [(c, i, id_) for c, lst in IDEAS.items() for i, id_ in enumerate(lst)]
    pick = all_ideas[date.today().toordinal() % len(all_ideas)]
    cat, idx, idea = pick
    
    use_idea(user)
    save_users(load_users())
    
    await msg.answer(
        f"💡 *Идея дня*\n\n" + format_idea(idea, cat),
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=idea_keyboard(cat, idx)
    )

@dp.message(Command("saved"))
async def cmd_saved(msg: types.Message):
    users = load_users()
    uid = str(msg.from_user.id)
    items = users.get(uid, {}).get("saved", [])
    
    if not items:
        return await msg.answer("Пока пусто. Жми 💾 под любой идеей — она появится здесь.")
    
    out = "💾 *Твоё избранное:*\n\n"
    for cat, idx in items:
        out += f"• {IDEAS[cat][idx]['title']} ({CATS[cat]})\n"
    await msg.answer(out, parse_mode=ParseMode.MARKDOWN)

# ---------- кнопки ----------
@dp.callback_query(lambda c: c.data == "menu")
async def cb_menu(cq: types.CallbackQuery):
    user = get_or_create_user(cq.from_user.id)
    await cq.message.edit_text("Выбери, что хочешь 👇", reply_markup=main_menu(user))
    await cq.answer()

@dp.callback_query(lambda c: c.data == "status")
async def cb_status(cq: types.CallbackQuery):
    user = get_or_create_user(cq.from_user.id)
    reset_daily_if_needed(user)
    
    plan = "⭐ Pro" if is_pro(user) else "🆓 Free"
    remaining = "∞" if is_pro(user) else f"{3 - user['ideas_today']} из 3"
    
    text = f"👤 *Твой статус:*\n\n"
    text += f"Тариф: {plan}\n"
    text += f"Идей сегодня: {remaining}\n"
    text += f"Всего идей получено: {user['total_ideas']}\n"
    
    await cq.message.edit_text(text, parse_mode=ParseMode.MARKDOWN,
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                                   [InlineKeyboardButton(text="🏠 Меню", callback_data="menu")]
                               ]))
    await cq.answer()

@dp.callback_query(lambda c: c.data == "buy_pro")
async def cb_buy_pro(cq: types.CallbackQuery):
    """Заглушка под Telegram Stars — пока просто текст"""
    await cq.message.edit_text(
        "⭐ *Pro — 99₽/мес*\n\n"
        "✅ Безлимит идей\n"
        "✅ Детальные ТЗ проектов\n"
        "✅ Приоритетная поддержка\n\n"
        "Оплата через Telegram Stars скоро будет доступна!\n\n"
        "А пока активируй промокод от друга: `/promo CODE`",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🏠 Меню", callback_data="menu")]
        ])
    )
    await cq.answer()

@dp.callback_query(lambda c: c.data.startswith("cat:"))
async def cb_cat(cq: types.CallbackQuery):
    user = get_or_create_user(cq.from_user.id)
    if not can_use_idea(user):
        await cq.answer("Лимит исчерпан", show_alert=True)
        return
    
    cat = cq.data.split(":")[1]
    idx = random.randrange(len(IDEAS[cat]))
    
    use_idea(user)
    save_users(load_users())
    
    await cq.message.edit_text(
        format_idea(IDEAS[cat][idx], cat),
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=idea_keyboard(cat, idx)
    )
    await cq.answer()

@dp.callback_query(lambda c: c.data.startswith("rand:"))
async def cb_rand(cq: types.CallbackQuery):
    user = get_or_create_user(cq.from_user.id)
    if not can_use_idea(user):
        await cq.answer("Лимит исчерпан", show_alert=True)
        return
    
    cat = cq.data.split(":")[1]
    if cat == "all":
        cat = random.choice(list(IDEAS.keys()))
    idx = random.randrange(len(IDEAS[cat]))
    
    use_idea(user)
    save_users(load_users())
    
    await cq.message.edit_text(
        format_idea(IDEAS[cat][idx], cat),
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=idea_keyboard(cat, idx)
    )
    await cq.answer()

@dp.callback_query(lambda c: c.data == "today")
async def cb_today(cq: types.CallbackQuery):
    user = get_or_create_user(cq.from_user.id)
    if not can_use_idea(user):
        await cq.answer("Лимит исчерпан", show_alert=True)
        return
    
    all_ideas = [(c, i, id_) for c, lst in IDEAS.items() for i, id_ in enumerate(lst)]
    cat, idx, idea = all_ideas[date.today().toordinal() % len(all_ideas)]
    
    use_idea(user)
    save_users(load_users())
    
    await cq.message.edit_text(
        f"💡 *Идея дня*\n\n" + format_idea(idea, cat),
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=idea_keyboard(cat, idx)
    )
    await cq.answer()

@dp.callback_query(lambda c: c.data == "saved")
async def cb_saved(cq: types.CallbackQuery):
    users = load_users()
    uid = str(cq.from_user.id)
    items = users.get(uid, {}).get("saved", [])
    
    if not items:
        await cq.answer("Пока пусто — сохрани пару идей 💾", show_alert=True)
        return
    
    out = "💾 *Твоё избранное:*\n\n"
    for cat, idx in items:
        out += f"• {IDEAS[cat][idx]['title']} ({CATS[cat]})\n"
    await cq.message.edit_text(out, parse_mode=ParseMode.MARKDOWN,
                               reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                                   [InlineKeyboardButton(text="🏠 Меню", callback_data="menu")]]))
    await cq.answer()

@dp.callback_query(lambda c: c.data.startswith("save:"))
async def cb_save(cq: types.CallbackQuery):
    _, cat, idx = cq.data.split(":")
    uid = str(cq.from_user.id)
    users = load_users()
    users.setdefault(uid, {"saved": []})
    users[uid].setdefault("saved", [])
    
    pair = [cat, int(idx)]
    if pair in users[uid]["saved"]:
        await cq.answer("Уже в избранном ✅")
        return
    
    users[uid]["saved"].append(pair)
    save_users(users)
    await cq.answer("Сохранено 💾")

# ---------- админ-команды ----------
@dp.message(Command("genpromo"))
async def cmd_genpromo(msg: types.Message):
    """Генерация промокода (только для админа)"""
    if msg.from_user.id != ADMIN_ID:
        return await msg.answer("❌ Только админ")
    
    code = f"MUSE{random.randint(1000, 9999)}"
    promos = load_promos()
    promos[code] = {"used": False, "created": date.today().isoformat(), "used_by": None}
    save_promos(promos)
    
    await msg.answer(f"✅ Промокод создан: `{code}`\n\nДействует 7 дней Pro", parse_mode=ParseMode.MARKDOWN)

@dp.message(Command("users"))
async def cmd_users(msg: types.Message):
    """Список пользователей (только для админа)"""
    if msg.from_user.id != ADMIN_ID:
        return await msg.answer("❌ Только админ")
    
    users = load_users()
    total = len(users)
    pro = sum(1 for u in users.values() if is_pro(u))
    
    text = f"👥 *Пользователи:*\n\n"
    text += f"Всего: {total}\n"
    text += f"Pro: {pro}\n"
    text += f"Free: {total - pro}\n"
    
    await msg.answer(text, parse_mode=ParseMode.MARKDOWN)

@dp.message(Command("stats"))
async def cmd_stats(msg: types.Message):
    """Статистика (только для админа)"""
    if msg.from_user.id != ADMIN_ID:
        return await msg.answer("❌ Только админ")
    
    users = load_users()
    total_ideas = sum(u.get("total_ideas", 0) for u in users.values())
    
    await msg.answer(
        f"📊 *Статистика:*\n\n"
        f"Пользователей: {len(users)}\n"
        f"Всего идей выдано: {total_ideas}",
        parse_mode=ParseMode.MARKDOWN
    )

# ---------- webhook + запуск ----------

async def on_startup(app):
    try:
        await bot.set_webhook(WEBHOOK_URL)
        print(f"✨ Webhook установлен: {WEBHOOK_URL}")
    except Exception as e:
        print(f"❌ Ошибка установки webhook: {e}")
        # Не падаем, продолжаем работу — webhook можно настроить вручную через API

async def on_shutdown(app):
    try:
        await bot.delete_webhook()
        print("🗑️ Webhook удалён")
    except Exception as e:
        print(f"⚠️ Ошибка удаления webhook: {e}")

# Health check для UptimeRobot
async def health_check(request):
    return web.Response(text="OK")

app = web.Application()
app.router.add_get('/', health_check)
app.on_startup.append(on_startup)
app.on_shutdown.append(on_shutdown)

SimpleRequestHandler(dispatcher=dp, bot=bot).register(app, path="/webhook")
setup_application(app, dp, bot=bot)

if __name__ == "__main__":
    web.run_app(app, host="0.0.0.0", port=int(os.getenv("PORT", 8080)))