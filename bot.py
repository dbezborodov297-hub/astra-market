BOT_TOKEN = "9170337350:AAFT6BJkzPIyWXX-08hdvokFvTmAs0JMrc8"
ADMIN_IDS = [8907438590]

import asyncio
import json
import logging
import os
import random
import subprocess
import time
import uuid
from datetime import datetime

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton
)

DATA_FILE = "data.json"
ON_GITHUB = os.getenv("ДЕЙСТВИЯ НА GITHUB", "false").lower() == "true"

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("darkgram")

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher(storage=MemoryStorage())
router = Router()
dp.include_router(router)

# ============================================================
#  FSM СОСТОЯНИЯ (объявлены ДО хендлеров!)
# ============================================================
class PhoneStates(StatesGroup):
    waiting_sell_price = State()

# ============================================================
#  ХРАНИЛИЩЕ
# ============================================================
DEFAULT_DATA = {
    "users": {},
    "phones": {},
    "phone_market": {},
    "phone_cooldown": {},
    "phone_inventory": {},
    "cases": {},
    "case_cooldown": {},
}

def load_data() -> dict:
    if not os.path.exists(DATA_FILE):
        d = json.loads(json.dumps(DEFAULT_DATA))
        save_data(d)
        return d
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = json.loads(json.dumps(DEFAULT_DATA))
    for k, v in DEFAULT_DATA.items():
        d.setdefault(k, v)
    return d

def git_push_data():
    if not ON_GITHUB:
        return
    try:
        subprocess.run(["git", "config", "user.email", "bot@github.actions"], check=False)
        subprocess.run(["git", "config", "user.name", "astra-bot"], check=False)
        subprocess.run(["git", "add", DATA_FILE], check=False)
        subprocess.run(["git", "commit", "-m", "update data.json"], check=False)
        subprocess.run(["git", "push"], check=False)
    except Exception as e:
        log.warning(f"git push failed: {e}")

def save_data(d: dict):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    git_push_data()

DATA = load_data()

def get_user(uid: int) -> dict:
    uid = str(uid)
    if uid not in DATA["users"]:
        DATA["users"][uid] = {
            "username": "", "level": 1, "turnover": 0.0,
            "balance": 50.0, "last_bonus": 0,
            "phone_total": 0.0
        }
        save_data(DATA)
    return DATA["users"][uid]

def update_user(uid: int, **kwargs):
    u = get_user(uid)
    u.update(kwargs)
    save_data(DATA)

def q(text: str) -> str:
    return f"<blockquote>{text}</blockquote>"

def mention(uid: int, username: str = None) -> str:
    if username:
        return f"@{username}"
    return f"<a href='tg://user?id={uid}'>игрок</a>"

# ============================================================
#  ГЕНЕРАЦИЯ НОМЕРОВ
# ============================================================
RARITY_TABLE = {
    "обычный":  {"chance": 0.55, "min": 1,   "max": 20},
    "красивый": {"chance": 0.25, "min": 20,  "max": 100},
    "VIP":      {"chance": 0.12, "min": 100, "max": 400},
    "золотой":  {"chance": 0.06, "min": 400, "max": 1200},
    "элитный":  {"chance": 0.02, "min": 1200,"max": 5000},
}

def generate_phone_number():
    r = random.random()
    acc = 0
    rarity = "обычный"
    for name, info in RARITY_TABLE.items():
        acc += info["chance"]
        if r <= acc:
            rarity = name
            break
    prefix = random.choice(["+7", "+1", "+44", "+49", "+33"])
    digits = "".join(str(random.randint(0, 9)) for _ in range(10))
    number = f"{prefix} {digits[:3]}-{digits[3:6]}-{digits[6:]}"
    price = round(random.uniform(RARITY_TABLE[rarity]["min"],
                                 RARITY_TABLE[rarity]["max"]), 2)
    return number, rarity, price

PHONE_COOLDOWN = 300

# ============================================================
#  КЕЙСЫ
# ============================================================
DEFAULT_CASES = {
    "case_1": {
        "name": "Кейс №1 — Старт",
        "price": 5.0,
        "items": [
            {"type": "phone", "rarity": "обычный",  "chance": 60},
            {"type": "balance", "value": 3,         "chance": 25},
            {"type": "phone", "rarity": "красивый", "chance": 15},
        ]
    },
    "case_2": {
        "name": "Кейс №2 — Бронза",
        "price": 6.0,
        "items": [
            {"type": "phone", "rarity": "обычный",  "chance": 45},
            {"type": "balance", "value": 5,         "chance": 30},
            {"type": "phone", "rarity": "красивый", "chance": 25},
        ]
    },
    "case_3": {
        "name": "Кейс №3 — Серебро",
        "price": 7.0,
        "items": [
            {"type": "phone", "rarity": "красивый", "chance": 50},
            {"type": "balance", "value": 8,         "chance": 25},
            {"type": "phone", "rarity": "VIP",      "chance": 25},
        ]
    },
    "case_4": {
        "name": "Кейс №4 — Золото",
        "price": 8.0,
        "items": [
            {"type": "phone", "rarity": "красивый", "chance": 35},
            {"type": "balance", "value": 12,        "chance": 30},
            {"type": "phone", "rarity": "VIP",      "chance": 25},
            {"type": "phone", "rarity": "золотой",  "chance": 10},
        ]
    },
    "case_5": {
        "name": "Кейс №5 — Элита",
        "price": 10.0,
        "items": [
            {"type": "phone", "rarity": "VIP",      "chance": 40},
            {"type": "balance", "value": 20,        "chance": 30},
            {"type": "phone", "rarity": "золотой",  "chance": 20},
            {"type": "phone", "rarity": "элитный",  "chance": 10},
        ]
    },
}

def ensure_default_cases():
    if not DATA.get("cases"):
        DATA["cases"] = json.loads(json.dumps(DEFAULT_CASES))
        save_data(DATA)

# ============================================================
#  КЛАВИАТУРА
# ============================================================
main_kb = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="/phone"), KeyboardButton(text="/numbers")],
        [KeyboardButton(text="/number_market"), KeyboardButton(text="/number_top")],
        [KeyboardButton(text="/cases"), KeyboardButton(text="/top")],
        [KeyboardButton(text="/bonus"), KeyboardButton(text="/play")],
        [KeyboardButton(text="/help")],
    ],
    resize_keyboard=True,
)

# ============================================================
#  СТАРТ / HELP / PLAY
# ============================================================
@router.message(CommandStart())
async def cmd_start(m: Message):
    ensure_default_cases()
    get_user(m.from_user.id)
    update_user(m.from_user.id, username=m.from_user.username or str(m.from_user.id))
    u = get_user(m.from_user.id)
    welcome = (
        "👋 <b>Добро пожаловать в Darkgram — Оценка номеров!</b>\n"
        + q(f"👤 Игрок: <b>{u.get('username') or 'user'}</b>\n"
            f"⭐ Баланс: <b>{u.get('balance', 50):.1f}©</b>\n"
            f"📱 Номеров: {len(DATA['phone_inventory'].get(str(m.from_user.id), []))}") + "\n"
        "📱 <b>Что доступно:</b>\n"
        + q("• /phone — сгенерировать номер (раз в 5 мин)\n"
            "• /numbers — инвентарь номеров\n"
            "• /number_market — маркет номеров\n"
            "• /number_top — топ по номерам\n"
            "• /cases — 5 кейсов с номерами (от 5© до 10©)\n"
            "• /top — топ по обороту\n"
            "• /bonus — бонус +10© раз в 24ч") + "\n"
        "Подробнее: <b>/help</b>"
    )
    await m.answer(welcome, reply_markup=main_kb)

@router.message(Command("play"))
async def cmd_play(m: Message):
    u = get_user(m.from_user.id)
    inv = DATA["phone_inventory"].get(str(m.from_user.id), [])
    await m.answer(
        "🎮 <b>DARKGRAM</b>\n" + q(
            f"👤 <b>{u.get('username') or 'user'}</b>\n"
            f"⭐ Баланс: <b>{u.get('balance', 0):.1f}©</b>\n"
            f"📈 Оборот: {u.get('turnover', 0):.1f}©\n"
            f"📱 Номеров: {len(inv)}"
        ),
        reply_markup=main_kb
    )

@router.message(Command("help", "хелп"))
async def cmd_help(m: Message):
    text = "🆘 <b>Помощь</b>\n" + q(
        "📱 /phone — сгенерировать номер телефона (раз в 5 мин)\n"
        "🎒 /numbers — твой инвентарь номеров\n"
        "🛒 /number_market — купить/продать номер\n"
        "🏆 /number_top — топ по стоимости номеров\n"
        "🎁 /cases — кейсы номеров (5©–10©)\n"
        "🏆 /top — топ игроков по обороту\n"
        "💰 /bonus — бонус +10© раз в 24ч"
    )
    await m.answer(text)

# ============================================================
#  БОНУС / ТОП
# ============================================================
@router.message(Command("bonus"))
async def cmd_bonus(m: Message):
    u = get_user(m.from_user.id)
    if time.time() - u.get("last_bonus", 0) < 24 * 3600:
        left = int(24 * 3600 - (time.time() - u.get("last_bonus", 0)))
        await m.answer(q(f"⏳ Бонус ещё не готов. Подожди {left} сек."))
        return
    update_user(m.from_user.id, balance=u["balance"] + 10.0, last_bonus=int(time.time()))
    await m.answer(q("🎁 Ты получил бонус: <b>+10©</b>"))

@router.message(Command("top"))
async def cmd_top(m: Message):
    users = list(DATA["users"].items())
    users.sort(key=lambda x: x[1].get("turnover", 0), reverse=True)
    lines = []
    for i, (uid, u) in enumerate(users[:10], 1):
        name = u.get("username") or f"user_{uid}"
        lines.append(f"{i}. <b>{name}</b> — {u.get('turnover', 0):.1f}©")
    await m.answer("🏆 <b>Топ игроков по обороту</b>\n" + q("\n".join(lines) if lines else "Пока пусто."))

# ============================================================
#  НОМЕРА
# ============================================================
@router.message(Command("phone"))
async def cmd_phone(m: Message):
    uid = m.from_user.id
    last = DATA["phone_cooldown"].get(str(uid), 0)
    left = PHONE_COOLDOWN - (time.time() - last)
    if left > 0:
        await m.answer(q(f"⏳ Подожди {int(left)} сек, чтобы сгенерировать новый номер."))
        return
    number, rarity, price = generate_phone_number()
    pid = "ph_" + uuid.uuid4().hex[:8]
    DATA["phones"][pid] = {
        "number": number, "owner": uid, "rarity": rarity,
        "price": price, "in_market": False, "initial_price": price,
    }
    DATA["phone_inventory"].setdefault(str(uid), []).append(pid)
    DATA["phone_cooldown"][str(uid)] = int(time.time())
    save_data(DATA)
    await m.answer(
        "📱 <b>Новый номер сгенерирован!</b>\n" + q(
            f"Номер: <b>{number}</b>\n"
            f"Редкость: <b>{rarity}</b>\n"
            f"Оценка: <b>{price:.2f}©</b>\n"
            f"🆔 <code>{pid}</code>\n\n"
            "Выстави в маркет через /numbers"
        )
    )

@router.message(Command("numbers"))
async def cmd_numbers(m: Message):
    uid = str(m.from_user.id)
    inv = DATA["phone_inventory"].get(uid, [])
    if not inv:
        await m.answer(q("📱 У тебя пока нет номеров. Жми /phone!"))
        return
    lines = []
    kb_rows = []
    for pid in inv:
        p = DATA["phones"].get(pid)
        if not p:
            continue
        lines.append(
            f"📱 <b>{p['number']}</b> ({p['rarity']})\n"
            f"   💰 {p['price']:.2f}© | {'🛒 В маркете' if p.get('in_market') else '🎒 В инвентаре'}\n"
            f"   🆔 <code>{pid}</code>"
        )
        if not p.get("in_market"):
            kb_rows.append([InlineKeyboardButton(
                text=f"🛒 Продать {p['number'][-4:]}",
                callback_data=f"phone_sell:{pid}"
            )])
    await m.answer("📱 <b>Твой инвентарь номеров</b>\n" + q("\n".join(lines)),
                   reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows) if kb_rows else None)

@router.callback_query(F.data.startswith("phone_sell:"))
async def cb_phone_sell(cb: CallbackQuery, state: FSMContext):
    pid = cb.data.split(":")[1]
    if pid not in DATA["phone_inventory"].get(str(cb.from_user.id), []):
        await cb.answer("❌ Номера нет в инвентаре", show_alert=True)
        return
    p = DATA["phones"].get(pid)
    if not p:
        await cb.answer("❌ Номер не найден", show_alert=True)
        return
    await state.update_data(phone_sell_pid=pid)
    await state.set_state(PhoneStates.waiting_sell_price)
    await cb.message.answer(q(f"💬 Введи цену для номера <b>{p['number']}</b> в ©:"))
    await cb.answer()

@router.message(PhoneStates.waiting_sell_price)
async def phone_sell_price(m: Message, state: FSMContext):
    try:
        price = float(m.text.replace(",", "."))
        if price <= 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Введи число > 0."))
        return
    data = await state.get_data()
    pid = data.get("phone_sell_pid")
    p = DATA["phones"].get(pid)
    if not p:
        await m.answer(q("❌ Номер не найден."))
        await state.clear()
        return
    p["in_market"] = True
    p["price"] = price
    p["initial_price"] = price
    DATA["phone_market"][pid] = {"seller": m.from_user.id, "price": price}
    save_data(DATA)
    await state.clear()
    await m.answer(q(f"✅ Номер <b>{p['number']}</b> выставлен в маркет за {price:.2f}©"))

@router.message(Command("number_market"))
async def cmd_number_market(m: Message):
    lots = [(pid, p) for pid, p in DATA["phones"].items() if p.get("in_market")]
    if not lots:
        await m.answer(q("🛒 Маркет номеров пуст."))
        return
    lots.sort(key=lambda x: x[1]["price"])
    lines = []
    kb = []
    for idx, (pid, p) in enumerate(lots, 1):
        seller_id = p.get("owner")
        seller_name = DATA["users"].get(str(seller_id), {}).get("username") or str(seller_id)
        lines.append(
            f"{idx}. 📱 <b>{p['number']}</b> ({p['rarity']})\n"
            f"   💰 {p['price']:.2f}©\n"
            f"   👤 Продавец: {seller_name}\n"
            f"   🆔 <code>{pid}</code>"
        )
        kb.append([InlineKeyboardButton(
            text=f"🛒 Купить {p['number'][-4:]} за {p['price']:.2f}©",
            callback_data=f"phone_buy:{pid}"
        )])
    await m.answer("🛒 <b>Маркет номеров</b>\n" + q("\n\n".join(lines)),
                   reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

@router.callback_query(F.data.startswith("phone_buy:"))
async def cb_phone_buy(cb: CallbackQuery):
    pid = cb.data.split(":")[1]
    p = DATA["phones"].get(pid)
    if not p or not p.get("in_market"):
        await cb.answer("❌ Лот недоступен", show_alert=True)
        return
    buyer = get_user(cb.from_user.id)
    if buyer["balance"] < p["price"]:
        await cb.answer("❌ Недостаточно средств", show_alert=True)
        return
    seller_id = p["owner"]
    if seller_id == cb.from_user.id:
        await cb.answer("❌ Это твой номер", show_alert=True)
        return
    update_user(cb.from_user.id, balance=buyer["balance"] - p["price"],
                turnover=buyer.get("turnover", 0) + p["price"])
    s = get_user(seller_id)
    update_user(seller_id, balance=s["balance"] + p["price"])
    if pid in DATA["phone_inventory"].get(str(seller_id), []):
        DATA["phone_inventory"][str(seller_id)].remove(pid)
    DATA["phone_inventory"].setdefault(str(cb.from_user.id), []).append(pid)
    p["owner"] = cb.from_user.id
    p["in_market"] = False
    DATA["phone_market"].pop(pid, None)
    save_data(DATA)
    await cb.message.answer(q(f"✅ Куплен номер <b>{p['number']}</b> за {p['price']:.2f}©"))
    await cb.answer()

@router.message(Command("number_top"))
async def cmd_number_top(m: Message):
    totals = {}
    for uid_s, inv in DATA["phone_inventory"].items():
        total = sum(DATA["phones"].get(pid, {}).get("price", 0) for pid in inv)
        if total > 0:
            totals[uid_s] = total
    if not totals:
        await m.answer(q("Пока никто не собрал номера."))
        return
    arr = sorted(totals.items(), key=lambda x: x[1], reverse=True)
    lines = []
    for i, (uid_s, total) in enumerate(arr[:10], 1):
        u = DATA["users"].get(uid_s, {})
        name = u.get("username") or f"user_{uid_s}"
        lines.append(f"{i}. <b>{name}</b> — {total:.2f}©")
    await m.answer("🏆 <b>Топ по стоимости номеров</b>\n" + q("\n".join(lines)))

# ============================================================
#  КЕЙСЫ
# ============================================================
@router.message(Command("cases"))
async def cmd_cases(m: Message):
    ensure_default_cases()
    lines = []
    kb = []
    for cid, c in DATA["cases"].items():
        lines.append(f"🎁 <b>{c['name']}</b> — {c['price']:.1f}©")
        kb.append([InlineKeyboardButton(
            text=f"Открыть {c['name']} ({c['price']:.1f}©)",
            callback_data=f"case_open:{cid}"
        )])
    await m.answer("📦 <b>Доступные кейсы</b>\n" + q("\n".join(lines)),
                   reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

def pick_case_item(items):
    total = sum(max(0, it["chance"]) for it in items)
    r = random.uniform(0, total)
    acc = 0
    for it in items:
        acc += max(0, it["chance"])
        if r <= acc:
            return it
    return items[-1]

@router.callback_query(F.data.startswith("case_open:"))
async def cb_case_open(cb: CallbackQuery):
    cid = cb.data.split(":")[1]
    c = DATA["cases"].get(cid)
    if not c:
        await cb.answer("Кейс не найден", show_alert=True)
        return
    u = get_user(cb.from_user.id)
    if u["balance"] < c["price"]:
        await cb.answer("❌ Недостаточно средств", show_alert=True)
        return
    update_user(cb.from_user.id, balance=u["balance"] - c["price"],
                turnover=u.get("turnover", 0) + c["price"])
    items = c.get("items", [])
    if not items:
        await cb.answer("В кейсе нет предметов", show_alert=True)
        return

    tg = mention(cb.from_user.id, cb.from_user.username)
    loading_msg = await cb.message.answer(q(f"⏳ {tg}, открываю <b>{c['name']}</b>..."))
    await cb.answer()
    await asyncio.sleep(3)

    picked = pick_case_item(items)
    if picked["type"] == "balance":
        update_user(cb.from_user.id, balance=get_user(cb.from_user.id)["balance"] + float(picked["value"]))
        reward_txt = f"+{float(picked['value']):.1f}©"
    else:
        rarity = picked["rarity"]
        info = RARITY_TABLE[rarity]
        price = round(random.uniform(info["min"], info["max"]), 2)
        number, _, _ = generate_phone_number()
        pid = "ph_" + uuid.uuid4().hex[:8]
        DATA["phones"][pid] = {
            "number": number, "owner": cb.from_user.id,
            "rarity": rarity, "price": price,
            "in_market": False, "initial_price": price,
        }
        DATA["phone_inventory"].setdefault(str(cb.from_user.id), []).append(pid)
        save_data(DATA)
        reward_txt = f"📱 <b>{number}</b> ({rarity}) — {price:.2f}©"

    result_text = "🎉 <b>Открытие кейса</b>\n" + q(
        f"👤 {tg}\n"
        f"Кейс: <b>{c['name']}</b>\n"
        f"Выпало: {reward_txt}"
    )
    try:
        await loading_msg.edit_text(result_text)
    except Exception:
        await cb.message.answer(result_text)

# ============================================================
#  ЗАПУСК
# ============================================================
async def main():
    log.info("Бот запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
