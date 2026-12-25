import asyncio
import os
import json
import random
import aiohttp

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ⬇⬇⬇ ВСТАВЬ СВОЙ ТОКЕН В КАВЫЧКИ ⬇⬇⬇
BOT_TOKEN = "8873838451:AAGJ4qgDLz9-vpB9uXWxZdXxoGoTBRWK5uc"
# ⬆⬆⬆ ВСТАВЬ СВОЙ ТОКЕН В КАВЫЧКИ ⬆⬆⬆

WEBAPP_URL = "https://dbezborodov297-hub.github.io/astra-market/?v=2"

JSONBIN_ID = os.getenv("JSONBIN_ID", "")
JSONBIN_KEY = os.getenv("JSONBIN_KEY", "")
JSONBIN_URL = f"https://api.jsonbin.io/v3/b/{JSONBIN_ID}"

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()


async def jb_load() -> dict:
    if not JSONBIN_ID or not JSONBIN_KEY:
        return {}
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(JSONBIN_URL + "/latest", headers={"X-Master-Key": JSONBIN_KEY}, timeout=aiohttp.ClientTimeout(total=10)) as r:
                if r.status != 200:
                    return {}
                data = await r.json()
                rec = data.get("record", {})
                return rec if isinstance(rec, dict) else {}
    except Exception as e:
        print("jb_load error:", e)
        return {}


async def jb_save(data: dict) -> bool:
    if not JSONBIN_ID or not JSONBIN_KEY:
        return False
    try:
        async with aiohttp.ClientSession() as s:
            async with s.put(JSONBIN_URL, headers={"X-Master-Key": JSONBIN_KEY, "Content-Type": "application/json"}, data=json.dumps(data), timeout=aiohttp.ClientTimeout(total=10)) as r:
                return r.status == 200
    except Exception as e:
        print("jb_save error:", e)
        return False


async def get_balance(uid: int) -> float:
    data = await jb_load()
    rec = data.get(str(uid), {})
    return float(rec.get("balance", 2.5))


async def set_balance(uid: int, new_bal: float, name: str = None):
    data = await jb_load()
    key = str(uid)
    rec = data.get(key, {})
    rec["balance"] = round(float(new_bal), 2)
    if name:
        rec["name"] = name
    data[key] = rec
    await jb_save(data)


async def change_balance(uid: int, delta: float, name: str = None) -> float:
    bal = await get_balance(uid)
    new_bal = round(bal + delta, 2)
    await set_balance(uid, new_bal, name)
    return new_bal


def fmt(n: float) -> str:
    return str(round(n * 100) / 100).replace(".", ",")


CASES = {
    "1": {"name": "Кейс 1", "price": 0.5, "pool": [
        {"name": "+0,3 ГРАМ", "type": "money", "amount": 0.3, "weight": 88},
        {"name": "+0,6 ГРАМ", "type": "money", "amount": 0.6, "weight": 75},
        {"name": "+1 ГРАМ", "type": "money", "amount": 1.0, "weight": 55},
        {"name": "Vice Cream #116662", "type": "nft", "sell": 9, "weight": 8},
        {"name": "Vice Cream #34912", "type": "nft", "sell": 8, "weight": 14},
    ]},
    "2": {"name": "Кейс 2", "price": 10, "pool": [
        {"name": "+3 ГРАМ", "type": "money", "amount": 3, "weight": 77},
        {"name": "+1,5 ГРАМ", "type": "money", "amount": 1.5, "weight": 72},
        {"name": "+5,5 ГРАМ", "type": "money", "amount": 5.5, "weight": 49},
        {"name": "Lucky Locket #33155", "type": "nft", "sell": 45, "weight": 8},
        {"name": "UFC Strike #7227", "type": "nft", "sell": 35, "weight": 14},
    ]},
    "3": {"name": "Кейс 3", "price": 25, "pool": [
        {"name": "+5 ГРАМ", "type": "money", "amount": 5, "weight": 85},
        {"name": "+10 ГРАМ", "type": "money", "amount": 10, "weight": 65},
        {"name": "+15 ГРАМ", "type": "money", "amount": 15, "weight": 45},
        {"name": "Diamond Ring #17084", "type": "nft", "sell": 80, "weight": 8},
        {"name": "Rare Bird #3754", "type": "nft", "sell": 70, "weight": 14},
    ]},
}


def pick(pool):
    total = sum(p["weight"] for p in pool)
    r = random.uniform(0, total)
    for p in pool:
        r -= p["weight"]
        if r <= 0:
            return p
    return pool[-1]


def main_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="🎰 Кейсы", callback_data="menu_cases")
    kb.button(text="💣 Минное поле", callback_data="menu_mine")
    kb.button(text="🏆 Топ", callback_data="top")
    kb.button(text="🎮 Играть (WebApp)", web_app=WebAppInfo(url=WEBAPP_URL))
    kb.adjust(1, 1, 1, 1)
    return kb.as_markup()


def cases_menu():
    kb = InlineKeyboardBuilder()
    for k, c in CASES.items():
        kb.button(text=f"{c['name']} — {fmt(c['price'])} ГРАМ", callback_data=f"case_open:{k}")
    kb.button(text="⬅ Назад", callback_data="menu_main")
    kb.adjust(1, 1, 1, 1)
    return kb.as_markup()


def mine_menu():
    kb = InlineKeyboardBuilder()
    kb.button(text="▶ Начать (5 мин, 5×5)", callback_data="mine_start")
    kb.button(text="⬅ Назад", callback_data="menu_main")
    kb.adjust(1, 1)
    return kb.as_markup()


def mine_grid_kb(size, opened):
    kb = InlineKeyboardBuilder()
    for i in range(size * size):
        if i in opened:
            kb.button(text="✔", callback_data="noop")
        else:
            kb.button(text="⬛", callback_data=f"mine_click:{i}")
    rows = [size] * size
    kb.adjust(*rows, 1, 1)
    kb.button(text="💰 Забрать", callback_data="mine_cashout")
    kb.button(text="⬅ Выход", callback_data="menu_main")
    return kb.as_markup()


mine_games = {}


def mine_step_mult(size, mines):
    total = size * size
    ratio = mines / total
    step = 1 + ratio * size * 0.6
    step = max(1.1, min(1.4, step))
    return round(step, 2)


@dp.message(CommandStart())
async def cmd_start(message: Message):
    name = message.from_user.first_name or "друг"
    bal = await get_balance(message.from_user.id)
    await message.answer(f"Привет, <b>{name}</b>! 👋\n\nБаланс: <b>{fmt(bal)} ГРАМ</b>\n\nВыбирай игру:", reply_markup=main_menu())


@dp.message(Command("play"))
async def cmd_play(message: Message):
    kb = InlineKeyboardBuilder()
    kb.button(text="🎮 Играть", web_app=WebAppInfo(url=WEBAPP_URL))
    await message.answer("Открываю WebApp 🚀", reply_markup=kb.as_markup())


@dp.message(Command("top"))
async def cmd_top(message: Message):
    await show_top(message.chat.id)


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer("<b>Команды:</b>\n/start — меню\n/play — WebApp\n/top — топ игроков\n/help — помощь", reply_markup=main_menu())


@dp.callback_query(F.data == "menu_main")
async def cb_menu_main(call: CallbackQuery):
    bal = await get_balance(call.from_user.id)
    await call.message.edit_text(f"Баланс: <b>{fmt(bal)} ГРАМ</b>\n\nВыбирай игру:", reply_markup=main_menu())
    await call.answer()


@dp.callback_query(F.data == "menu_cases")
async def cb_menu_cases(call: CallbackQuery):
    bal = await get_balance(call.from_user.id)
    await call.message.edit_text(f"🎰 <b>Кейсы</b>\nБаланс: <b>{fmt(bal)} ГРАМ</b>\n\nВыбери кейс:", reply_markup=cases_menu())
    await call.answer()


@dp.callback_query(F.data.startswith("case_open:"))
async def cb_case_open(call: CallbackQuery):
    key = call.data.split(":")[1]
    c = CASES[key]
    bal = await get_balance(call.from_user.id)
    if bal < c["price"]:
        await call.answer(f"Недостаточно ГРАМ. Нужно {fmt(c['price'])}", show_alert=True)
        return
    await change_balance(call.from_user.id, -c["price"], call.from_user.first_name)
    prize = pick(c["pool"])
    if prize["type"] == "money":
        bal = await change_balance(call.from_user.id, prize["amount"], call.from_user.first_name)
        result = f"💰 <b>{prize['name']}</b>\nЗачислено на баланс"
    else:
        bal = await get_balance(call.from_user.id)
        result = f"🎁 <b>{prize['name']}</b>"
    await call.message.edit_text(f"🎰 <b>{c['name']}</b>\n\n{result}\n\nБаланс: <b>{fmt(bal)} ГРАМ</b>", reply_markup=main_menu())
    await call.answer("Крутим...")


@dp.callback_query(F.data == "menu_mine")
async def cb_menu_mine(call: CallbackQuery):
    bal = await get_balance(call.from_user.id)
    await call.message.edit_text(f"💣 <b>Минное поле</b>\nБаланс: <b>{fmt(bal)} ГРАМ</b>\n\nОткрывай клетки, не попади на мину. Забирай выигрыш в любой момент.", reply_markup=mine_menu())
    await call.answer()


@dp.callback_query(F.data == "mine_start")
async def cb_mine_start(call: CallbackQuery):
    uid = call.from_user.id
    bal = await get_balance(uid)
    bet = 1.0
    if bal < bet:
        await call.answer("Недостаточно ГРАМ", show_alert=True)
        return
    size, mines = 5, 5
    grid = [False] * (size * size)
    placed = 0
    while placed < mines:
        i = random.randrange(size * size)
        if not grid[i]:
            grid[i] = True
            placed += 1
    mine_games[uid] = {"size": size, "mines": mines, "grid": grid, "opened": set(), "bet": bet, "win": 0, "active": True}
    await change_balance(uid, -bet, call.from_user.first_name)
    step = mine_step_mult(size, mines)
    await call.message.edit_text(f"💣 <b>Минное поле</b>\nСтавка: {fmt(bet)} ГРАМ\nОткрыто: 0 / {size*size - mines}\nМножитель: ×{step}\n\nЖми клетки:", reply_markup=mine_grid_kb(size, set()))
    await call.answer()


@dp.callback_query(F.data.startswith("mine_click:"))
async def cb_mine_click(call: CallbackQuery):
    uid = call.from_user.id
    g = mine_games.get(uid)
    if not g or not g["active"]:
        await call.answer("Игра не активна", show_alert=True)
        return
    idx = int(call.data.split(":")[1])
    if idx in g["opened"]:
        await call.answer("Уже открыто")
        return
    if g["grid"][idx]:
        g["active"] = False
        bal = await get_balance(uid)
        await call.message.edit_text(f"💥 <b>Мина!</b>\nСтавка {fmt(g['bet'])} ГРАМ потеряна.\n\nБаланс: <b>{fmt(bal)} ГРАМ</b>", reply_markup=main_menu())
        await call.answer("Мина!")
        return
    g["opened"].add(idx)
    step = mine_step_mult(g["size"], g["mines"])
    mult = min(6.0, step ** len(g["opened"]))
    g["win"] = round(g["bet"] * mult, 2)
    safe_total = g["size"] * g["size"] - g["mines"]
    if len(g["opened"]) >= safe_total:
        g["active"] = False
        bal = await change_balance(uid, g["win"], call.from_user.first_name)
        await call.message.edit_text(f"🎉 <b>Поле пройдено!</b>\nВыигрыш: <b>{fmt(g['win'])} ГРАМ</b>\n\nБаланс: <b>{fmt(bal)} ГРАМ</b>", reply_markup=main_menu())
        await call.answer("Победа!")
        return
    await call.message.edit_text(f"💣 <b>Минное поле</b>\nСтавка: {fmt(g['bet'])} ГРАМ\nОткрыто: {len(g['opened'])} / {safe_total}\nВыигрыш: <b>{fmt(g['win'])} ГРАМ</b>\n\nЖми клетки:", reply_markup=mine_grid_kb(g["size"], g["opened"]))
    await call.answer()


@dp.callback_query(F.data == "mine_cashout")
async def cb_mine_cashout(call: CallbackQuery):
    uid = call.from_user.id
    g = mine_games.get(uid)
    if not g or not g["active"] or not g["opened"]:
        await call.answer("Нечего забирать", show_alert=True)
        return
    g["active"] = False
    bal = await change_balance(uid, g["win"], call.from_user.first_name)
    await call.message.edit_text(f"💰 Забрано <b>{fmt(g['win'])} ГРАМ</b>\n\nБаланс: <b>{fmt(bal)} ГРАМ</b>", reply_markup=main_menu())
    await call.answer("Забрано")


@dp.callback_query(F.data == "noop")
async def cb_noop(call: CallbackQuery):
    await call.answer()


async def show_top(chat_id, edit=False, call=None):
    data = await jb_load()
    if not data:
        text = "🏆 <b>Таблица лидеров</b>\n\nПока пусто — сыграй и попади в топ!"
    else:
        items = [(k, v) for k, v in data.items() if isinstance(v, dict)]
        items.sort(key=lambda kv: kv[1].get("balance", 0), reverse=True)
        medals = ["🥇", "🥈", "🥉"]
        lines = ["🏆 <b>Таблица лидеров</b>\n"]
        for i, (uid, info) in enumerate(items[:10]):
            name = info.get("name", "Игрок")
            bal = info.get("balance", 0)
            medal = medals[i] if i < 3 else f"{i+1}."
            lines.append(f"{medal} <b>{name}</b> — {fmt(bal)} ГРАМ")
        text = "\n".join(lines)
    if edit and call:
        await call.message.edit_text(text, reply_markup=main_menu())
    else:
        await bot.send_message(chat_id, text, reply_markup=main_menu())


@dp.callback_query(F.data == "top")
async def cb_top(call: CallbackQuery):
    await show_top(call.message.chat.id, edit=True, call=call)
    await call.answer()


async def on_startup():
    await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="🎮 Играть", web_app=WebAppInfo(url=WEBAPP_URL)))
    await bot.set_my_commands([
        BotCommand(command="start", description="Главное меню"),
        BotCommand(command="play", description="Открыть WebApp"),
        BotCommand(command="top", description="Таблица лидеров"),
        BotCommand(command="help", description="Помощь"),
    ])


async def main():
    await on_startup()
    print("Бот запущен")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
