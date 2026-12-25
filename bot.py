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
BOT_TOKEN = "9253824362:AAGh9iEhn-JWkYS4IFGi5Il9szT8FL_0iQA"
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


# ─── ТОЛЬКО NFT КАРТИНКИ ────────────────────────────────────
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


async def add_nft_to_inventory(uid: int, item: dict) -> None:
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        inv = p.get("inventory", [])
        inv.append({"name": item["name"], "slug": item["slug"], "sell": item["sell"]})
        p["inventory"] = inv
        data[str(uid)] = p
        _save_raw(data)


async def register_user(user_id: int, name: str):
    async with _data_lock:
        data = _load_raw()
        key = str(user_id)
        p = _clean_profile(data.get(key))
        if name:
            p["name"] = name
        data[key] = p
        users = data.get("_users")
        if not isinstance(users, dict):
            users = {}
        users[key] = name or p.get("name", "Игрок")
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


# ─── БЕЗОПАСНАЯ ОТПРАВКА NFT-ФОТО ───────────────────────────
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
    "5": {"name": "Кейс 5 (Все NFT)", "price": 3.5, "pool": [
        # Vice Cream
        {"name": "Vice Cream #116662", "type": "nft", "sell": 9, "weight": 2, "slug": "vicecream-116662"},
        {"name": "Vice Cream #34912", "type": "nft", "sell": 8, "weight": 2, "slug": "vicecream-34912"},
        {"name": "Vice Cream #116944", "type": "nft", "sell": 8, "weight": 2, "slug": "vicecream-116944"},
        {"name": "Vice Cream #23722", "type": "nft", "sell": 7, "weight": 2, "slug": "vicecream-23722"},
        {"name": "Vice Cream #115032", "type": "nft", "sell": 6, "weight": 2, "slug": "vicecream-115032"},
        {"name": "Vice Cream #86730", "type": "nft", "sell": 5, "weight": 2, "slug": "vicecream-86730"},
        # CandyCane
        {"name": "CandyCane #91530", "type": "nft", "sell": 12, "weight": 2, "slug": "candycane-91530"},
        {"name": "CandyCane #18422", "type": "nft", "sell": 12, "weight": 2, "slug": "candycane-18422"},
        # HolidayDrink
        {"name": "HolidayDrink #19673", "type": "nft", "sell": 15, "weight": 2, "slug": "holidaydrink-19673"},
        {"name": "HolidayDrink #84346", "type": "nft", "sell": 15, "weight": 2, "slug": "holidaydrink-84346"},
        {"name": "HolidayDrink #16314", "type": "nft", "sell": 15, "weight": 2, "slug": "holidaydrink-16314"},
        # HangingStar
        {"name": "HangingStar #16265", "type": "nft", "sell": 18, "weight": 2, "slug": "hangingstar-16265"},
        {"name": "HangingStar #34800", "type": "nft", "sell": 18, "weight": 2, "slug": "hangingstar-34800"},
        # WinterWreath
        {"name": "WinterWreath #3931", "type": "nft", "sell": 20, "weight": 2, "slug": "winterwreath-3931"},
        {"name": "WinterWreath #17072", "type": "nft", "sell": 20, "weight": 2, "slug": "winterwreath-17072"},
        {"name": "WinterWreath #6388", "type": "nft", "sell": 20, "weight": 2, "slug": "winterwreath-6388"},
        # Fine Pen
        {"name": "Fine Pen #37749", "type": "nft", "sell": 25, "weight": 1, "slug": "finepen-37749"},
        {"name": "Fine Pen #22177", "type": "nft", "sell": 25, "weight": 1, "slug": "finepen-22177"},
        {"name": "Fine Pen #39749", "type": "nft", "sell": 25, "weight": 1, "slug": "finepen-39749"},
        {"name": "Fine Pen #10376", "type": "nft", "sell": 25, "weight": 1, "slug": "finepen-10376"},
        {"name": "Fine Pen #3963", "type": "nft", "sell": 25, "weight": 1, "slug": "finepen-3963"},
        # UFC Strike
        {"name": "UFC Strike #7227", "type": "nft", "sell": 35, "weight": 1, "slug": "ufcstrike-7227"},
        {"name": "UFC Strike #49759", "type": "nft", "sell": 35, "weight": 1, "slug": "ufcstrike-49759"},
        {"name": "UFC Strike #25876", "type": "nft", "sell": 35, "weight": 1, "slug": "ufcstrike-25876"},
        {"name": "UFC Strike #54658", "type": "nft", "sell": 35, "weight": 1, "slug": "ufcstrike-54658"},
        # Lucky Locket
        {"name": "Lucky Locket #33155", "type": "nft", "sell": 45, "weight": 1, "slug": "luckylocket-33155"},
        {"name": "Lucky Locket #9309", "type": "nft", "sell": 45, "weight": 1, "slug": "luckylocket-9309"},
        {"name": "Lucky Locket #18201", "type": "nft", "sell": 45, "weight": 1, "slug": "luckylocket-18201"},
        # Diamond Ring
        {"name": "Diamond Ring #17084", "type": "nft", "sell": 80, "weight": 1, "slug": "diamondring-17084"},
        {"name": "Diamond Ring #26590", "type": "nft", "sell": 80, "weight": 1, "slug": "diamondring-26590"},
        # Rare Bird
        {"name": "Rare Bird #3754", "type": "nft", "sell": 70, "weight": 1, "slug": "rarebird-3754"},
        {"name": "Rare Bird #9842", "type": "nft", "sell": 70, "weight": 1, "slug": "rarebird-9842"},
        # Voodoo Doll
        {"name": "Voodoo Doll #7864", "type": "nft", "sell": 60, "weight": 1, "slug": "voodoodoll-7864"},
        {"name": "Voodoo Doll #16527", "type": "nft", "sell": 60, "weight": 1, "slug": "voodoodoll-16527"},
        # Деньги (высокий вес)
        {"name": "+0,5 ГРАМ", "type": "money", "amount": 0.5, "weight": 80},
        {"name": "+1 ГРАМ", "type": "money", "amount": 1.0, "weight": 60},
        {"name": "+2 ГРАМ", "type": "money", "amount": 2.0, "weight": 40},
        {"name": "+3 ГРАМ", "type": "money", "amount": 3.0, "weight": 25},
        {"name": "+5 ГРАМ", "type": "money", "amount": 5.0, "weight": 12},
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


# ─── PVP ДУЭЛИ (2–4 игрока) ─────────────────────────────────
PVP_ROUNDS = 5
PVP_MAX_PLAYERS = 4
PVP_MIN_PLAYERS = 2
PVP_ROUND_DURATION = random.uniform(10.0, 15.0)

pvp_challenges = {}
pvp_games = {}
_pvp_seq = 0


def _case_value(item: dict) -> float:
    if item.get("type") == "money":
        return float(item.get("amount", 0))
    return float(item.get("sell", 0))


def _pvp_rounds_kb(game_id: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="▶️ Следующий раунд", callback_data=f"pvp_round:{game_id}")
    kb.adjust(1)
    return kb.as_markup()


def _pvp_finish_text(g: dict) -> str:
    players = g["players"]
    lines = ["🏁 <b>Дуэль завершена!</b>", "", "🩸 <b>Шрамы:</b>"]
    ordered = sorted(players, key=lambda p: p["scars"], reverse=True)
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    for i, p in enumerate(ordered):
        m = medals[i] if i < len(medals) else f"{i+1}."
        lines.append(f"{m} <b>{p['name']}</b> — {fmt(p['scars'])}")
    lines.append("")
    top = ordered[0]["scars"]
    winners = [p for p in ordered if abs(p["scars"] - top) < 1e-9]
    bet = g["bet"]
    bank = g["bank"]
    if len(winners) == len(players):
        lines.append("🤝 <b>Полная ничья!</b> Все ставки возвращаются.")
    elif len(winners) == 1:
        w = winners[0]
        lines.append(f"🏆 Победитель: <b>{w['name']}</b>!")
        lines.append(f"Забирает банк: <b>{fmt(bank)} ГРАМ</b>")
    else:
        share = round(bank / len(winners), 2)
        names = ", ".join(f"<b>{w['name']}</b>" for w in winners)
        lines.append(f"🤝 Ничья лидеров: {names}")
        lines.append(f"Банк делится: по <b>{fmt(share)} ГРАМ</b> каждому")
    return "\n".join(lines)


async def _pvp_settle(g: dict):
    if g.get("settled"):
        return
    g["settled"] = True
    players = g["players"]
    bet = g["bet"]
    bank = g["bank"]
    top = max(p["scars"] for p in players)
    winners = [p for p in players if abs(p["scars"] - top) < 1e-9]

    if len(winners) == len(players):
        for p in players:
            await change_balance(p["uid"], bet)
        return
    if len(winners) == 1:
        w = winners[0]
        await change_balance(w["uid"], bank)
        return
    share = round(bank / len(winners), 2)
    for w in winners:
        await change_balance(w["uid"], share)


@dp.message(Command("pvp"))
async def cmd_pvp(message: Message):
    args = message.text.split()
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")

    if len(args) < 2:
        await message.answer(
            "⚔️ <b>PvP-дуэль (2–4 игрока)</b>\n\n"
            "Использование:\n"
            "• Ответь на сообщение игрока и напиши <code>/pvp 5</code> — ставка 5 ГРАМ\n"
            "• <code>/pvp 5 2</code> — ставка 5 ГРАМ, кейс 2\n\n"
            "Чтобы позвать нескольких — ответь на сообщение первого и перечисли "
            "остальных через @username: <code>/pvp 5 @user1 @user2</code>\n"
            "или просто создай дуэль и пусть друзья нажмут «Присоединиться».\n\n"
            "Правила: 5 раундов, каждый открывает кейс. NFT падают в инвентарь. "
            "Кто наберёт больше «шрамов» — забирает банк. При равенстве лидеров банк делится."
        )
        return

    try:
        bet = float(args[1].replace(",", "."))
    except Exception:
        await message.answer("Неверная ставка. Пример: <code>/pvp 5</code>")
        return
    if bet <= 0:
        await message.answer("Ставка должна быть больше 0")
        return

    case_key = None
    if len(args) >= 3 and args[2] in CASES:
        case_key = args[2]
    else:
        case_key = min(CASES.keys(), key=lambda k: abs(CASES[k]["price"] - bet))

    if not message.reply_to_message or not message.reply_to_message.from_user:
        await message.answer("Нужно ответить на сообщение игрока, которого вызываешь")
        return

    target = message.reply_to_message.from_user
    if target.id == message.from_user.id:
        await message.answer("Нельзя вызвать самого себя")
        return
    if target.is_bot:
        await message.answer("Нельзя вызвать бота")
        return

    await register_user(target.id, target.first_name or "Игрок")
    bal = await get_balance(uid)
    if bal < bet:
        await message.answer(f"Недостаточно ГРАМ. Баланс: {fmt(bal)}")
        return
    tbal = await get_balance(target.id)
    if tbal < bet:
        await message.answer(f"У соперника недостаточно ГРАМ ({fmt(tbal)})")
        return

    global _pvp_seq
    _pvp_seq += 1
    cid = f"{int(time.time())}_{_pvp_seq}"
    c = CASES[case_key]

    challenge = {
        "id": cid,
        "creator": uid,
        "creator_name": message.from_user.first_name or "Игрок",
        "bet": bet,
        "case": case_key,
        "chat_id": message.chat.id,
        "max_players": PVP_MAX_PLAYERS,
        "players": {
            str(uid): {
                "uid": uid,
                "name": message.from_user.first_name or "Игрок",
                "status": "accepted",
            }
        },
        "invited": {
            str(target.id): {
                "uid": target.id,
                "name": target.first_name or "Игрок",
                "status": "pending",
            }
        },
        "created": time.time(),
        "started": False,
    }
    pvp_challenges[cid] = challenge

    kb = InlineKeyboardBuilder()
    kb.button(text=f"✅ Присоединиться · {fmt(bet)} ГРАМ", callback_data=f"pvp_join:{cid}")
    kb.button(text="❌ Отклонить", callback_data=f"pvp_decline:{cid}")
    kb.button(text="🚀 Начать дуэль", callback_data=f"pvp_start:{cid}")
    kb.adjust(1)

    await message.answer(
        f"⚔️ <b>Вызов на дуэль!</b>\n\n"
        f"Организатор: <b>{challenge['creator_name']}</b>\n"
        f"Кейс: <b>{c['name']}</b>\n"
        f"Ставка: <b>{fmt(bet)} ГРАМ</b> с каждого\n"
        f"Раундов: <b>{PVP_ROUNDS}</b>\n"
        f"Игроков: до <b>{PVP_MAX_PLAYERS}</b>\n\n"
        f"<b>{target.first_name or 'Игрок'}</b>, присоединяйся!\n"
        f"Можно звать ещё друзей — пусть нажмут «Присоединиться».\n\n"
        f"Победитель забирает банк. NFT из раундов идут в инвентарь.",
        reply_markup=kb.as_markup(),
    )


@dp.callback_query(F.data.startswith("pvp_join:"))
async def cb_pvp_join(call: CallbackQuery):
    cid = call.data.split(":")[1]
    ch = pvp_challenges.get(cid)
    if not ch or ch.get("started"):
        await call.answer("Дуэль уже стартовала или отменена", show_alert=True)
        return
    uid = call.from_user.id
    if str(uid) in ch["players"]:
        await call.answer("Ты уже в дуэли")
        return
    if len(ch["players"]) >= ch["max_players"]:
        await call.answer("Дуэль уже заполнена", show_alert=True)
        return
    bet = ch["bet"]
    bal = await get_balance(uid)
    if bal < bet:
        await call.answer(f"Недостаточно ГРАМ ({fmt(bal)})", show_alert=True)
        return

    name = call.from_user.first_name or "Игрок"
    await register_user(uid, name)
    ch["players"][str(uid)] = {"uid": uid, "name": name, "status": "accepted"}
    if str(uid) in ch.get("invited", {}):
        del ch["invited"][str(uid)]

    names = ", ".join(p["name"] for p in ch["players"].values())
    await call.answer("Ты в дуэли!")
    try:
        await call.message.edit_text(
            f"⚔️ <b>Дуэль собирается</b>\n\n"
            f"Кейс: <b>{CASES[ch['case']]['name']}</b>\n"
            f"Ставка: <b>{fmt(ch['bet'])} ГРАМ</b>\n"
            f"Раундов: <b>{PVP_ROUNDS}</b>\n\n"
            f"👥 Игроки ({len(ch['players'])}/{ch['max_players']}): {names}\n\n"
            f"Ждём ещё игроков или жми «Начать дуэль» (минимум {PVP_MIN_PLAYERS}).",
            reply_markup=call.message.reply_markup,
        )
    except Exception:
        pass


@dp.callback_query(F.data.startswith("pvp_decline:"))
async def cb_pvp_decline(call: CallbackQuery):
    cid = call.data.split(":")[1]
    ch = pvp_challenges.get(cid)
    if not ch or ch.get("started"):
        await call.answer("Дуэль уже стартовала", show_alert=True)
        return
    uid = call.from_user.id
    if uid == ch["creator"]:
        await call.answer("Организатор не может отклонить свою дуэль", show_alert=True)
        return
    ch["players"].pop(str(uid), None)
    ch["invited"].pop(str(uid), None)
    await call.answer("Ты отказался")
    names = ", ".join(p["name"] for p in ch["players"].values())
    try:
        await call.message.edit_text(
            f"⚔️ <b>Дуэль собирается</b>\n\n"
            f"Кейс: <b>{CASES[ch['case']]['name']}</b>\n"
            f"Ставка: <b>{fmt(ch['bet'])} ГРАМ</b>\n\n"
            f"👥 Игроки ({len(ch['players'])}/{ch['max_players']}): {names}",
            reply_markup=call.message.reply_markup,
        )
    except Exception:
        pass


@dp.callback_query(F.data.startswith("pvp_start:"))
async def cb_pvp_start(call: CallbackQuery):
    cid = call.data.split(":")[1]
    ch = pvp_challenges.get(cid)
    if not ch:
        await call.answer("Дуэль не найдена", show_alert=True)
        return
    if ch.get("started"):
        await call.answer("Дуэль уже стартовала", show_alert=True)
        return
    uid = call.from_user.id
    if uid != ch["creator"]:
        await call.answer("Только организатор может начать", show_alert=True)
        return
    players = list(ch["players"].values())
    if len(players) < PVP_MIN_PLAYERS:
        await call.answer(f"Нужно минимум {PVP_MIN_PLAYERS} игрока", show_alert=True)
        return
    if len(players) > PVP_MAX_PLAYERS:
        await call.answer(f"Максимум {PVP_MAX_PLAYERS} игроков", show_alert=True)
        return

    bet = ch["bet"]
    for p in players:
        bal = await get_balance(p["uid"])
        if bal < bet:
            await call.answer(f"У {p['name']} недостаточно ГРАМ", show_alert=True)
            return

    for p in players:
        await change_balance(p["uid"], -bet, p["name"])
    ch["started"] = True

    gid = f"g{int(time.time())}_{random.randint(1000,9999)}"
    g = {
        "id": gid,
        "players": [
            {"uid": p["uid"], "name": p["name"], "scars": 0.0, "nfts": 0}
            for p in players
        ],
        "bet": bet,
        "bank": round(bet * len(players), 2),
        "case": ch["case"],
        "round": 1,
        "settled": False,
        "chat_id": call.message.chat.id,
        "animating": False,
    }
    pvp_games[gid] = g

    names = "\n".join(f"• <b>{p['name']}</b>" for p in g["players"])
    try:
        await call.message.edit_text(
            f"⚔️ <b>Дуэль началась!</b>\n\n"
            f"Кейс: <b>{CASES[g['case']]['name']}</b>\n"
            f"Банк: <b>{fmt(g['bank'])} ГРАМ</b>\n"
            f"Участники:\n{names}\n\n"
            f"Раунд <b>1 / {PVP_ROUNDS}</b> — жми «Следующий раунд».",
            reply_markup=_pvp_rounds_kb(gid),
        )
    except Exception:
        pass
    await call.answer("Дуэль началась!")


async def _pvp_animate_round(game_id: str, game: dict, round_no: int):
    c = CASES[game["case"]]
    pool = c["pool"]
    total = sum(p["weight"] for p in pool)

    chat_id = game["chat_id"]
    try:
        msg = await bot.send_message(
            chat_id,
            f"🎰 <b>Раунд {round_no} / {PVP_ROUNDS}</b>\n\n"
            f"Кейс: <b>{c['name']}</b>\n"
            f"🎡 Крутим рулетку...\n\n"
            f"<code>▱▱▱▱▱▱▱▱▱▱▱▱▱▱</code> 0%"
        )
    except Exception:
        return

    steps = 12
    total_delay = PVP_ROUND_DURATION
    for i in range(steps):
        progress = int((i + 1) / steps * 100)
        bar_len = int(progress / 100 * 14)
        bar = "▰" * bar_len + "▱" * (14 - bar_len)
        r = random.uniform(0, total)
        cur = pool[-1]
        for p in pool:
            r -= p["weight"]
            if r <= 0:
                cur = p
                break
        text = (
            f"🎰 <b>Раунд {round_no} / {PVP_ROUNDS}</b>\n\n"
            f"Кейс: <b>{c['name']}</b>\n"
            f"🎡 Крутим рулетку...\n"
            f"<code>{bar}</code> {progress}%\n\n"
            f"🎁 <b>{cur['name']}</b>"
        )
        try:
            await msg.edit_text(text)
        except Exception:
            pass
        delay = (total_delay / steps) * (1 + i * 0.15)
        await asyncio.sleep(delay)

    game["animating"] = False


@dp.callback_query(F.data.startswith("pvp_round:"))
async def cb_pvp_round(call: CallbackQuery):
    gid = call.data.split(":")[1]
    g = pvp_games.get(gid)
    if not g or g.get("settled"):
        await call.answer("Дуэль уже завершена", show_alert=True)
        return
    uid = call.from_user.id
    if uid not in [p["uid"] for p in g["players"]]:
        await call.answer("Ты не участник этой дуэли", show_alert=True)
        return
    if g["round"] > PVP_ROUNDS:
        await call.answer("Все раунды сыграны", show_alert=True)
        return
    if g.get("animating"):
        await call.answer("Раунд уже идёт", show_alert=True)
        return

    g["animating"] = True
    round_no = g["round"]
    await call.answer("Крутим...")

    await _pvp_animate_round(gid, g, round_no)

    c = CASES[g["case"]]
    lines = [f"🎰 <b>Раунд {round_no} / {PVP_ROUNDS}</b> — результат!",
             f"Кейс: <b>{c['name']}</b>", ""]

    for p in g["players"]:
        prize = pick(c["pool"])
        val = _case_value(prize)
        p["scars"] = round(p["scars"] + val, 2)
        if prize["type"] == "nft":
            p["nfts"] = p.get("nfts", 0) + 1
            await add_nft_to_inventory(p["uid"], prize)
            lines.append(f"👤 <b>{p['name']}</b>: 🎁 {prize['name']} (+{fmt(val)} ГРАМ, NFT в инвентарь)")
        else:
            lines.append(f"👤 <b>{p['name']}</b>: 💰 {prize['name']} (+{fmt(val)})")

    lines.append("")
    lines.append("🩸 <b>Шрамы:</b>")
    ordered = sorted(g["players"], key=lambda x: x["scars"], reverse=True)
    for p in ordered:
        lines.append(f"• <b>{p['name']}</b> — {fmt(p['scars'])}")

    g["round"] += 1

    if g["round"] > PVP_ROUNDS:
        await _pvp_settle(g)
        lines.append("")
        lines.append(_pvp_finish_text(g))
        try:
            await bot.send_message(g["chat_id"], "\n".join(lines))
        except Exception:
            pass
        await call.answer("Дуэль завершена!")
        return

    lines.append("")
    lines.append(f"Дальше: раунд <b>{g['round']} / {PVP_ROUNDS}</b>")
    try:
        await bot.send_message(g["chat_id"], "\n".join(lines), reply_markup=_pvp_rounds_kb(gid))
    except Exception:
        pass
    await call.answer()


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
        f"/pvp — PvP-дуэль (2–4 игрока)\n"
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
    await message.answer(profile_text(p))


@dp.message(Command("cases"))
async def cmd_cases(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    bal = await get_balance(message.from_user.id)
    await message.answer(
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
        await message.answer("🎒 <b>Инвентарь</b>\n\nПока пусто — открой кейс, чтобы получить NFT.")
        return
    lines = ["🎒 <b>Инвентарь</b>\n"]
    for i, item in enumerate(inv[:10]):
        lines.append(f"{i+1}. <b>{item['name']}</b> — {fmt(item['sell'])} ГРАМ")
    lines.append("\nНажми на подарок ниже, чтобы продать:")
    await message.answer("\n".join(lines), reply_markup=inv_kb(p))


@dp.message(Command("mine"))
async def cmd_mine(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    if uid not in mine_settings:
        mine_settings[uid] = {"mines": 5, "bet": 1.0}
    st = mine_settings[uid]
    bal = await get_balance(uid)
    await message.answer(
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
    await message.answer(text)


@dp.message(Command("bonus"))
async def cmd_bonus(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    p = await get_profile(uid)
    if not bonus_available(p):
        await message.answer(
            f"🎁 Бонус ещё не готов.\nОсталось: <b>{fmt_time(bonus_left(p))}</b>\n"
            f"💎 Баланс: <b>{fmt(p.get('balance', 2.5))} ГРАМ</b>"
        )
        return
    p["bonus_last"] = time.time()
    p["balance"] = round(float(p.get("balance", 2.5)) + BONUS_AMOUNT, 2)
    await set_profile(uid, p)
    await message.answer(
        f"🎁 Бонус получен: <b>+{fmt(BONUS_AMOUNT)} ГРАМ</b>\n"
        f"💎 Баланс: <b>{fmt(p['balance'])} ГРАМ</b>"
    )


@dp.message(Command("play"))
async def cmd_play(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    kb = InlineKeyboardBuilder()
    kb.button(text="🎮 Играть", web_app=WebAppInfo(url=WEBAPP_URL))
    await message.answer("🚀 Открываю игру — жми кнопку ниже:", reply_markup=kb.as_markup())


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    await message.answer(
        "<b>Команды:</b>\n"
        "/start — профиль\n"
        "/cases — кейсы\n"
        "/mine — минное поле\n"
        "/pvp — PvP-дуэль (ответь на сообщение + /pvp 5)\n"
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
    await message.answer(
        f"🎁 Подарок отправлен!\n"
        f"Кому: <b>{target.first_name or 'Игрок'}</b>\n"
        f"Сумма: <b>{fmt(amount)} ГРАМ</b>\n"
        f"Твой баланс: <b>{fmt(await get_balance(uid))} ГРАМ</b>"
    )
    try:
        await bot.send_message(
            target.id,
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
    img = nft_image_url(item["slug"])
    link = nft_link(item["slug"])
    await message.answer(
        f"🎁 NFT подарен!\n"
        f"Кому: <b>{target.first_name or 'Игрок'}</b>\n"
        f"Подарок: <b>{item['name']}</b>"
    )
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
        await call.message.edit_text(
            f"🎰 <b>{c['name']}</b>\n\n"
            f"💰 <b>{prize['name']}</b>\nЗачислено на баланс.\n\n"
            f"💎 Баланс: <b>{fmt(bal)} ГРАМ</b>"
        )
        await call.answer("Крутим...")
        asyncio.create_task(broadcast_news(
            f"🎉 Пользователь <b>{player_name}</b> открыл <b>{c['name']}</b> и выиграл <b>{prize['name']}</b>!",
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
    await call.message.edit_text(
        f"💣 <b>Минное поле</b>\n"
        f"Ставка: {fmt(bet)} ГРАМ · Мин: {mines}\n"
        f"Открыто: 0 / {size*size - mines}\n"
        f"Множитель за клетку: ×{step} · Максимум ×{max_m}\n\n"
        "Жми 🔵:",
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
            f"💎 Баланс: <b>{fmt(bal)} ГРАМ</b>",
            reply_markup=mine_grid_kb(g),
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
        await call.message.edit_text(
            f"🎉 <b>Поле пройдено!</b>\nВыигрыш: <b>{fmt(g['win'])} ГРАМ</b>\n\n"
            f"💎 Баланс: <b>{fmt(bal)} ГРАМ</b>"
        )
        await call.answer("Победа!")
        asyncio.create_task(broadcast_news(
            f"💣 Пользователь <b>{call.from_user.first_name or 'Игрок'}</b> прошёл Минное поле и выиграл <b>{fmt(g['win'])} ГРАМ</b>!",
            exclude_uid=uid,
        ))
        return
    await call.message.edit_text(
        f"💣 <b>Минное поле</b>\n"
        f"Ставка: {fmt(g['bet'])} ГРАМ · Мин: {g['mines']}\n"
        f"Открыто: {len(g['opened'])} / {safe_total}\n"
        f"Выигрыш: <b>{fmt(g['win'])} ГРАМ</b> (×{mult})\n\n"
        "Жми 🔵:",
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
        f"💰 Забрано <b>{fmt(g['win'])} ГРАМ</b>\n\n💎 Баланс: <b>{fmt(bal)} ГРАМ</b>"
    )
    await call.answer("Забрано")
    if g["win"] >= 1.5:
        asyncio.create_task(broadcast_news(
            f"💣 Пользователь <b>{call.from_user.first_name or 'Игрок'}</b> забрал в Минном поле <b>{fmt(g['win'])} ГРАМ</b>!",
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
            await bot.send_message(
                chat.id,
                "👋 <b>Astra Market</b> на связи!\n\n"
                "Команды:\n"
                "/start — профиль\n"
                "/cases — кейсы\n"
                "/mine — минное поле\n"
                "/pvp — PvP-дуэль (2–4 игрока)\n"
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
        BotCommand(command="pvp", description="PvP-дуэль (2–4 игрока)"),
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
