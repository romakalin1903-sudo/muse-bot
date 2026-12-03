import os
import json
import random
from datetime import date, timedelta

from aiohttp import web
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, LabeledPrice
from aiogram.enums import ParseMode
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

TOKEN = os.getenv("MUSE_TOKEN")
WEBHOOK_URL = os.getenv("WEBHOOK_URL")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

if not TOKEN or not WEBHOOK_URL:
    raise RuntimeError("Set MUSE_TOKEN and WEBHOOK_URL")

PRICE_STARS = 60
SUB_PERIOD = 2592000
FREE_LIMIT = 3

bot = Bot(token=TOKEN)
dp = Dispatcher()

USERS_FILE = "users.json"
PROMO_FILE = "promo_codes.json"

with open("ideas.json", encoding="utf-8") as f:
    IDEAS = json.load(f)

CATS = {"web": "Веб", "python": "Python", "bots": "Боты"}


def load_json(path):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_users():
    return load_json(USERS_FILE)


def save_users(d):
    save_json(USERS_FILE, d)


def load_promos():
    return load_json(PROMO_FILE)


def save_promos(d):
    save_json(PROMO_FILE, d)


def new_user():
    return {
        "plan": "free",
        "ideas_today": 0,
        "last_reset": date.today().isoformat(),
        "total_ideas": 0,
        "saved": [],
        "charges": [],
        "promo_activated": None,
        "pro_until": None,
    }


def get_user(users, uid):
    u = users.setdefault(str(uid), new_user())
    for k, v in new_user().items():
        u.setdefault(k, v)
    return u


def reset_daily(u):
    today = date.today().isoformat()
    if u.get("last_reset") != today:
        u["ideas_today"] = 0
        u["last_reset"] = today


def is_pro(u):
    if u.get("pro_until"):
        if date.today() <= date.fromisoformat(u["pro_until"]):
            return True
    if u.get("promo_activated"):
        if date.today() <= date.fromisoformat(u["promo_activated"]) + timedelta(days=7):
            return True
    return False


def grant_pro(users, uid, days=30, charge_id=None):
    u = get_user(users, uid)
    if charge_id:
        if charge_id in u["charges"]:
            return False
        u["charges"].append(charge_id)
    base = date.today()
    if u.get("pro_until"):
        cur = date.fromisoformat(u["pro_until"])
        if cur > base:
            base = cur
    u["plan"] = "pro"
    u["pro_until"] = (base + timedelta(days=days)).isoformat()
    return True


def can_use(u):
    reset_daily(u)
    return True if is_pro(u) else u["ideas_today"] < FREE_LIMIT


def use_idea(u):
    reset_daily(u)
    if not is_pro(u):
        u["ideas_today"] += 1
    u["total_ideas"] += 1


def fmt_idea(idea, cat):
    return (f"✨ *{idea['title']}*\n"
            f"🧩 `{idea['stack']}`  {idea['diff']}\n\n"
            f"{idea['desc']}\n\n#{cat}")


def idea_kb(cat, idx):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💾 В избранное", callback_data=f"save:{cat}:{idx}"),
         InlineKeyboardButton(text="🎲 Ещё", callback_data=f"rand:{cat}")],
        [InlineKeyboardButton(text="🏠 Меню", callback_data="menu")]])


def menu_kb(u):
    reset_daily(u)
    left = "∞" if is_pro(u) else f"{FREE_LIMIT - u['ideas_today']}/{FREE_LIMIT}"
    rows = [
        [InlineKeyboardButton(text=f"🎲 Дай идею ({left})", callback_data="rand:all")],
        [InlineKeyboardButton(text="🌐 Веб", callback_data="cat:web"),
         InlineKeyboardButton(text="🐍 Python", callback_data="cat:python"),
         InlineKeyboardButton(text="🤖 Боты", callback_data="cat:bots")],
        [InlineKeyboardButton(text="💡 Идея дня", callback_data="today"),
         InlineKeyboardButton(text="💾 Избранное", callback_data="saved")],
        [InlineKeyboardButton(text="👤 Мой статус", callback_data="status")],
    ]
    if not is_pro(u):
        rows.append([InlineKeyboardButton(text=f"⭐ Pro — {PRICE_STARS} звёзд / 30 дней", callback_data="buy_pro")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def status_text(u):
    reset_daily(u)
    plan = "⭐ Pro" if is_pro(u) else "🆓 Free"
    left = "∞" if is_pro(u) else f"{FREE_LIMIT - u['ideas_today']} из {FREE_LIMIT}"
    t = f"👤 *Твой статус*\n\nТариф: {plan}\nИдей сегодня: {left}\nВсего получено: {u['total_ideas']}\n"
    if u.get("pro_until"):
        t += f"\nПодписка до: {date.fromisoformat(u['pro_until']).strftime('%d.%m.%Y')}"
    if u.get("promo_activated"):
        exp = date.fromisoformat(u["promo_activated"]) + timedelta(days=7)
        t += f"\nПромо до: {exp.strftime('%d.%m.%Y')}"
    return t


def pick_today():
    allx = [(c, i, x) for c, lst in IDEAS.items() for i, x in enumerate(lst)]
    return allx[date.today().toordinal() % len(allx)]


def give(users, uid, cat=None):
    u = get_user(users, uid)
    if not can_use(u):
        return None
    if cat is None or cat == "all":
        cat = random.choice(list(IDEAS.keys()))
    idx = random.randrange(len(IDEAS[cat]))
    use_idea(u)
    save_users(users)
    return cat, idx, IDEAS[cat][idx]


@dp.message(Command("start"))
async def cmd_start(m: types.Message):
    users = load_users()
    u = get_user(users, m.from_user.id)
    save_users(users)
    await m.answer(
        "👋 Привет! Я *Muse* — генератор идей для проектов.\n\n"
        f"Free: {FREE_LIMIT} идеи в день\n"
        f"Pro: безлимит за {PRICE_STARS} звёзд / 30 дней\n\n"
        "Жми кнопку ниже 👇",
        parse_mode=ParseMode.MARKDOWN, reply_markup=menu_kb(u))


@dp.message(Command("me"))
async def cmd_me(m: types.Message):
    await m.answer(f"Твой ID: `{m.from_user.id}`", parse_mode=ParseMode.MARKDOWN)


@dp.message(Command("status"))
async def cmd_status(m: types.Message):
    users = load_users()
    u = get_user(users, m.from_user.id)
    save_users(users)
    await m.answer(status_text(u), parse_mode=ParseMode.MARKDOWN, reply_markup=menu_kb(u))


@dp.message(Command("promo"))
async def cmd_promo(m: types.Message):
    args = m.text.split()
    if len(args) < 2:
        return await m.answer("Формат: `/promo КОД`", parse_mode=ParseMode.MARKDOWN)
    code = args[1].strip().upper()
    promos = load_promos()
    if code not in promos:
        return await m.answer("❌ Промокод не найден")
    if promos[code].get("used"):
        return await m.answer("❌ Промокод уже использован")

    users = load_users()
    u = get_user(users, m.from_user.id)
    u["plan"] = "pro"
    u["promo_activated"] = date.today().isoformat()
    save_users(users)

    promos[code]["used"] = True
    promos[code]["used_by"] = m.from_user.id
    save_promos(promos)

    exp = (date.today() + timedelta(days=7)).strftime("%d.%m.%Y")
    await m.answer(f"✅ Промокод активирован!\n\n⭐ Pro на 7 дней, до *{exp}*",
                   parse_mode=ParseMode.MARKDOWN, reply_markup=menu_kb(u))


@dp.message(Command("today"))
async def cmd_today(m: types.Message):
    users = load_users()
    u = get_user(users, m.from_user.id)
    if not can_use(u):
        save_users(users)
        return await m.answer("⚠️ Лимит на сегодня исчерпан. Приходи завтра или открой Pro.",
                              reply_markup=menu_kb(u))
    cat, idx, idea = pick_today()
    use_idea(u)
    save_users(users)
    await m.answer("💡 *Идея дня*\n\n" + fmt_idea(idea, cat),
                   parse_mode=ParseMode.MARKDOWN, reply_markup=idea_kb(cat, idx))


@dp.message(Command("saved"))
async def cmd_saved(m: types.Message):
    users = load_users()
    u = get_user(users, m.from_user.id)
    items = u.get("saved", [])
    if not items:
        return await m.answer("Пока пусто. Жми 💾 под любой идеей.")
    out = "💾 *Избранное:*\n\n"
    for cat, idx in items:
        try:
            out += f"• {IDEAS[cat][idx]['title']} ({CATS[cat]})\n"
        except (KeyError, IndexError):
            continue
    await m.answer(out, parse_mode=ParseMode.MARKDOWN)


@dp.callback_query(F.data == "menu")
async def cb_menu(c: types.CallbackQuery):
    users = load_users()
    u = get_user(users, c.from_user.id)
    save_users(users)
    await c.message.edit_text("Выбирай 👇", reply_markup=menu_kb(u))
    await c.answer()


@dp.callback_query(F.data == "status")
async def cb_status(c: types.CallbackQuery):
    users = load_users()
    u = get_user(users, c.from_user.id)
    save_users(users)
    await c.message.edit_text(status_text(u), parse_mode=ParseMode.MARKDOWN, reply_markup=menu_kb(u))
    await c.answer()


@dp.callback_query(F.data.startswith("cat:"))
async def cb_cat(c: types.CallbackQuery):
    users = load_users()
    res = give(users, c.from_user.id, c.data.split(":")[1])
    if res is None:
        return await c.answer("Лимит исчерпан. Открой Pro или приходи завтра.", show_alert=True)
    cat, idx, idea = res
    await c.message.edit_text(fmt_idea(idea, cat), parse_mode=ParseMode.MARKDOWN,
                              reply_markup=idea_kb(cat, idx))
    await c.answer()


@dp.callback_query(F.data.startswith("rand:"))
async def cb_rand(c: types.CallbackQuery):
    users = load_users()
    res = give(users, c.from_user.id, c.data.split(":")[1])
    if res is None:
        return await c.answer("Лимит исчерпан. Открой Pro или приходи завтра.", show_alert=True)
    cat, idx, idea = res
    await c.message.edit_text(fmt_idea(idea, cat), parse_mode=ParseMode.MARKDOWN,
                              reply_markup=idea_kb(cat, idx))
    await c.answer()


@dp.callback_query(F.data == "today")
async def cb_today(c: types.CallbackQuery):
    users = load_users()
    u = get_user(users, c.from_user.id)
    if not can_use(u):
        save_users(users)
        return await c.answer("Лимит исчерпан. Открой Pro или приходи завтра.", show_alert=True)
    cat, idx, idea = pick_today()
    use_idea(u)
    save_users(users)
    await c.message.edit_text("💡 *Идея дня*\n\n" + fmt_idea(idea, cat),
                              parse_mode=ParseMode.MARKDOWN, reply_markup=idea_kb(cat, idx))
    await c.answer()


@dp.callback_query(F.data == "saved")
async def cb_saved(c: types.CallbackQuery):
    users = load_users()
    u = get_user(users, c.from_user.id)
    items = u.get("saved", [])
    if not items:
        return await c.answer("Пусто — сохрани пару идей 💾", show_alert=True)
    out = "💾 *Избранное:*\n\n"
    for cat, idx in items:
        try:
            out += f"• {IDEAS[cat][idx]['title']} ({CATS[cat]})\n"
        except (KeyError, IndexError):
            continue
    await c.message.edit_text(out, parse_mode=ParseMode.MARKDOWN,
                              reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                                  [InlineKeyboardButton(text="🏠 Меню", callback_data="menu")]]))
    await c.answer()


@dp.callback_query(F.data.startswith("save:"))
async def cb_save(c: types.CallbackQuery):
    _, cat, idx = c.data.split(":")
    users = load_users()
    u = get_user(users, c.from_user.id)
    pair = [cat, int(idx)]
    if pair in u["saved"]:
        return await c.answer("Уже в избранном ✅")
    u["saved"].append(pair)
    save_users(users)
    await c.answer("Сохранено 💾")


@dp.callback_query(F.data == "buy_pro")
async def cb_buy_pro(c: types.CallbackQuery):
    try:
        link = await bot.create_invoice_link(
            title="Muse Pro — 30 дней",
            description="Безлимит идей. Автопродление каждые 30 дней, отмена в любой момент.",
            payload=f"pro:{c.from_user.id}",
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label="Muse Pro", amount=PRICE_STARS)],
            subscription_period=SUB_PERIOD,
        )
    except Exception as e:
        print(f"invoice error: {e}")
        return await c.answer("Не удалось создать счёт, попробуй позже", show_alert=True)

    await c.message.answer(
        f"⭐ *Muse Pro — {PRICE_STARS} звёзд / 30 дней*\n\n"
        "✅ Безлимит идей\n"
        "✅ Все категории\n\n"
        "Продлевается автоматически каждые 30 дней.\n"
        "Отмена: настройки Telegram → Звёзды → Подписки.\n"
        "Вопросы по оплате: /paysupport",
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"⭐ Оплатить {PRICE_STARS} XTR", url=link)],
            [InlineKeyboardButton(text="🏠 Меню", callback_data="menu")]]))
    await c.answer()


@dp.pre_checkout_query()
async def pre_checkout(q: types.PreCheckoutQuery):
    ok = (q.currency == "XTR"
          and q.total_amount == PRICE_STARS
          and q.invoice_payload == f"pro:{q.from_user.id}")
    await q.answer(ok=ok,
                   error_message=None if ok else "Счёт устарел. Нажми Pro в меню заново.")


@dp.message(F.successful_payment)
async def paid(m: types.Message):
    sp = m.successful_payment
    users = load_users()
    added = grant_pro(users, m.from_user.id, days=30,
                      charge_id=sp.telegram_payment_charge_id)
    save_users(users)
    if not added:
        return
    u = users[str(m.from_user.id)]
    until = date.fromisoformat(u["pro_until"]).strftime("%d.%m.%Y")
    head = "🔄 Подписка продлена!" if getattr(sp, "is_recurring", False) else "🎉 Оплата прошла!"
    await m.answer(
        f"{head}\n\n⭐ Pro активен до *{until}*\n"
        f"Списано: {sp.total_amount} звёзд\n\n"
        f"ID платежа для возврата:\n`{sp.telegram_payment_charge_id}`",
        parse_mode=ParseMode.MARKDOWN, reply_markup=menu_kb(u))


@dp.message(Command("paysupport"))
async def cmd_paysupport(m: types.Message):
    await m.answer("💬 *Поддержка по оплате*\n\n"
                   "Вернуть звёзды за последний платёж: /refund\n"
                   "Возврат доступен в течение 7 дней после оплаты.",
                   parse_mode=ParseMode.MARKDOWN)


@dp.message(Command("refund"))
async def cmd_refund(m: types.Message):
    users = load_users()
    u = get_user(users, m.from_user.id)
    if not u["charges"]:
        return await m.answer("У тебя нет платежей для возврата.")
    charge_id = u["charges"][-1]
    try:
        await bot.refund_star_payment(user_id=m.from_user.id,
                                      telegram_payment_charge_id=charge_id)
    except Exception as e:
        return await m.answer(f"Не удалось вернуть платёж: {e}\nНапиши в /paysupport")
    u["charges"].pop()
    u["pro_until"] = date.today().isoformat()
    save_users(users)
    await m.answer("✅ Звёзды возвращены на твой счёт. Pro отключён.")


@dp.message(Command("genpromo"))
async def cmd_genpromo(m: types.Message):
    if m.from_user.id != ADMIN_ID:
        return await m.answer("Только для админа")
    promos = load_promos()
    while True:
        code = f"MUSE{random.randint(1000, 9999)}"
        if code not in promos:
            break
    promos[code] = {"used": False, "created": date.today().isoformat(), "used_by": None}
    save_promos(promos)
    await m.answer(f"✅ Промокод: `{code}`\n\nДаёт 7 дней Pro, одноразовый.",
                   parse_mode=ParseMode.MARKDOWN)


@dp.message(Command("users"))
async def cmd_users(m: types.Message):
    if m.from_user.id != ADMIN_ID:
        return await m.answer("Только для админа")
    users = load_users()
    pro = sum(1 for u in users.values() if is_pro(u))
    paid_n = sum(1 for u in users.values() if u.get("charges"))
    await m.answer(f"👥 Всего: {len(users)}\n⭐ Pro: {pro}\n💳 Платящих: {paid_n}")


@dp.message(Command("stats"))
async def cmd_stats(m: types.Message):
    if m.from_user.id != ADMIN_ID:
        return await m.answer("Только для админа")
    users = load_users()
    total = sum(u.get("total_ideas", 0) for u in users.values())
    stars = sum(len(u.get("charges", [])) for u in users.values()) * PRICE_STARS
    await m.answer(f"📊 Пользователей: {len(users)}\n"
                   f"Идей выдано: {total}\n⭐ Звёзд заработано: {stars}")

<<<<<<< HEAD

@dp.message()
async def fallback(m: types.Message):
    users = load_users()
    u = get_user(users, m.from_user.id)
    save_users(users)
    await m.answer("Не понял 🤔 Держи меню 👇", reply_markup=menu_kb(u))


async def health(request):
    return web.Response(text="OK")
=======
# ---------- webhook + запуск ----------
async def on_startup(app):
    try:
        await bot.set_webhook(WEBHOOK_URL)
        print(f"✨ Webhook установлен: {WEBHOOK_URL}")
    except Exception as e:
        print(f"❌ Ошибка установки webhook: {e}")

async def on_shutdown(app):
    # НЕ удаляем webhook — иначе после каждого рестарта Render бот глохнет
    print("🛑 Сервис останавливается, webhook оставляем на месте")
>>>>>>> 55c6412a9192366d1226cf0ba6543a6894a749b1


async def on_startup(app):
    try:
        await bot.set_webhook(WEBHOOK_URL)
        print(f"Webhook set: {WEBHOOK_URL}")
    except Exception as e:
        print(f"Webhook error: {e}")


async def on_shutdown(app):
    print("Stopping, webhook kept in place")


app = web.Application()
<<<<<<< HEAD
app.router.add_get("/", health)
=======
>>>>>>> 55c6412a9192366d1226cf0ba6543a6894a749b1
app.on_startup.append(on_startup)
app.on_shutdown.append(on_shutdown)
SimpleRequestHandler(dispatcher=dp, bot=bot).register(app, path="/webhook")
setup_application(app, dp, bot=bot)

if __name__ == "__main__":
    web.run_app(app, host="0.0.0.0", port=int(os.getenv("PORT", 8080)))