import asyncio
import os
import json
import random
import time

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    ChatMemberUpdated,
    InputMediaPhoto,
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ⬇⬇⬇ ВСТАВЬ СВОЙ ТОКЕН ⬇⬇⬇
BOT_TOKEN = "8873838451:AAHYZwG1wrLijZ_lDmWh0E066xNbCmLSMgI"
# ⬆⬆⬆ ВСТАВЬ СВОЙ ТОКЕН ⬆⬆⬆

WEBAPP_URL = "https://dbezborodov297-hub.github.io/astra-market/?v=2"

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

DATA_FILE = "data.json"
BONUS_INTERVAL = 600
BONUS_AMOUNT = 0.05

_data_lock = asyncio.Lock()
_dirty = False


def news_delay() -> float:
    return random.uniform(5.0, 6.0)


# ─── БАННЕРЫ / КАРТИНКИ ─────────────────────────────────────
IMG_MAIN = "https://nft.fragment.com/gift/diamondring-17084.medium.jpg"
IMG_CASES = "https://nft.fragment.com/gift/luckylocket-33155.medium.jpg"
IMG_MINE = "https://nft.fragment.com/gift/vicecream-116662.medium.jpg"
IMG_INV = "https://nft.fragment.com/gift/finepen-37749.medium.jpg"
IMG_TOP = "https://nft.fragment.com/gift/rarebird-3754.medium.jpg"
IMG_BONUS = "https://nft.fragment.com/gift/voodoodoll-7864.medium.jpg"
IMG_PROFILE = "https://nft.fragment.com/gift/ufcstrike-7227.medium.jpg"
IMG_GIFT = "https://nft.fragment.com/gift/vicecream-23722.medium.jpg"

IMG_MINE_WIN = "https://nft.fragment.com/gift/vicecream-116662.medium.jpg"
IMG_MINE_LOSE = "https://nft.fragment.com/gift/vicecream-86730.medium.jpg"
IMG_CASE_MONEY = "https://nft.fragment.com/gift/diamondring-17084.medium.jpg"
IMG_CASE4 = "https://nft.fragment.com/gift/winterwreath-3931.medium.jpg"
IMG_SELL = "https://nft.fragment.com/gift/luckylocket-33155.medium.jpg"


def nft_image_url(slug: str) -> str:
    return f"https://nft.fragment.com/gift/{slug.lower()}.medium.jpg"


def nft_link(slug: str) -> str:
    return f"https://t.me/nft/{slug}"


# ─── ХРАНИЛИЩЕ ──────────────────────────────────────────────
def _load_raw() -> dict:
    try:
        if os.path.exists(DATA_FILE):
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                return d if isinstance(d, dict) else {}
    except Exception as e:
        print("load error:", e)
    return {}


def _save_raw(data: dict):
    global _dirty
    try:
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        _dirty = True
    except Exception as e:
        print("save error:", e)


async def _run_git(*args):
    proc = await asyncio.create_subprocess_exec(
        "git", *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    return proc.returncode, out.decode(errors="ignore"), err.decode(errors="ignore")


async def git_commit_data(force: bool = False):
    global _dirty
    if not force and not _dirty:
        return
    if not os.path.exists(".git") or os.getenv("GITHUB_ACTIONS") != "true":
        _dirty = False
        return
    try:
        await _run_git("config", "user.name", "astra-bot")
        await _run_git("config", "user.email", "bot@astra.local")
        await _run_git("add", DATA_FILE)
        code, _, _ = await _run_git("diff", "--cached", "--quiet")
        if code != 0:
            await _run_git("commit", "-m", "update data [skip ci]")
            _, branch_out, _ = await _run_git("rev-parse", "--abbrev-ref", "HEAD")
            branch = branch_out.strip() or "main"
            await _run_git("pull", "--rebase", "origin", branch)
            await _run_git("push", "origin", f"HEAD:{branch}")
        _dirty = False
    except Exception as e:
        print("git_commit_data error:", e)


async def periodic_git_sync():
    while True:
        await asyncio.sleep(120)
        try:
            await git_commit_data()
        except Exception as e:
            print("periodic_git_sync error:", e)


# ─── ПРОФИЛЬ ────────────────────────────────────────────────
def _default_profile(name: str = "Игрок") -> dict:
    return {"name": name, "balance": 2.5, "bonus_last": 0, "inventory": []}


def _clean_profile(rec: dict) -> dict:
    if not isinstance(rec, dict):
        rec = _default_profile()
    rec.setdefault("name", "Игрок")
    rec.setdefault("balance", 2.5)
    rec.setdefault("bonus_last", 0)
    if not isinstance(rec.get("inventory"), list):
        rec["inventory"] = []
    return rec


def get_profile_sync(uid: int) -> dict:
    data = _load_raw()
    return _clean_profile(data.get(str(uid)))


async def get_profile(uid: int) -> dict:
    return get_profile_sync(uid)


async def set_profile(uid: int, profile: dict):
    async with _data_lock:
        data = _load_raw()
        data[str(uid)] = profile
        _save_raw(data)


async def get_balance(uid: int) -> float:
    return float(get_profile_sync(uid).get("balance", 2.5))


async def change_balance(uid: int, delta: float, name: str = None) -> float:
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        new_bal = round(float(p.get("balance", 2.5)) + delta, 2)
        p["balance"] = new_bal
        if name:
            p["name"] = name
        data[str(uid)] = p
        _save_raw(data)
        return new_bal


async def register_user(user_id: int, name: str):
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(user_id)))
        if name:
            p["name"] = name
        data[str(user_id)] = p
        users = data.get("_users")
        if not isinstance(users, dict):
            users = {}
        users[str(user_id)] = name or p.get("name", "Игрок")
        data["_users"] = users
        _save_raw(data)


async def add_chat(chat_id: int, title: str):
    async with _data_lock:
        data = _load_raw()
        chats = data.get("_chats")
        if not isinstance(chats, dict):
            chats = {}
        chats[str(chat_id)] = title
        data["_chats"] = chats
        _save_raw(data)


async def remove_chat(chat_id: int):
    async with _data_lock:
        data = _load_raw()
        chats = data.get("_chats")
        if isinstance(chats, dict) and str(chat_id) in chats:
            del chats[str(chat_id)]
            data["_chats"] = chats
            _save_raw(data)


def fmt(n: float) -> str:
    return str(round(n * 100) / 100).replace(".", ",")


def fmt_time(sec: int) -> str:
    sec = max(0, int(sec))
    m, s = divmod(sec, 60)
    return f"{m}:{s:02d}"


def bonus_available(profile: dict) -> bool:
    return (time.time() - float(profile.get("bonus_last", 0))) >= BONUS_INTERVAL


def bonus_left(profile: dict) -> int:
    left = BONUS_INTERVAL - (time.time() - float(profile.get("bonus_last", 0)))
    return max(0, int(left))


# ─── БЕЗОПАСНАЯ ОТПРАВКА С КАРТИНКОЙ ────────────────────────
async def send_photo_safe(chat_id, photo, caption, reply_markup=None, delete_msg=None):
    if delete_msg is not None:
        try:
            await delete_msg.delete()
        except Exception:
            pass
    try:
        return await bot.send_photo(chat_id, photo, caption=caption, reply_markup=reply_markup)
    except Exception as e:
        print("send_photo_safe error:", e)
        return await bot.send_message(chat_id, caption, reply_markup=reply_markup)


async def edit_or_photo(call: CallbackQuery, photo: str, caption: str, reply_markup=None):
    msg = call.message
    try:
        if msg.photo:
            try:
                await msg.edit_media(InputMediaPhoto(media=photo, caption=caption), reply_markup=reply_markup)
                return
            except Exception:
                pass
        await send_photo_safe(msg.chat.id, photo, caption, reply_markup=reply_markup, delete_msg=msg)
    except Exception as e:
        print("edit_or_photo error:", e)
        try:
            await bot.send_message(msg.chat.id, caption, reply_markup=reply_markup)
        except Exception:
            pass


# ─── РАССЫЛКА НОВОСТЕЙ ──────────────────────────────────────
async def broadcast_news(text: str, photo: str = None, url: str = None,
                         exclude_uid: int = None, exclude_chat_id: int = None):
    data = _load_raw()
    users = data.get("_users", {})
    chats = data.get("_chats", {})
    if not isinstance(users, dict):
        users = {}
    if not isinstance(chats, dict):
        chats = {}

    kb = None
    if url:
        b = InlineKeyboardBuilder()
        b.button(text="🎁 Открыть", url=url)
        kb = b.as_markup()

    removed_users = []
    for uid_str in list(users.keys()):
        try:
            uid = int(uid_str)
        except Exception:
            continue
        if exclude_uid and uid == exclude_uid:
            continue
        try:
            if photo:
                await bot.send_photo(uid, photo, caption=text, reply_markup=kb)
            else:
                await bot.send_message(uid, text, reply_markup=kb)
        except (TelegramForbiddenError, TelegramBadRequest):
            removed_users.append(uid_str)
        except Exception as e:
            print("broadcast user err:", e)
        await asyncio.sleep(news_delay())

    for cid_str in list(chats.keys()):
        try:
            cid = int(cid_str)
        except Exception:
            continue
        if exclude_chat_id and cid == exclude_chat_id:
            continue
        try:
            if photo:
                await bot.send_photo(cid, photo, caption=text, reply_markup=kb)
            else:
                await bot.send_message(cid, text, reply_markup=kb)
        except Exception as e:
            print("broadcast chat err:", e)
        await asyncio.sleep(news_delay())

    if removed_users:
        async with _data_lock:
            d = _load_raw()
            u = d.get("_users", {})
            if isinstance(u, dict):
                for x in removed_users:
                    u.pop(x, None)
                d["_users"] = u
                _save_raw(d)


# ─── КЕЙСЫ ───────────────────────────────────────────────────
CASES = {
    "1": {"name": "Кейс 1", "price": 0.5, "pool": [
        {"name": "Vice Cream #116662", "type": "nft", "sell": 9, "weight": 8, "slug": "vicecream-116662"},
        {"name": "Vice Cream #34912", "type": "nft", "sell": 8, "weight": 14, "slug": "vicecream-34912"},
        {"name": "Vice Cream #116944", "type": "nft", "sell": 8, "weight": 18, "slug": "vicecream-116944"},
        {"name": "Vice Cream #23722", "type": "nft", "sell": 7, "weight": 22, "slug": "vicecream-23722"},
        {"name": "Vice Cream #115032", "type": "nft", "sell": 6, "weight": 26, "slug": "vicecream-115032"},
        {"name": "Vice Cream #86730", "type": "nft", "sell": 5, "weight": 30, "slug": "vicecream-86730"},
        {"name": "+0,3 ГРАМ", "type": "money", "amount": 0.3, "weight": 88},
        {"name": "+0,6 ГРАМ", "type": "money", "amount": 0.6, "weight": 75},
        {"name": "+1 ГРАМ", "type": "money", "amount": 1.0, "weight": 55},
    ]},
    "2": {"name": "Кейс 2", "price": 10, "pool": [
        {"name": "Lucky Locket #33155", "type": "nft", "sell": 45, "weight": 8, "slug": "luckylocket-33155"},
        {"name": "Lucky Locket #9309", "type": "nft", "sell": 45, "weight": 14, "slug": "luckylocket-9309"},
        {"name": "Lucky Locket #18201", "type": "nft", "sell": 45, "weight": 18, "slug": "luckylocket-18201"},
        {"name": "UFC Strike #7227", "type": "nft", "sell": 35, "weight": 22, "slug": "ufcstrike-7227"},
        {"name": "UFC Strike #49759", "type": "nft", "sell": 35, "weight": 26, "slug": "ufcstrike-49759"},
        {"name": "UFC Strike #25876", "type": "nft", "sell": 35, "weight": 30, "slug": "ufcstrike-25876"},
        {"name": "UFC Strike #54658", "type": "nft", "sell": 35, "weight": 10, "slug": "ufcstrike-54658"},
        {"name": "Fine Pen #37749", "type": "nft", "sell": 25, "weight": 12, "slug": "finepen-37749"},
        {"name": "Fine Pen #22177", "type": "nft", "sell": 25, "weight": 14, "slug": "finepen-22177"},
        {"name": "Fine Pen #39749", "type": "nft", "sell": 25, "weight": 16, "slug": "finepen-39749"},
        {"name": "Fine Pen #10376", "type": "nft", "sell": 25, "weight": 18, "slug": "finepen-10376"},
        {"name": "Fine Pen #3963", "type": "nft", "sell": 25, "weight": 20, "slug": "finepen-3963"},
        {"name": "+3 ГРАМ", "type": "money", "amount": 3, "weight": 77},
        {"name": "+1,5 ГРАМ", "type": "money", "amount": 1.5, "weight": 72},
        {"name": "+5,5 ГРАМ", "type": "money", "amount": 5.5, "weight": 49},
        {"name": "+1 ГРАМ", "type": "money", "amount": 1.0, "weight": 90},
    ]},
    "3": {"name": "Кейс 3", "price": 25, "pool": [
        {"name": "Diamond Ring #17084", "type": "nft", "sell": 80, "weight": 8, "slug": "diamondring-17084"},
        {"name": "Diamond Ring #26590", "type": "nft", "sell": 80, "weight": 14, "slug": "diamondring-26590"},
        {"name": "Rare Bird #3754", "type": "nft", "sell": 70, "weight": 18, "slug": "rarebird-3754"},
        {"name": "Rare Bird #9842", "type": "nft", "sell": 70, "weight": 22, "slug": "rarebird-9842"},
        {"name": "Voodoo Doll #7864", "type": "nft", "sell": 60, "weight": 26, "slug": "voodoodoll-7864"},
        {"name": "Voodoo Doll #16527", "type": "nft", "sell": 60, "weight": 30, "slug": "voodoodoll-16527"},
        {"name": "+5 ГРАМ", "type": "money", "amount": 5, "weight": 85},
        {"name": "+10 ГРАМ", "type": "money", "amount": 10, "weight": 65},
        {"name": "+15 ГРАМ", "type": "money", "amount": 15, "weight": 45},
    ]},
    "4": {"name": "Кейс 4 (Зимний)", "price": 2.0, "pool": [
        {"name": "CandyCane #91530", "type": "nft", "sell": 12, "weight": 5, "slug": "candycane-91530"},
        {"name": "CandyCane #18422", "type": "nft", "sell": 12, "weight": 6, "slug": "candycane-18422"},
        {"name": "HolidayDrink #19673", "type": "nft", "sell": 15, "weight": 7, "slug": "holidaydrink-19673"},
        {"name": "HolidayDrink #84346", "type": "nft", "sell": 15, "weight": 8, "slug": "holidaydrink-84346"},
        {"name": "HolidayDrink #16314", "type": "nft", "sell": 15, "weight": 9, "slug": "holidaydrink-16314"},
        {"name": "HangingStar #16265", "type": "nft", "sell": 18, "weight": 6, "slug": "hangingstar-16265"},
        {"name": "HangingStar #34800", "type": "nft", "sell": 18, "weight": 7, "slug": "hangingstar-34800"},
        {"name": "WinterWreath #3931", "type": "nft", "sell": 20, "weight": 6, "slug": "winterwreath-3931"},
        {"name": "WinterWreath #17072", "type": "nft", "sell": 20, "weight": 7, "slug": "winterwreath-17072"},
        {"name": "WinterWreath #6388", "type": "nft", "sell": 20, "weight": 8, "slug": "winterwreath-6388"},
        {"name": "+4 ГРАМ", "type": "money", "amount": 4.0, "weight": 66},
        {"name": "+2 ГРАМ", "type": "money", "amount": 2.0, "weight": 93},
        {"name": "+0,5 ГРАМ", "type": "money", "amount": 0.5, "weight": 69},
        {"name": "+2,1 ГРАМ", "type": "money", "amount": 2.1, "weight": 93.4},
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


# ─── ТЕКСТЫ / КЛАВИАТУРЫ ────────────────────────────────────
def profile_text(profile: dict) -> str:
    name = profile.get("name", "Игрок")
    bal = profile.get("balance", 2.5)
    inv = len(profile.get("inventory", []))
    if bonus_available(profile):
        bonus_line = "🎁 Бонус доступен — /bonus"
    else:
        bonus_line = f"⏳ Бонус через {fmt_time(bonus_left(profile))}"
    return (
        f"🎮 <b>Astra Market</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"👤 <b>{name}</b>\n"
        f"💎 Баланс: <b>{fmt(bal)} ГРАМ</b>\n"
        f"🎒 NFT в инвентаре: <b>{inv}</b>\n"
        f"{bonus_line}\n"
        f"━━━━━━━━━━━━━━\n"
        f"<b>Команды:</b>\n"
        f"/cases — кейсы\n"
        f"/mine — минное поле\n"
        f"/inv — инвентарь\n"
        f"/top — топ игроков\n"
        f"/bonus — бонус\n"
        f"/gift — подарить ГРАМ\n"
        f"/giftnft — подарить NFT\n"
        f"/play — открыть игру"
    )


def cases_kb():
    kb = InlineKeyboardBuilder()
    for k, c in CASES.items():
        kb.button(text=f"{c['name']} — {fmt(c['price'])} ГРАМ", callback_data=f"case_open:{k}")
    kb.adjust(1)
    return kb.as_markup()


def inv_kb(profile: dict):
    kb = InlineKeyboardBuilder()
    inv = profile.get("inventory", [])
    for i, item in enumerate(inv[:10]):
        kb.button(text=f"💰 {item['name']} — {fmt(item['sell'])} ГРАМ", callback_data=f"sell_inv:{i}")
    kb.adjust(1)
    return kb.as_markup()


mine_games = {}
mine_settings = {}


def mine_step_mult(size, mines):
    total = size * size
    ratio = mines / total
    step = 1 + ratio * size * 0.35
    step = max(1.05, min(1.22, step))
    return round(step, 2)


def mine_max_mult(size, mines):
    return {3: 1.8, 5: 2.2, 8: 2.8}.get(mines, 2.2)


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
    kb.adjust(*([size] * size))
    if g["active"] and g["opened"]:
        kb.button(text="💰 Забрать", callback_data="mine_cashout")
        kb.adjust(*([size] * size), 1)
    return kb.as_markup()


def mine_settings_kb(st: dict):
    kb = InlineKeyboardBuilder()
    kb.button(text=f"💵 Ставка: {fmt(st['bet'])} ГРАМ", callback_data="noop")
    kb.button(text="➖", callback_data="mine_bet:minus")
    kb.button(text="➕", callback_data="mine_bet:plus")
    kb.button(text=f"💣 Мин: {st['mines']}", callback_data="noop")
    kb.button(text="3", callback_data="mine_mines:3")
    kb.button(text="5", callback_data="mine_mines:5")
    kb.button(text="8", callback_data="mine_mines:8")
    kb.button(text="▶ Начать игру (5×5)", callback_data="mine_start")
    kb.adjust(3, 3, 1)
    return kb.as_markup()


# ─── КОМАНДЫ ─────────────────────────────────────────────────
@dp.message(CommandStart())
async def cmd_start(message: Message):
    uid = message.from_user.id
    name = message.from_user.first_name or "друг"
    await register_user(uid, name)
    p = await get_profile(uid)
    await send_photo_safe(message.chat.id, IMG_PROFILE, profile_text(p))


@dp.message(Command("cases"))
async def cmd_cases(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    bal = await get_balance(message.from_user.id)
    await send_photo_safe(
        message.chat.id, IMG_CASES,
        f"🎰 <b>Кейсы</b>\n💎 Баланс: <b>{fmt(bal)} ГРАМ</b>\n\nВыбери кейс:",
        reply_markup=cases_kb(),
    )


@dp.message(Command("inv"))
async def cmd_inv(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    p = await get_profile(uid)
    inv = p.get("inventory", [])
    if not inv:
        await send_photo_safe(message.chat.id, IMG_INV,
                              "🎒 <b>Инвентарь</b>\n\nПока пусто — открой кейс, чтобы получить NFT.")
        return
    lines = ["🎒 <b>Инвентарь</b>\n"]
    for i, item in enumerate(inv[:10]):
        lines.append(f"{i+1}. <b>{item['name']}</b> — {fmt(item['sell'])} ГРАМ")
    lines.append("\nНажми на подарок ниже, чтобы продать:")
    first = inv[0]
    photo = nft_image_url(first["slug"])
    await send_photo_safe(message.chat.id, photo, "\n".join(lines), reply_markup=inv_kb(p))


@dp.message(Command("mine"))
async def cmd_mine(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    if uid not in mine_settings:
        mine_settings[uid] = {"mines": 5, "bet": 1.0}
    st = mine_settings[uid]
    bal = await get_balance(uid)
    await send_photo_safe(
        message.chat.id, IMG_MINE,
        f"💣 <b>Минное поле 5×5</b>\n💎 Баланс: <b>{fmt(bal)} ГРАМ</b>\n\n"
        "Выбери ставку и количество мин, затем начни игру.\n"
        "Открывай 🔵, не попади на 💥. Множитель ограничен, чтобы игра была честной.",
        reply_markup=mine_settings_kb(st),
    )


@dp.message(Command("top"))
async def cmd_top(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    data = _load_raw()
    items = [(k, v) for k, v in data.items() if isinstance(v, dict) and not k.startswith("_") and "balance" in v]
    if not items:
        text = "🏆 <b>Таблица лидеров</b>\n\nПока пусто — сыграй и попади в топ!"
    else:
        items.sort(key=lambda kv: kv[1].get("balance", 0), reverse=True)
        medals = ["🥇", "🥈", "🥉"]
        lines = ["🏆 <b>Таблица лидеров</b>\n"]
        for i, (u, info) in enumerate(items[:10]):
            name = info.get("name", "Игрок")
            bal = info.get("balance", 0)
            medal = medals[i] if i < 3 else f"{i+1}."
            lines.append(f"{medal} <b>{name}</b> — {fmt(bal)} ГРАМ")
        text = "\n".join(lines)
    await send_photo_safe(message.chat.id, IMG_TOP, text)


@dp.message(Command("bonus"))
async def cmd_bonus(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    p = await get_profile(uid)
    if not bonus_available(p):
        await send_photo_safe(
            message.chat.id, IMG_BONUS,
            f"🎁 Бонус ещё не готов.\nОсталось: <b>{fmt_time(bonus_left(p))}</b>\n"
            f"💎 Баланс: <b>{fmt(p.get('balance', 2.5))} ГРАМ</b>"
        )
        return
    p["bonus_last"] = time.time()
    p["balance"] = round(float(p.get("balance", 2.5)) + BONUS_AMOUNT, 2)
    await set_profile(uid, p)
    await send_photo_safe(
        message.chat.id, IMG_BONUS,
        f"🎁 Бонус получен: <b>+{fmt(BONUS_AMOUNT)} ГРАМ</b>\n"
        f"💎 Баланс: <b>{fmt(p['balance'])} ГРАМ</b>"
    )


@dp.message(Command("play"))
async def cmd_play(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    kb = InlineKeyboardBuilder()
    kb.button(text="🎮 Играть", web_app=WebAppInfo(url=WEBAPP_URL))
    await send_photo_safe(message.chat.id, IMG_MAIN, "🚀 Открываю игру — жми кнопку ниже:", reply_markup=kb.as_markup())


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    await send_photo_safe(
        message.chat.id, IMG_MAIN,
        "<b>Команды:</b>\n"
        "/start — профиль\n"
        "/cases — кейсы\n"
        "/mine — минное поле\n"
        "/inv — инвентарь\n"
        "/top — топ игроков\n"
        "/bonus — бонус\n"
        "/gift — подарить ГРАМ (реплай + /gift 5)\n"
        "/giftnft — подарить NFT (реплай + /giftnft 1)\n"
        "/play — открыть игру\n"
        "/help — помощь"
    )


# ─── ПОДАРКИ ────────────────────────────────────────────────
@dp.message(Command("gift"))
async def cmd_gift(message: Message):
    args = message.text.split()
    if len(args) < 2:
        await message.answer("Использование: ответь на сообщение пользователя и напиши <code>/gift 5</code> (сумма в ГРАМ)")
        return
    try:
        amount = float(args[1].replace(",", "."))
    except Exception:
        await message.answer("Неверная сумма. Пример: <code>/gift 5</code>")
        return
    if amount <= 0:
        await message.answer("Сумма должна быть больше 0")
        return
    if not message.reply_to_message or not message.reply_to_message.from_user:
        await message.answer("Нужно ответить на сообщение того, кому даришь")
        return
    target = message.reply_to_message.from_user
    if target.id == message.from_user.id:
        await message.answer("Нельзя подарить самому себе")
        return
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    await register_user(target.id, target.first_name or "Игрок")
    bal = await get_balance(uid)
    if bal < amount:
        await message.answer(f"Недостаточно ГРАМ. Баланс: {fmt(bal)}")
        return
    await change_balance(uid, -amount, message.from_user.first_name)
    new_t_bal = await change_balance(target.id, amount, target.first_name)
    await send_photo_safe(
        message.chat.id, IMG_GIFT,
        f"🎁 Подарок отправлен!\n"
        f"Кому: <b>{target.first_name or 'Игрок'}</b>\n"
        f"Сумма: <b>{fmt(amount)} ГРАМ</b>\n"
        f"Твой баланс: <b>{fmt(await get_balance(uid))} ГРАМ</b>"
    )
    try:
        await send_photo_safe(
            target.id, IMG_GIFT,
            f"🎁 Тебе подарок от <b>{message.from_user.first_name or 'Игрока'}</b>!\n"
            f"Сумма: <b>{fmt(amount)} ГРАМ</b>\n"
            f"Твой баланс: <b>{fmt(new_t_bal)} ГРАМ</b>"
        )
    except Exception:
        pass


@dp.message(Command("giftnft"))
async def cmd_giftnft(message: Message):
    args = message.text.split()
    if len(args) < 2:
        await message.answer("Использование: ответь на сообщение пользователя и напиши <code>/giftnft 1</code> (номер NFT из /inv)")
        return
    try:
        idx = int(args[1]) - 1
    except Exception:
        await message.answer("Неверный номер. Пример: <code>/giftnft 1</code>")
        return
    if not message.reply_to_message or not message.reply_to_message.from_user:
        await message.answer("Нужно ответить на сообщение того, кому даришь")
        return
    target = message.reply_to_message.from_user
    if target.id == message.from_user.id:
        await message.answer("Нельзя подарить самому себе")
        return
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    await register_user(target.id, target.first_name or "Игрок")
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        inv = p.get("inventory", [])
        if idx < 0 or idx >= len(inv):
            await message.answer("Нет такого NFT в инвентаре. Проверь /inv")
            return
        item = inv.pop(idx)
        p["inventory"] = inv
        data[str(uid)] = p
        tp = _clean_profile(data.get(str(target.id)))
        t_inv = tp.get("inventory", [])
        t_inv.append(item)
        tp["inventory"] = t_inv
        data[str(target.id)] = tp
        _save_raw(data)
    await send_photo_safe(
        message.chat.id, nft_image_url(item["slug"]),
        f"🎁 NFT подарен!\n"
        f"Кому: <b>{target.first_name or 'Игрок'}</b>\n"
        f"Подарок: <b>{item['name']}</b>"
    )
    img = nft_image_url(item["slug"])
    link = nft_link(item["slug"])
    try:
        await send_photo_safe(
            target.id, img,
            f"🎁 Тебе подарок от <b>{message.from_user.first_name or 'Игрока'}</b>!\n\n"
            f"<a href=\"{link}\">Открыть подарок в Telegram</a>",
        )
    except Exception:
        pass


# ─── CALLBACK: КЕЙСЫ ────────────────────────────────────────
@dp.callback_query(F.data.startswith("case_open:"))
async def cb_case_open(call: CallbackQuery):
    key = call.data.split(":")[1]
    c = CASES[key]
    uid = call.from_user.id
    bal = await get_balance(uid)
    if bal < c["price"]:
        await call.answer(f"Недостаточно ГРАМ. Нужно {fmt(c['price'])}", show_alert=True)
        return

    player_name = call.from_user.first_name or "Игрок"
    await register_user(uid, player_name)
    await change_balance(uid, -c["price"], player_name)
    prize = pick(c["pool"])

    src_chat = call.message.chat.id if call.message.chat.type in ("group", "supergroup") else None

    if prize["type"] == "money":
        bal = await change_balance(uid, prize["amount"], player_name)
        case_img = IMG_CASE4 if key == "4" else IMG_CASE_MONEY
        await edit_or_photo(
            call, case_img,
            f"🎰 <b>{c['name']}</b>\n\n"
            f"💰 <b>{prize['name']}</b>\nЗачислено на баланс.\n\n"
            f"💎 Баланс: <b>{fmt(bal)} ГРАМ</b>"
        )
        await call.answer("Крутим...")
        asyncio.create_task(broadcast_news(
            f"🎉 Пользователь <b>{player_name}</b> открыл <b>{c['name']}</b> и выиграл <b>{prize['name']}</b>!",
            photo=case_img,
            exclude_uid=uid,
            exclude_chat_id=src_chat,
        ))
        return

    p = await get_profile(uid)
    inv = p.get("inventory", [])
    inv.append({"name": prize["name"], "slug": prize["slug"], "sell": prize["sell"]})
    p["inventory"] = inv
    await set_profile(uid, p)
    bal = p.get("balance", 2.5)
    new_idx = len(inv) - 1

    img = nft_image_url(prize["slug"])
    link = nft_link(prize["slug"])
    caption = (
        f'🎁 <b>{prize["name"]}</b>\n\n'
        f'<a href="{link}">Открыть подарок в Telegram</a>\n'
        f'В инвентаре · Продажа: <b>{fmt(prize["sell"])} ГРАМ</b>\n\n'
        f'💎 Баланс: <b>{fmt(bal)} ГРАМ</b>'
    )
    kb = InlineKeyboardBuilder()
    kb.button(text=f"💰 Продать за {fmt(prize['sell'])} ГРАМ", callback_data=f"sell_inv:{new_idx}")
    kb.button(text="🎁 Открыть NFT", url=link)
    kb.adjust(1, 1)

    await send_photo_safe(call.message.chat.id, img, caption, reply_markup=kb.as_markup(), delete_msg=call.message)
    await call.answer("Подарок!")
    asyncio.create_task(broadcast_news(
        f"🎉 Пользователь <b>{player_name}</b> открыл <b>{c['name']}</b> и выиграл <b>{prize['name']}</b>!",
        photo=img,
        url=link,
        exclude_uid=uid,
        exclude_chat_id=src_chat,
    ))


# ─── CALLBACK: ПРОДАЖА NFT ──────────────────────────────────
@dp.callback_query(F.data.startswith("sell_inv:"))
async def cb_sell_inv(call: CallbackQuery):
    uid = call.from_user.id
    idx = int(call.data.split(":")[1])
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        inv = p.get("inventory", [])
        if idx < 0 or idx >= len(inv):
            await call.answer("Подарок уже продан", show_alert=True)
            return
        item = inv.pop(idx)
        p["balance"] = round(float(p.get("balance", 2.5)) + float(item["sell"]), 2)
        p["inventory"] = inv
        data[str(uid)] = p
        _save_raw(data)
    new_bal = p["balance"]
    await call.answer(f"+{fmt(item['sell'])} ГРАМ!", show_alert=True)
    await edit_or_photo(
        call, nft_image_url(item["slug"]),
        f"💸 <b>Продано:</b> {item['name']}\n"
        f"Зачислено: <b>+{fmt(item['sell'])} ГРАМ</b>\n\n"
        f"💎 Баланс: <b>{fmt(new_bal)} ГРАМ</b>\n"
        f"🎒 Осталось NFT: <b>{len(inv)}</b>"
    )
    asyncio.create_task(broadcast_news(
        f"💸 Пользователь <b>{call.from_user.first_name or 'Игрок'}</b> продал <b>{item['name']}</b> за <b>{fmt(item['sell'])} ГРАМ</b>",
        photo=IMG_SELL,
        exclude_uid=uid,
    ))


# ─── CALLBACK: МИННОЕ ПОЛЕ ──────────────────────────────────
@dp.callback_query(F.data.startswith("mine_bet:"))
async def cb_mine_bet(call: CallbackQuery):
    uid = call.from_user.id
    if uid not in mine_settings:
        mine_settings[uid] = {"mines": 5, "bet": 1.0}
    action = call.data.split(":")[1]
    st = mine_settings[uid]
    if action == "plus":
        st["bet"] = round(min(10.0, st["bet"] + 0.5), 2)
    else:
        st["bet"] = round(max(0.5, st["bet"] - 0.5), 2)
    await call.message.edit_reply_markup(reply_markup=mine_settings_kb(st))
    await call.answer()


@dp.callback_query(F.data.startswith("mine_mines:"))
async def cb_mine_mines(call: CallbackQuery):
    uid = call.from_user.id
    if uid not in mine_settings:
        mine_settings[uid] = {"mines": 5, "bet": 1.0}
    m = int(call.data.split(":")[1])
    mine_settings[uid]["mines"] = m
    await call.message.edit_reply_markup(reply_markup=mine_settings_kb(mine_settings[uid]))
    await call.answer()


@dp.callback_query(F.data == "mine_start")
async def cb_mine_start(call: CallbackQuery):
    uid = call.from_user.id
    st = mine_settings.get(uid, {"mines": 5, "bet": 1.0})
    bet = float(st["bet"])
    mines = int(st["mines"])
    bal = await get_balance(uid)
    if bal < bet:
        await call.answer("Недостаточно ГРАМ", show_alert=True)
        return
    size = 5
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
    max_m = mine_max_mult(size, mines)
    g = mine_games[uid]
    await send_photo_safe(
        call.message.chat.id, IMG_MINE,
        f"💣 <b>Минное поле</b>\n"
        f"Ставка: {fmt(bet)} ГРАМ · Мин: {mines}\n"
        f"Открыто: 0 / {size*size - mines}\n"
        f"Множитель за клетку: ×{step} · Максимум ×{max_m}\n\n"
        "Жми 🔵:",
        reply_markup=mine_grid_kb(g),
        delete_msg=call.message,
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
        await send_photo_safe(
            call.message.chat.id, IMG_MINE_LOSE,
            f"💥 <b>Мина!</b>\nСтавка {fmt(g['bet'])} ГРАМ потеряна.\n\n"
            f"💎 Баланс: <b>{fmt(bal)} ГРАМ</b>",
            reply_markup=mine_grid_kb(g),
            delete_msg=call.message,
        )
        await call.answer("Мина!")
        return
    g["opened"].add(idx)
    step = mine_step_mult(g["size"], g["mines"])
    max_m = mine_max_mult(g["size"], g["mines"])
    mult = min(max_m, step ** len(g["opened"]))
    g["win"] = round(g["bet"] * mult, 2)
    safe_total = g["size"] * g["size"] - g["mines"]
    if len(g["opened"]) >= safe_total:
        g["active"] = False
        bal = await change_balance(uid, g["win"], call.from_user.first_name)
        await send_photo_safe(
            call.message.chat.id, IMG_MINE_WIN,
            f"🎉 <b>Поле пройдено!</b>\nВыигрыш: <b>{fmt(g['win'])} ГРАМ</b>\n\n"
            f"💎 Баланс: <b>{fmt(bal)} ГРАМ</b>",
            delete_msg=call.message,
        )
        await call.answer("Победа!")
        asyncio.create_task(broadcast_news(
            f"💣 Пользователь <b>{call.from_user.first_name or 'Игрок'}</b> прошёл Минное поле и выиграл <b>{fmt(g['win'])} ГРАМ</b>!",
            photo=IMG_MINE_WIN,
            exclude_uid=uid,
        ))
        return
    try:
        await call.message.edit_caption(
            caption=(
                f"💣 <b>Минное поле</b>\n"
                f"Ставка: {fmt(g['bet'])} ГРАМ · Мин: {g['mines']}\n"
                f"Открыто: {len(g['opened'])} / {safe_total}\n"
                f"Выигрыш: <b>{fmt(g['win'])} ГРАМ</b> (×{mult})\n\n"
                "Жми 🔵:"
            ),
            reply_markup=mine_grid_kb(g),
        )
    except Exception:
        await send_photo_safe(
            call.message.chat.id, IMG_MINE,
            f"💣 <b>Минное поле</b>\n"
            f"Ставка: {fmt(g['bet'])} ГРАМ · Мин: {g['mines']}\n"
            f"Открыто: {len(g['opened'])} / {safe_total}\n"
            f"Выигрыш: <b>{fmt(g['win'])} ГРАМ</b> (×{mult})\n\n"
            "Жми 🔵:",
            reply_markup=mine_grid_kb(g),
            delete_msg=call.message,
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
    await send_photo_safe(
        call.message.chat.id, IMG_MINE_WIN,
        f"💰 Забрано <b>{fmt(g['win'])} ГРАМ</b>\n\n💎 Баланс: <b>{fmt(bal)} ГРАМ</b>",
        delete_msg=call.message,
    )
    await call.answer("Забрано")
    if g["win"] >= 1.5:
        asyncio.create_task(broadcast_news(
            f"💣 Пользователь <b>{call.from_user.first_name or 'Игрок'}</b> забрал в Минном поле <b>{fmt(g['win'])} ГРАМ</b>!",
            photo=IMG_MINE_WIN,
            exclude_uid=uid,
        ))


@dp.callback_query(F.data == "noop")
async def cb_noop(call: CallbackQuery):
    await call.answer()


# ─── ГРУППЫ ──────────────────────────────────────────────────
@dp.my_chat_member()
async def on_my_chat_member(event: ChatMemberUpdated):
    chat = event.chat
    old = event.old_chat_member.status
    new = event.new_chat_member.status
    if chat.type not in ("group", "supergroup"):
        return
    if old in ("left", "kicked") and new in ("member", "administrator"):
        await add_chat(chat.id, chat.title or "Группа")
        try:
            await send_photo_safe(
                chat.id, IMG_MAIN,
                "👋 <b>Astra Market</b> на связи!\n\n"
                "Команды:\n"
                "/start — профиль\n"
                "/cases — кейсы\n"
                "/mine — минное поле\n"
                "/inv — инвентарь\n"
                "/top — топ игроков\n"
                "/bonus — бонус\n"
                "/gift — подарить ГРАМ\n"
                "/giftnft — подарить NFT\n"
                "/play — открыть игру",
            )
        except Exception:
            pass
    elif new in ("left", "kicked"):
        await remove_chat(chat.id)


# ─── ЗАПУСК ─────────────────────────────────────────────────
async def on_startup():
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="🎮 Играть", web_app=WebAppInfo(url=WEBAPP_URL))
    )
    await bot.set_my_commands([
        BotCommand(command="start", description="Профиль"),
        BotCommand(command="cases", description="Кейсы"),
        BotCommand(command="mine", description="Минное поле"),
        BotCommand(command="inv", description="Инвентарь"),
        BotCommand(command="top", description="Топ игроков"),
        BotCommand(command="bonus", description="Бонус"),
        BotCommand(command="gift", description="Подарить ГРАМ"),
        BotCommand(command="giftnft", description="Подарить NFT"),
        BotCommand(command="play", description="Открыть игру"),
        BotCommand(command="help", description="Помощь"),
    ])


async def main():
    await on_startup()
    sync_task = asyncio.create_task(periodic_git_sync())
    print("Бот запущен")
    try:
        await asyncio.wait_for(dp.start_polling(bot), timeout=340 * 60)
    except asyncio.TimeoutError:
        print("Завершаем работу по таймеру, сохраняем данные...")
    except Exception as e:
        print("Polling error:", e)
    finally:
        sync_task.cancel()
        try:
            await dp.stop_polling()
        except Exception:
            pass
        await git_commit_data(force=True)


if __name__ == "__main__":
    asyncio.run(main())
