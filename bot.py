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
    InlineKeyboardMarkup,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
    ChatMemberUpdated,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ⬇⬇⬇ ВСТАВЬ СВОЙ ТОКЕН ⬇⬇⬇
BOT_TOKEN = "8873838451:AAFb86KT6_QIuR9K9gv1L_hLxmxg-5t3oqA"
# ⬆⬆⬆ ВСТАВЬ СВОЙ ТОКЕН ⬆⬆⬆

WEBAPP_URL = "https://dbezborodov297-hub.github.io/astra-market/?v=2"

JSONBIN_ID = os.getenv("JSONBIN_ID", "")
JSONBIN_KEY = os.getenv("JSONBIN_KEY", "")
JSONBIN_URL = f"https://api.jsonbin.io/v3/b/{JSONBIN_ID}"

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()


# ─── JSONBIN ─────────────────────────────────────────────────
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


# ─── РАССЫЛКА НОВОСТЕЙ ──────────────────────────────────────
async def register_user(user_id: int, name: str):
    """Сохранить пользователя в список для рассылки."""
    data = await jb_load()
    users = data.get("_users", {})
    if not isinstance(users, dict):
        users = {}
    users[str(user_id)] = name
    data["_users"] = users
    await jb_save(data)


async def broadcast(text: str, photo: str = None, link: str = None, exclude_id: int = None):
    """Разослать сообщение всем пользователям (кроме exclude_id)."""
    data = await jb_load()
    users = data.get("_users", {})
    if not isinstance(users, dict):
        return
    kb = None
    if link:
        b = InlineKeyboardBuilder()
        b.button(text="🎁 Открыть", url=link)
        kb = b.as_markup()
    for uid_str in users.keys():
        try:
            uid = int(uid_str)
        except Exception:
            continue
        if exclude_id and uid == exclude_id:
            continue
        try:
            if photo:
                await bot.send_photo(uid, photo, caption=text, reply_markup=kb)
            else:
                await bot.send_message(uid, text, reply_markup=kb)
        except Exception:
            pass
        await asyncio.sleep(0.05)  # анти-флуд


# ─── КЕЙСЫ ───────────────────────────────────────────────────
CASES = {
    "1": {"name": "Кейс 1", "price": 0.5, "pool": [
        {"name": "+0,3 ГРАМ", "type": "money", "amount": 0.3, "weight": 88},
        {"name": "+0,6 ГРАМ", "type": "money", "amount": 0.6, "weight": 75},
        {"name": "+1 ГРАМ", "type": "money", "amount": 1.0, "weight": 55},
        {"name": "Vice Cream #116662", "type": "nft", "sell": 9, "weight": 8, "slug": "vicecream-116662"},
        {"name": "Vice Cream #34912", "type": "nft", "sell": 8, "weight": 14, "slug": "vicecream-34912"},
        {"name": "Vice Cream #23722", "type": "nft", "sell": 7, "weight": 18, "slug": "vicecream-23722"},
    ]},
    "2": {"name": "Кейс 2", "price": 10, "pool": [
        {"name": "+3 ГРАМ", "type": "money", "amount": 3, "weight": 77},
        {"name": "+1,5 ГРАМ", "type": "money", "amount": 1.5, "weight": 72},
        {"name": "+5,5 ГРАМ", "type": "money", "amount": 5.5, "weight": 49},
        {"name": "Lucky Locket #33155", "type": "nft", "sell": 45, "weight": 8, "slug": "luckylocket-33155"},
        {"name": "UFC Strike #7227", "type": "nft", "sell": 35, "weight": 14, "slug": "ufcstrike-7227"},
        {"name": "Fine Pen #37749", "type": "nft", "sell": 25, "weight": 18, "slug": "finepen-37749"},
    ]},
    "3": {"name": "Кейс 3", "price": 25, "pool": [
        {"name": "+5 ГРАМ", "type": "money", "amount": 5, "weight": 85},
        {"name": "+10 ГРАМ", "type": "money", "amount": 10, "weight": 65},
        {"name": "+15 ГРАМ", "type": "money", "amount": 15, "weight": 45},
        {"name": "Diamond Ring #17084", "type": "nft", "sell": 80, "weight": 8, "slug": "diamondring-17084"},
        {"name": "Rare Bird #3754", "type": "nft", "sell": 70, "weight": 14, "slug": "rarebird-3754"},
        {"name": "Voodoo Doll #7864", "type": "nft", "sell": 60, "weight": 18, "slug": "voodoodoll-7864"},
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


def nft_image_url(slug: str) -> str:
    return f"https://nft.fragment.com/gift/{slug.lower()}.medium.jpg"


def nft_link(slug: str) -> str:
    return f"https://t.me/nft/{slug}"


# ─── КЛАВИАТУРЫ ──────────────────────────────────────────────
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


# ─── МИННОЕ ПОЛЕ ─────────────────────────────────────────────
mine_games = {}


def mine_step_mult(size, mines):
    total = size * size
    ratio = mines / total
    step = 1 + ratio * size * 0.6
    step = max(1.1, min(1.4, step))
    return round(step, 2)


def mine_grid_kb(g):
    size = g["size"]
    grid = g["grid"]
    opened = g["opened"]
    finished = not g["active"]
    lost = g.get("lost", False)
    kb = InlineKeyboardBuilder()
    for i in range(size * size):
        if i in opened:
            kb.button(text="✅", callback_data="noop")
        elif finished and lost and grid[i]:
            kb.button(text="💥", callback_data="noop")
        elif finished:
            kb.button(text="⬜", callback_data="noop")
        else:
            kb.button(text="🔵", callback_data=f"mine_click:{i}")
    rows = [size] * size
    kb.adjust(*rows)
    if g["active"] and g["opened"]:
        kb.button(text="💰 Забрать", callback_data="mine_cashout")
        kb.button(text="⬅ Выход", callback_data="menu_main")
        kb.adjust(*rows, 2)
    else:
        kb.button(text="⬅ В меню", callback_data="menu_main")
        kb.adjust(*rows, 1)
    return kb.as_markup()


@dp.callback_query(F.data == "menu_mine")
async def cb_menu_mine(call: CallbackQuery):
    bal = await get_balance(call.from_user.id)
    await call.message.edit_text(
        f"💣 <b>Минное поле</b>\nБаланс: <b>{fmt(bal)} ГРАМ</b>\n\n"
        "Открывай клетки (🔵), не попади на мину. За каждой безопасной клеткой — "
        "растущий множитель. Забирай выигрыш в любой момент.",
        reply_markup=mine_menu(),
    )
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
    mine_games[uid] = {
        "size": size, "mines": mines, "grid": grid,
        "opened": set(), "bet": bet, "win": 0,
        "active": True, "lost": False,
    }
    await change_balance(uid, -bet, call.from_user.first_name)
    step = mine_step_mult(size, mines)
    g = mine_games[uid]
    await call.message.edit_text(
        f"💣 <b>Минное поле</b>\nСтавка: {fmt(bet)} ГРАМ\n"
        f"Открыто: 0 / {size*size - mines}\n"
        f"Множитель за клетку: ×{step}\n\nЖми 🔵:",
        reply_markup=mine_grid_kb(g),
    )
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
        g["lost"] = True
        bal = await get_balance(uid)
        await call.message.edit_text(
            f"💥 <b>Мина!</b>\nСтавка {fmt(g['bet'])} ГРАМ потеряна.\n\n"
            f"Баланс: <b>{fmt(bal)} ГРАМ</b>",
            reply_markup=mine_grid_kb(g),
        )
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
        await call.message.edit_text(
            f"🎉 <b>Поле пройдено!</b>\nВыигрыш: <b>{fmt(g['win'])} ГРАМ</b>\n\n"
            f"Баланс: <b>{fmt(bal)} ГРАМ</b>",
            reply_markup=main_menu(),
        )
        await call.answer("Победа!")
        return
    await call.message.edit_text(
        f"💣 <b>Минное поле</b>\nСтавка: {fmt(g['bet'])} ГРАМ\n"
        f"Открыто: {len(g['opened'])} / {safe_total}\n"
        f"Выигрыш: <b>{fmt(g['win'])} ГРАМ</b>\n\nЖми 🔵:",
        reply_markup=mine_grid_kb(g),
    )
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
    await call.message.edit_text(
        f"💰 Забрано <b>{fmt(g['win'])} ГРАМ</b>\n\nБаланс: <b>{fmt(bal)} ГРАМ</b>",
        reply_markup=main_menu(),
    )
    await call.answer("Забрано")


@dp.callback_query(F.data == "noop")
async def cb_noop(call: CallbackQuery):
    await call.answer()


# ─── КЕЙСЫ + РАССЫЛКА ────────────────────────────────────────
@dp.callback_query(F.data == "menu_cases")
async def cb_menu_cases(call: CallbackQuery):
    bal = await get_balance(call.from_user.id)
    await call.message.edit_text(
        f"🎰 <b>Кейсы</b>\nБаланс: <b>{fmt(bal)} ГРАМ</b>\n\nВыбери кейс:",
        reply_markup=cases_menu(),
    )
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
    player_name = call.from_user.first_name or "Игрок"

    if prize["type"] == "money":
        bal = await change_balance(call.from_user.id, prize["amount"], call.from_user.first_name)
        await call.message.edit_text(
            f"🎰 <b>{c['name']}</b>\n\n"
            f"💰 <b>{prize['name']}</b>\nЗачислено на баланс.\n\n"
            f"Баланс: <b>{fmt(bal)} ГРАМ</b>",
            reply_markup=main_menu(),
        )
        await call.answer("Крутим...")
        # Рассылка новости о выигрыше денег
        asyncio.create_task(broadcast(
            f"🎉 <b>{player_name}</b> открыл «{c['name']}» и выиграл <b>{prize['name']}</b>",
            exclude_id=call.from_user.id,
        ))
        return

    # NFT
    bal = await get_balance(call.from_user.id)
    img = nft_image_url(prize["slug"])
    link = nft_link(prize["slug"])
    caption = (
        f'🎁 <b>{prize["name"]}</b>\n\n'
        f'<a href="{link}">Открыть подарок в Telegram</a>\n'
        f'Продажа: <b>{fmt(prize["sell"])} ГРАМ</b>\n\n'
        f'Баланс: <b>{fmt(bal)} ГРАМ</b>'
    )
    kb = InlineKeyboardBuilder()
    kb.button(text="🎁 Открыть NFT", url=link)
    kb.button(text="⬅ В меню", callback_data="menu_main")
    kb.adjust(1, 1)
    try:
        await call.message.delete()
    except Exception:
        pass
    await call.message.answer_photo(photo=img, caption=caption, reply_markup=kb.as_markup())
    await call.answer("Подарок!")
    # Рассылка новости о NFT
    asyncio.create_task(broadcast(
        f"🎉 <b>{player_name}</b> открыл «{c['name']}» и выиграл <b>{prize['name']}</b>!",
        photo=img,
        link=link,
        exclude_id=call.from_user.id,
    ))


# ─── ТОП ─────────────────────────────────────────────────────
async def show_top(chat_id, edit=False, call=None):
    data = await jb_load()
    if not data:
        text = "🏆 <b>Таблица лидеров</b>\n\nПока пусто — сыграй и попади в топ!"
    else:
        items = [(k, v) for k, v in data.items() if isinstance(v, dict) and not k.startswith("_")]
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


# ─── КОМАНДЫ ─────────────────────────────────────────────────
@dp.message(CommandStart())
async def cmd_start(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    name = message.from_user.first_name or "друг"
    bal = await get_balance(message.from_user.id)
    await message.answer(
        f"Привет, <b>{name}</b>! 👋\n\n"
        f"Баланс: <b>{fmt(bal)} ГРАМ</b>\n\nВыбирай игру:",
        reply_markup=main_menu(),
    )


@dp.message(Command("play"))
async def cmd_play(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    kb = InlineKeyboardBuilder()
    kb.button(text="🎮 Играть", web_app=WebAppInfo(url=WEBAPP_URL))
    await message.answer("Открываю WebApp 🚀", reply_markup=kb.as_markup())


@dp.message(Command("top"))
async def cmd_top(message: Message):
    await show_top(message.chat.id)


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        "<b>Команды:</b>\n/start — меню\n/play — WebApp\n/top — топ игроков\n/help — помощь",
        reply_markup=main_menu(),
    )


# ─── РАБОТА В ГРУППАХ ────────────────────────────────────────
@dp.my_chat_member()
async def on_bot_added(event: ChatMemberUpdated):
    if event.new_chat_member.status in ("member", "administrator"):
        if event.chat.type in ("group", "supergroup"):
            try:
                await bot.send_message(
                    event.chat.id,
                    "👋 Привет! Я <b>Astra Market</b> — бот для игры в кейсы и мини-игры.\n\n"
                    "Команды:\n/start — меню\n/top — топ игроков\n/play — открыть игру\n/help — помощь",
                )
            except Exception:
                pass


@dp.message(F.chat.type.in_({"group", "supergroup"}) & Command("start"))
async def cmd_start_group(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    bal = await get_balance(message.from_user.id)
    await message.answer(
        f"🎮 <b>Astra Market</b>\n\n"
        f"<b>{message.from_user.first_name or 'Игрок'}</b>, твой баланс: <b>{fmt(bal)} ГРАМ</b>\n\n"
        f"Жми кнопку ниже, чтобы играть:",
        reply_markup=main_menu(),
    )


# ─── ЗАПУСК ─────────────────────────────────────────────────
async def on_startup():
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="🎮 Играть", web_app=WebAppInfo(url=WEBAPP_URL))
    )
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
