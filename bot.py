import asyncio
import os
import json
import random
import time
import re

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
BOT_TOKEN = "8720082091:AAEP70Soz6kMm8hK65R_L6jYKoXZJt2aYzs"
# ⬆⬆⬆ ВСТАВЬ СВОЙ ТОКЕН ⬆⬆⬆

# ⬇⬇⬇ ВПИШИ СВОЙ TELEGRAM ID ⬇⬇⬇
ADMIN_IDS = {8907438590}
# ⬆⬆⬆ ВПИШИ СВОЙ TELEGRAM ID ⬆⬆⬆

WEBAPP_URL = "https://dbezborodov297-hub.github.io/astra-market/?v=3"

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

DATA_FILE = "data.json"
LEADERBOARD_FILE = "leaderboard.json"

BONUS_INTERVAL = 15 * 60
BONUS_AMOUNT = 10.0
START_BALANCE_MIN = 100.0
START_BALANCE_MAX = 100.0
START_TURNOVER = 1000.0

_data_lock = asyncio.Lock()
_dirty = False

giveaways = {}
_giveaway_tasks = {}
_admin_drafts = {}
chicken_games = {}
upg_sessions = {}
pvp_lobbies = {}


# ─── GIT ────────────────────────────────────────────────────
async def _run_git(*args):
    proc = await asyncio.create_subprocess_exec(
        "git", *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    return proc.returncode, out.decode(errors="ignore"), err.decode(errors="ignore")


async def git_pull_data():
    if not os.path.exists(".git") or os.getenv("GITHUB_ACTIONS") != "true":
        return
    try:
        # -X ours: при конфликте в data.json/leaderboard.json
        # побеждает локальная (более свежая) версия
        await _run_git("pull", "--rebase", "-X", "ours", "origin", "main")
    except Exception as e:
        print("git_pull_data error:", e)


async def export_leaderboard():
    data = _load_raw()
    rows = []
    for k, v in data.items():
        if isinstance(v, dict) and not k.startswith("_") and "balance" in v:
            turnover = float(v.get("turnover", 0.0))
            inv = v.get("inventory", [])
            nft_count = len(inv) if isinstance(inv, list) else 0
            try:
                uid_int = int(k)
            except Exception:
                uid_int = None
            equipped = v.get("equipped")
            eq_slug = equipped.get("slug") if isinstance(equipped, dict) else ""
            rows.append({
                "id": uid_int,
                "name": v.get("name", "Игрок"),
                "avatar": v.get("avatar", ""),
                "balance": round(float(v.get("balance", 0)), 2),
                "snowflakes": int(v.get("snowflakes", 0)),
                "level": level_from_turnover(turnover),
                "turnover": round(turnover, 2),
                "nft_count": nft_count,
                "equipped_slug": eq_slug or "",
                "equipped_scale": float(v.get("equipped_scale", 1.0)),
            })
    rows.sort(key=lambda x: x["turnover"], reverse=True)
    try:
        with open(LEADERBOARD_FILE, "w", encoding="utf-8") as f:
            json.dump(rows[:50], f, ensure_ascii=False, indent=2)
    except Exception as e:
        print("export_leaderboard error:", e)


async def git_commit_data(force: bool = False):
    global _dirty
    if not force and not _dirty:
        return

    # всегда обновляем leaderboard.json (и локально, и в Actions)
    try:
        await export_leaderboard()
    except Exception as e:
        print("export_leaderboard error:", e)

    if not os.path.exists(".git") or os.getenv("GITHUB_ACTIONS") != "true":
        _dirty = False
        return

    try:
        await _run_git("config", "user.name", "astra-bot")
        await _run_git("config", "user.email", "bot@astra.local")

        # НЕ делаем pull перед коммитом — локальный data.json самый свежий
        await _run_git("add", DATA_FILE, LEADERBOARD_FILE)
        code, _, _ = await _run_git("diff", "--cached", "--quiet")
        if code != 0:
            await _run_git("commit", "-m", "update data [skip ci]")

        _, branch_out, _ = await _run_git("rev-parse", "--abbrev-ref", "HEAD")
        branch = branch_out.strip() or "main"

        code, out, err = await _run_git("push", "origin", f"HEAD:{branch}")
        if code != 0:
            print("push failed, rebasing with -X ours:", err.strip())
            await _run_git("pull", "--rebase", "-X", "ours", "origin", branch)
            code2, _, err2 = await _run_git("push", "origin", f"HEAD:{branch}")
            if code2 != 0:
                print("push failed again:", err2.strip())

        _dirty = False
    except Exception as e:
        print("git_commit_data error:", e)


async def _sync_now():
    return


async def periodic_git_sync():
    while True:
        await asyncio.sleep(180)
        try:
            # pull убран — он только затирал свежий data.json старым
            await git_commit_data(force=True)
        except Exception as e:
            print("periodic_git_sync error:", e)


# ─── ПРОФИЛЬ ────────────────────────────────────────────────
def _start_balance() -> float:
    return round(random.uniform(START_BALANCE_MIN, START_BALANCE_MAX), 2)


def _default_profile(name: str = "Игрок") -> dict:
    return {
        "name": name,
        "balance": _start_balance(),
        "bonus_last": 0,
        "inventory": [],
        "snowflakes": 0,
        "turnover": START_TURNOVER,
        "avatar": "",
        "equipped": None,
        "equipped_scale": 1.0,
    }


def _clean_profile(rec: dict) -> dict:
    if not isinstance(rec, dict):
        rec = _default_profile()
    rec.setdefault("name", "Игрок")
    if "balance" not in rec:
        rec["balance"] = _start_balance()
    rec.setdefault("bonus_last", 0)
    if not isinstance(rec.get("inventory"), list):
        rec["inventory"] = []
    rec.setdefault("snowflakes", 0)
    rec.setdefault("turnover", START_TURNOVER)
    rec.setdefault("avatar", "")
    rec.setdefault("equipped", None)
    rec.setdefault("equipped_scale", 1.0)
    return rec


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
    return float(get_profile_sync(uid).get("balance", 0.0))


async def change_balance(uid: int, delta: float, name: str = None) -> float:
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        new_bal = round(float(p.get("balance", 0.0)) + delta, 2)
        p["balance"] = new_bal
        if name:
            p["name"] = name
        data[str(uid)] = p
        _save_raw(data)
        return new_bal


async def add_turnover(uid: int, amount: float) -> float:
    if amount <= 0:
        return 0.0
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        p["turnover"] = round(float(p.get("turnover", 0.0)) + float(amount), 2)
        data[str(uid)] = p
        _save_raw(data)
        return p["turnover"]


async def add_snowflakes(uid: int, amount: int) -> int:
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        p["snowflakes"] = int(p.get("snowflakes", 0)) + int(amount)
        data[str(uid)] = p
        _save_raw(data)
        return p["snowflakes"]


async def add_nft_to_inventory(uid: int, item: dict) -> None:
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        inv = p.get("inventory", [])
        inv.append({"name": item["name"], "slug": item["slug"], "sell": item["sell"]})
        p["inventory"] = inv
        data[str(uid)] = p
        _save_raw(data)


async def remove_nft_from_inventory(uid: int, idx: int):
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        inv = p.get("inventory", [])
        if idx < 0 or idx >= len(inv):
            return None
        item = inv.pop(idx)
        p["inventory"] = inv
        data[str(uid)] = p
        _save_raw(data)
        return item


async def equip_nft(uid: int, idx: int):
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        inv = p.get("inventory", [])
        if idx < 0 or idx >= len(inv):
            return None
        item = inv[idx]
        p["equipped"] = {
            "name": item["name"],
            "slug": item["slug"],
            "sell": item.get("sell", 0),
        }
        data[str(uid)] = p
        _save_raw(data)
    try:
        await git_commit_data(force=True)
    except Exception as e:
        print("equip commit error:", e)
    return item


async def unequip_nft(uid: int):
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        eq = p.get("equipped")
        p["equipped"] = None
        data[str(uid)] = p
        _save_raw(data)
    try:
        await git_commit_data(force=True)
    except Exception as e:
        print("unequip commit error:", e)
    return eq


async def register_user(user_id: int, name: str, username: str = None):
    async with _data_lock:
        data = _load_raw()
        key = str(user_id)
        p = _clean_profile(data.get(key))
        if name:
            p["name"] = name
        if username:
            p["avatar"] = f"https://t.me/i/userpic/320/{username}.jpg"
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


# ─── СБРОС СТАТИСТИКИ (ОДИН РАЗ) ───────────────────────────
async def _maybe_reset_v2():
    """Один раз сбрасывает всем оборот до 1000 и баланс до 100."""
    data = _load_raw()
    if data.get("_reset_v2"):
        return
    count = 0
    for k, v in data.items():
        if isinstance(v, dict) and not k.startswith("_") and "balance" in v:
            v["turnover"] = 1000.0
            v["balance"] = 100.0
            v["snowflakes"] = 0
            v["bonus_last"] = 0
            data[k] = v
            count += 1
    data["_reset_v2"] = True
    _save_raw(data)
    print(f"[reset_v2] сброшено у {count} игроков")
    try:
        await git_commit_data(force=True)
    except Exception as e:
        print("reset_v2 commit error:", e)


# ─── УРОВНИ ─────────────────────────────────────────────────
def level_requirement(level: int) -> float:
    if level <= 0:
        return 0.0
    if level == 1:
        return 1200.0
    req = 1200.0
    for i in range(2, level + 1):
        factor = 1.0 + 0.12 * (1.0 - (i - 2) * 0.008)
        req *= factor
    return round(req, 2)


def level_from_turnover(turnover: float) -> int:
    lvl = 1
    total_needed = 0.0
    for i in range(1, 86):
        total_needed += level_requirement(i)
        if turnover >= total_needed:
            lvl = i
        else:
            break
    return lvl


# ─── ОБЩИЕ ──────────────────────────────────────────────────
def _btn(kb: InlineKeyboardBuilder, text: str, callback_data: str = None, url: str = None):
    if callback_data:
        kb.button(text=text, callback_data=callback_data)
    elif url:
        kb.button(text=text, url=url)


def nft_image_url(slug: str) -> str:
    return f"https://nft.fragment.com/gift/{slug.lower()}.medium.jpg"


def nft_link(slug: str) -> str:
    return f"https://t.me/nft/{slug}"


async def fetch_nft_price_stars(slug: str) -> float:
    if not slug:
        return 15.0
    try:
        res = await bot.api.raw("getStarGiftValueInfo", {"gift_id": slug})
        if isinstance(res, dict):
            for key in ("floor_price", "average_price", "last_sale_price", "value"):
                if res.get(key):
                    return round(float(res[key]), 2)
    except Exception as e:
        print("fetch_nft_price_stars raw error:", e)
    base = 15.0
    seed = sum(ord(c) for c in slug.lower())
    return round(base + (seed % 200) / 10.0, 2)


def fmt(n: float) -> str:
    return str(round(n * 100) / 100).replace(".", ",")


def fmt_time(sec: int) -> str:
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def bonus_available(profile: dict) -> bool:
    return (time.time() - float(profile.get("bonus_last", 0))) >= BONUS_INTERVAL


def bonus_left(profile: dict) -> int:
    left = BONUS_INTERVAL - (time.time() - float(profile.get("bonus_last", 0)))
    return max(0, int(left))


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


# ─── КЕЙСЫ ───────────────────────────────────────────────────
CASES = {
    "1": {"name": "Кейс 1", "price": 1.0, "pool": [
        {"name": "Vice Cream #116662", "type": "nft", "sell": 9.9, "weight": 2, "slug": "vicecream-116662"},
        {"name": "Vice Cream #34912", "type": "nft", "sell": 8.8, "weight": 3, "slug": "vicecream-34912"},
        {"name": "Vice Cream #116944", "type": "nft", "sell": 8.8, "weight": 4, "slug": "vicecream-116944"},
        {"name": "Vice Cream #23722", "type": "nft", "sell": 7.7, "weight": 5, "slug": "vicecream-23722"},
        {"name": "Vice Cream #115032", "type": "nft", "sell": 6.6, "weight": 6, "slug": "vicecream-115032"},
        {"name": "Vice Cream #86730", "type": "nft", "sell": 5.5, "weight": 7, "slug": "vicecream-86730"},
        {"name": "+0,33⭐", "type": "money", "amount": 0.33, "weight": 120},
        {"name": "+0,66⭐", "type": "money", "amount": 0.66, "weight": 100},
        {"name": "+1,10⭐", "type": "money", "amount": 1.10, "weight": 70},
    ]},
    "2": {"name": "Кейс 2", "price": 3.0, "pool": [
        {"name": "Lucky Locket #33155", "type": "nft", "sell": 49.5, "weight": 2, "slug": "luckylocket-33155"},
        {"name": "Lucky Locket #9309", "type": "nft", "sell": 49.5, "weight": 3, "slug": "luckylocket-9309"},
        {"name": "Lucky Locket #18201", "type": "nft", "sell": 49.5, "weight": 4, "slug": "luckylocket-18201"},
        {"name": "UFC Strike #7227", "type": "nft", "sell": 38.5, "weight": 5, "slug": "ufcstrike-7227"},
        {"name": "UFC Strike #49759", "type": "nft", "sell": 38.5, "weight": 6, "slug": "ufcstrike-49759"},
        {"name": "UFC Strike #25876", "type": "nft", "sell": 38.5, "weight": 7, "slug": "ufcstrike-25876"},
        {"name": "UFC Strike #54658", "type": "nft", "sell": 38.5, "weight": 8, "slug": "ufcstrike-54658"},
        {"name": "Fine Pen #37749", "type": "nft", "sell": 27.5, "weight": 3, "slug": "finepen-37749"},
        {"name": "Fine Pen #22177", "type": "nft", "sell": 27.5, "weight": 4, "slug": "finepen-22177"},
        {"name": "Fine Pen #39749", "type": "nft", "sell": 27.5, "weight": 5, "slug": "finepen-39749"},
        {"name": "Fine Pen #10376", "type": "nft", "sell": 27.5, "weight": 6, "slug": "finepen-10376"},
        {"name": "Fine Pen #3963", "type": "nft", "sell": 27.5, "weight": 7, "slug": "finepen-3963"},
        {"name": "+3,30⭐", "type": "money", "amount": 3.30, "weight": 120},
        {"name": "+1,65⭐", "type": "money", "amount": 1.65, "weight": 110},
        {"name": "+6,05⭐", "type": "money", "amount": 6.05, "weight": 80},
        {"name": "+1,10⭐", "type": "money", "amount": 1.10, "weight": 140},
    ]},
    "3": {"name": "Кейс 3", "price": 6.0, "pool": [
        {"name": "Diamond Ring #17084", "type": "nft", "sell": 88.0, "weight": 2, "slug": "diamondring-17084"},
        {"name": "Diamond Ring #26590", "type": "nft", "sell": 88.0, "weight": 3, "slug": "diamondring-26590"},
        {"name": "Rare Bird #3754", "type": "nft", "sell": 77.0, "weight": 4, "slug": "rarebird-3754"},
        {"name": "Rare Bird #9842", "type": "nft", "sell": 77.0, "weight": 5, "slug": "rarebird-9842"},
        {"name": "Voodoo Doll #7864", "type": "nft", "sell": 66.0, "weight": 6, "slug": "voodoodoll-7864"},
        {"name": "Voodoo Doll #16527", "type": "nft", "sell": 66.0, "weight": 7, "slug": "voodoodoll-16527"},
        {"name": "+5,50⭐", "type": "money", "amount": 5.50, "weight": 130},
        {"name": "+11,0⭐", "type": "money", "amount": 11.0, "weight": 100},
        {"name": "+16,5⭐", "type": "money", "amount": 16.5, "weight": 70},
    ]},
    "4": {"name": "Кейс 4 (Зимний)", "price": 2.0, "pool": [
        {"name": "CandyCane #91530", "type": "nft", "sell": 13.2, "weight": 2, "slug": "candycane-91530"},
        {"name": "CandyCane #18422", "type": "nft", "sell": 13.2, "weight": 3, "slug": "candycane-18422"},
        {"name": "HolidayDrink #19673", "type": "nft", "sell": 16.5, "weight": 3, "slug": "holidaydrink-19673"},
        {"name": "HolidayDrink #84346", "type": "nft", "sell": 16.5, "weight": 4, "slug": "holidaydrink-84346"},
        {"name": "HolidayDrink #16314", "type": "nft", "sell": 16.5, "weight": 5, "slug": "holidaydrink-16314"},
        {"name": "HangingStar #16265", "type": "nft", "sell": 19.8, "weight": 3, "slug": "hangingstar-16265"},
        {"name": "HangingStar #34800", "type": "nft", "sell": 19.8, "weight": 4, "slug": "hangingstar-34800"},
        {"name": "WinterWreath #3931", "type": "nft", "sell": 22.0, "weight": 3, "slug": "winterwreath-3931"},
        {"name": "WinterWreath #17072", "type": "nft", "sell": 22.0, "weight": 4, "slug": "winterwreath-17072"},
        {"name": "WinterWreath #6388", "type": "nft", "sell": 22.0, "weight": 5, "slug": "winterwreath-6388"},
        {"name": "+4,40⭐", "type": "money", "amount": 4.40, "weight": 100},
        {"name": "+2,20⭐", "type": "money", "amount": 2.20, "weight": 130},
        {"name": "+0,55⭐", "type": "money", "amount": 0.55, "weight": 110},
        {"name": "+2,31⭐", "type": "money", "amount": 2.31, "weight": 130},
    ]},
    "5": {"name": "Кейс 5 (Зима)", "price": 4.0, "pool": [
        {"name": "SnowMittens #12255", "type": "nft", "sell": 26.0, "weight": 1, "slug": "snowmittens-12255"},
        {"name": "SnowMittens #4735", "type": "nft", "sell": 26.0, "weight": 1, "slug": "snowmittens-4735"},
        {"name": "SnowGlobe #47327", "type": "nft", "sell": 34.0, "weight": 1, "slug": "snowglobe-47327"},
        {"name": "SnowGlobe #28159", "type": "nft", "sell": 34.0, "weight": 1, "slug": "snowglobe-28159"},
        {"name": "SnowGlobe #38029", "type": "nft", "sell": 34.0, "weight": 1, "slug": "snowglobe-38029"},
        {"name": "GingerCookie #88091", "type": "nft", "sell": 29.0, "weight": 1, "slug": "gingercookie-88091"},
        {"name": "PartySparkler #9872", "type": "nft", "sell": 24.0, "weight": 1, "slug": "partysparkler-9872"},
        {"name": "HolidayDrink #21582", "type": "nft", "sell": 18.0, "weight": 1, "slug": "holidaydrink-21582"},
        {"name": "+1,10⭐", "type": "money", "amount": 1.10, "weight": 90},
        {"name": "+2,20⭐", "type": "money", "amount": 2.20, "weight": 70},
        {"name": "+4,40⭐", "type": "money", "amount": 4.40, "weight": 45},
        {"name": "+8,80⭐", "type": "money", "amount": 8.80, "weight": 20},
    ]},
    "6": {"name": "Кейс 6 (Премиум)", "price": 150.0, "pool": [
        {"name": "SwissWatch #1161", "type": "nft", "sell": 320.0, "weight": 1, "slug": "swisswatch-1161"},
        {"name": "SwissWatch #16036", "type": "nft", "sell": 320.0, "weight": 1, "slug": "swisswatch-16036"},
        {"name": "SwissWatch #8647", "type": "nft", "sell": 320.0, "weight": 1, "slug": "swisswatch-8647"},
        {"name": "LowRider #17988", "type": "nft", "sell": 260.0, "weight": 1, "slug": "lowrider-17988"},
        {"name": "LowRider #15032", "type": "nft", "sell": 260.0, "weight": 1, "slug": "lowrider-15032"},
        {"name": "LowRider #12176", "type": "nft", "sell": 260.0, "weight": 1, "slug": "lowrider-12176"},
        {"name": "LowRider #4880", "type": "nft", "sell": 260.0, "weight": 1, "slug": "lowrider-4880"},
        {"name": "+30⭐", "type": "money", "amount": 30.0, "weight": 80},
        {"name": "+60⭐", "type": "money", "amount": 60.0, "weight": 55},
        {"name": "+100⭐", "type": "money", "amount": 100.0, "weight": 30},
        {"name": "+200⭐", "type": "money", "amount": 200.0, "weight": 12},
    ]},
}


def _nft_bonus_multiplier(uid: int) -> float:
    profile = get_profile_sync(uid)
    turnover = float(profile.get("turnover", 0.0))
    lvl = level_from_turnover(turnover)
    if 45 <= lvl <= 55:
        return 1.35
    return 1.25


def pick(pool, nft_bonus: float = 1.0):
    adjusted = []
    for p in pool:
        w = p["weight"]
        if p.get("type") == "nft":
            w = w * nft_bonus
        adjusted.append((p, w))
    total = sum(w for _, w in adjusted)
    r = random.uniform(0, total)
    for p, w in adjusted:
        r -= w
        if r <= 0:
            return p
    return adjusted[-1][0]


# ─── КОРОВКА С МАШИНОЙ ──────────────────────────────────────
CHICKEN_DIFFS = {
    "easy": {
        "name": "Легко", "emoji": "🟢",
        "mult": [1.1, 1.25, 1.45, 1.7, 2.0, 2.4, 2.9, 3.5, 4.2, 5.0],
        "base_crash": 0.06, "crash_step": 0.015,
        "max_lanes": 10, "min_bet": 1.0,
    },
    "medium": {
        "name": "Средне", "emoji": "🟡",
        "mult": [1.2, 1.5, 1.9, 2.4, 3.1, 4.0, 5.2, 6.8, 9.0, 12.0],
        "base_crash": 0.12, "crash_step": 0.03,
        "max_lanes": 10, "min_bet": 2.0,
    },
    "hard": {
        "name": "Сложно", "emoji": "🟠",
        "mult": [1.35, 1.8, 2.4, 3.3, 4.5, 6.2, 8.6, 12.0, 17.0, 24.0],
        "base_crash": 0.20, "crash_step": 0.05,
        "max_lanes": 10, "min_bet": 5.0,
    },
    "hardcore": {
        "name": "Хардкор", "emoji": "🔴",
        "mult": [1.5, 2.2, 3.3, 5.0, 7.5, 11.5, 17.5, 27.0, 42.0, 65.0],
        "base_crash": 0.32, "crash_step": 0.08,
        "max_lanes": 10, "min_bet": 10.0,
    },
}


def chicken_kb(gid: str):
    kb = InlineKeyboardBuilder()
    _btn(kb, "🐔 Прыгнуть", callback_data=f"ch_jump:{gid}")
    _btn(kb, "💰 Забрать", callback_data=f"ch_cash:{gid}")
    _btn(kb, "❌ Выйти", callback_data=f"ch_exit:{gid}")
    kb.adjust(1, 1, 1)
    return kb.as_markup()


def chicken_diff_kb(uid: int):
    kb = InlineKeyboardBuilder()
    for key, d in CHICKEN_DIFFS.items():
        _btn(kb, f"{d['emoji']} {d['name']} (от {fmt(d['min_bet'])}⭐)", callback_data=f"ch_diff:{key}")
    kb.adjust(2, 2)
    return kb.as_markup()


def chicken_text(g: dict) -> str:
    diff = CHICKEN_DIFFS[g["diff"]]
    lane = g["lane"]
    bet = g["bet"]
    mult = g["mult"]
    win = round(bet * mult, 2)
    max_lanes = diff["max_lanes"]
    return (
        f"🐄 <b>Коровка на дорожке — {diff['emoji']} {diff['name']}</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"Ставка: <b>{fmt(bet)}⭐</b>\n"
        f"Полоса: <b>{lane} / {max_lanes}</b>\n"
        f"Множитель: <b>×{fmt(mult)}</b>\n"
        f"Потенциальный выигрыш: <b>{fmt(win)}⭐</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"Жми «🐔 Прыгнуть» — коровка перепрыгнет полосу.\n"
        f"В любой момент можно «💰 Забрать».\n"
        f"Машина на полосе = проигрыш."
    )


async def _chicken_anim(call: CallbackQuery, g: dict, diff: dict, will_crash: bool):
    lane = g["lane"] + 1
    if will_crash:
        frames = [
            f"🚗💨  Машина едет по полосе {lane}...\n<code>▱▱▱▱▱▱▱▱▱▱</code>",
            f"🚗💨💨 Машина близко...\n<code>▰▰▰▱▱▱▱▱▱▱</code>",
            f"🚗💨💨💨 Машина прямо перед коровкой!\n<code>▰▰▰▰▰▰▱▱▱▱</code>",
            f"💥 <b>Машина!</b> Коровка не успела перепрыгнуть полосу {lane}.",
        ]
    else:
        frames = [
            f"🚗💨  Машина едет по полосе {lane}...\n<code>▱▱▱▱▱▱▱▱▱▱</code>",
            f"🚗💨💨 Машина проезжает...\n<code>▰▰▰▰▱▱▱▱▱▱</code>",
            f"🚗💨💨💨 Машина проехала!\n<code>▰▰▰▰▰▰▰▱▱▱</code>",
            f"🐄💨 <b>Коровка прыгает!</b> Полоса {lane} пройдена!",
        ]
    for fr in frames:
        try:
            await call.message.edit_text(fr)
        except Exception:
            pass
        await asyncio.sleep(0.45)


@dp.message(Command("chicken"))
async def cmd_chicken(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    args = message.text.split()
    if len(args) < 3:
        await message.answer(
            "🐄 <b>Коровка на дорожке</b>\n\n"
            "Выбери сложность, затем ставку:\n"
            "<code>/chicken easy 5</code> — Легко\n"
            "<code>/chicken medium 5</code> — Средне\n"
            "<code>/chicken hard 5</code> — Сложно\n"
            "<code>/chicken hardcore 5</code> — Хардкор\n\n"
            "Чем сложнее — тем выше множитель, но выше шанс попасть на машину.",
            reply_markup=chicken_diff_kb(uid),
        )
        return
    diff_key = args[1].lower()
    if diff_key not in CHICKEN_DIFFS:
        await message.answer("Неверная сложность. Доступно: easy, medium, hard, hardcore")
        return
    diff = CHICKEN_DIFFS[diff_key]
    try:
        bet = float(args[2].replace(",", "."))
    except Exception:
        await message.answer("Неверная ставка. Пример: <code>/chicken medium 5</code>")
        return
    if bet < diff["min_bet"]:
        await message.answer(f"Минимальная ставка для «{diff['name']}» — {fmt(diff['min_bet'])}⭐")
        return
    bal = await get_balance(uid)
    if bal < bet:
        await message.answer(f"Недостаточно ⭐. Баланс: {fmt(bal)}⭐")
        return
    await change_balance(uid, -bet)
    gid = f"ch{int(time.time())}_{random.randint(100,999)}"
    g = {
        "id": gid, "uid": uid, "name": message.from_user.first_name or "Игрок",
        "bet": bet, "lane": 0, "mult": 1.0, "diff": diff_key,
        "finished": False, "won": False,
    }
    chicken_games[gid] = g
    await message.answer(chicken_text(g), reply_markup=chicken_kb(gid))


@dp.callback_query(F.data.startswith("ch_diff:"))
async def cb_ch_diff(call: CallbackQuery):
    key = call.data.split(":")[1]
    if key not in CHICKEN_DIFFS:
        await call.answer("Ошибка", show_alert=True)
        return
    diff = CHICKEN_DIFFS[key]
    await call.answer()
    await call.message.answer(
        f"Выбрана сложность: <b>{diff['emoji']} {diff['name']}</b>\n"
        f"Мин. ставка: <b>{fmt(diff['min_bet'])}⭐</b>\n\n"
        f"Напиши: <code>/chicken {key} 5</code> (5 — твоя ставка)"
    )


@dp.callback_query(F.data.startswith("ch_jump:"))
async def cb_ch_jump(call: CallbackQuery):
    gid = call.data.split(":")[1]
    g = chicken_games.get(gid)
    if not g or g.get("finished"):
        await call.answer("Игра завершена", show_alert=True)
        return
    diff = CHICKEN_DIFFS[g["diff"]]
    if g["lane"] >= diff["max_lanes"]:
        await call.answer("Дошёл до конца — забирай выигрыш!", show_alert=True)
        return
    crash_chance = diff["base_crash"] + g["lane"] * diff["crash_step"]
    will_crash = random.random() < crash_chance

    await call.answer("Машина едет...")
    await _chicken_anim(call, g, diff, will_crash)

    if will_crash:
        g["finished"] = True
        g["won"] = False
        await call.message.edit_text(
            f"💥 <b>Машина!</b>\n\n"
            f"Коровка не перепрыгнула полосу {g['lane'] + 1}.\n"
            f"Ставка <b>{fmt(g['bet'])}⭐</b> потеряна.\n"
            f"Сложность: <b>{diff['name']}</b>",
            reply_markup=InlineKeyboardBuilder().as_markup(),
        )
        return

    g["lane"] += 1
    g["mult"] = diff["mult"][g["lane"] - 1]
    await call.message.edit_text(chicken_text(g), reply_markup=chicken_kb(gid))


@dp.callback_query(F.data.startswith("ch_cash:"))
async def cb_ch_cash(call: CallbackQuery):
    gid = call.data.split(":")[1]
    g = chicken_games.get(gid)
    if not g or g.get("finished"):
        await call.answer("Игра завершена", show_alert=True)
        return
    if g["lane"] == 0:
        await call.answer("Ты ещё не перепрыгнул ни одной полосы", show_alert=True)
        return
    g["finished"] = True
    g["won"] = True
    win = round(g["bet"] * g["mult"], 2)
    await change_balance(g["uid"], win, g["name"])
    await add_turnover(g["uid"], g["bet"])
    diff = CHICKEN_DIFFS[g["diff"]]
    await call.message.edit_text(
        f"💰 <b>Забрано!</b>\n\n"
        f"Сложность: <b>{diff['name']}</b>\n"
        f"Полос: <b>{g['lane']}</b> · Множитель: <b>×{fmt(g['mult'])}</b>\n"
        f"Выигрыш: <b>{fmt(win)}⭐</b>",
        reply_markup=InlineKeyboardBuilder().as_markup(),
    )
    await call.answer(f"+{fmt(win)}⭐!")


@dp.callback_query(F.data.startswith("ch_exit:"))
async def cb_ch_exit(call: CallbackQuery):
    gid = call.data.split(":")[1]
    g = chicken_games.get(gid)
    if not g or g.get("finished"):
        await call.answer("Игра завершена", show_alert=True)
        return
    g["finished"] = True
    g["won"] = False
    await call.message.edit_text(
        f"❌ <b>Выход</b>\n\nСтавка <b>{fmt(g['bet'])}⭐</b> потеряна.",
        reply_markup=InlineKeyboardBuilder().as_markup(),
    )
    await call.answer("Вышел")


# ─── PVP ЛОББИ ──────────────────────────────────────────────
PVP_LOBBY_SECONDS = 60
PVP_MIN_PLAYERS = 2
PVP_MAX_PLAYERS = 5
PVP_ROUNDS = 5
PVP_ROUND_DURATION = 4.5
pvp_games = {}
_pvp_seq = 0


def pvp_lobby_kb(lid: str):
    kb = InlineKeyboardBuilder()
    _btn(kb, "✅ Присоединиться", callback_data=f"pvp_join:{lid}")
    _btn(kb, "🚀 Начать (если ≥2)", callback_data=f"pvp_start:{lid}")
    _btn(kb, "❌ Отменить", callback_data=f"pvp_cancel:{lid}")
    kb.adjust(1, 1, 1)
    return kb.as_markup()


def pvp_lobby_text(lb: dict, left: int = 0) -> str:
    players = lb["players"]
    bet = lb["bet"]
    bank = round(bet * len(players), 2)
    lines = [
        "⚔️ <b>PvP-дуэль</b>",
        "━━━━━━━━━━━━━━",
        f"Кейс: <b>{CASES[lb['case']]['name']}</b>",
        f"Ставка: <b>{fmt(bet)}⭐</b> с каждого",
        f"Игроков: <b>{len(players)} / {PVP_MAX_PLAYERS}</b>",
        f"Банк: <b>{fmt(bank)}⭐</b>",
        f"⏳ Набор: <b>{left} сек</b>" if not lb.get("started") else "",
        "",
        "👥 <b>Участники:</b>",
    ]
    for p in players:
        lines.append(f"• <b>{p['name']}</b>")
    if not lb.get("started"):
        lines.append("")
        lines.append("Жми «✅ Присоединиться» или «🚀 Начать» (минимум 2).")
        lines.append("Набор закроется через 1 минуту, сообщение исчезнет.")
    return "\n".join(l for l in lines if l is not None)


def _pvp_multiplier(scars: float) -> float:
    if scars >= 350: return 6.0
    if scars >= 200: return 5.0
    if scars >= 120: return 4.2
    if scars >= 80: return 3.4
    if scars >= 50: return 2.8
    if scars >= 30: return 2.2
    return 1.0


def _case_value(item: dict) -> float:
    if item.get("type") == "money":
        return float(item.get("amount", 0))
    return float(item.get("sell", 0))


def _pvp_finish_text(g: dict) -> str:
    players = g["players"]
    ordered = sorted(players, key=lambda p: p["scars"], reverse=True)
    lines = ["🏁 <b>Дуэль завершена!</b>", "", "🩸 <b>Шрамы:</b>"]
    for i, p in enumerate(ordered, 1):
        lines.append(f"{i}. <b>{p['name']}</b> — {fmt(p['scars'])}⭐")
    lines.append("")
    top = ordered[0]["scars"]
    winners = [p for p in ordered if abs(p["scars"] - top) < 1e-9]
    bet = g["bet"]
    bank = g["bank"]
    if len(winners) == len(players):
        lines.append("🤝 <b>Ничья!</b> Ставки возвращаются.")
    elif len(winners) == 1:
        w = winners[0]
        mult = _pvp_multiplier(w["scars"])
        payout = round(bank * mult, 2)
        lines.append(f"🏆 Победитель: <b>{w['name']}</b>!")
        lines.append(f"🩸 Шрамы: <b>{fmt(w['scars'])}⭐</b> → <b>×{fmt(mult)}</b>")
        lines.append(f"💰 Получает: <b>{fmt(payout)}⭐</b>")
    else:
        share = round(bank / len(winners), 2)
        lines.append(f"🤝 Ничья лидеров: по <b>{fmt(share)}⭐</b> каждому")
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
        mult = _pvp_multiplier(w["scars"])
        payout = round(bank * mult, 2)
        await change_balance(w["uid"], payout)
        return
    share = round(bank / len(winners), 2)
    for w in winners:
        await change_balance(w["uid"], share)


async def _pvp_lobby_timer(lid: str):
    lb = pvp_lobbies.get(lid)
    if not lb:
        return
    start_ts = time.time()
    last_edit = 0
    while time.time() - start_ts < PVP_LOBBY_SECONDS:
        if lid not in pvp_lobbies or lb.get("started"):
            return
        left = int(PVP_LOBBY_SECONDS - (time.time() - start_ts))
        if left <= 0:
            break
        if time.time() - last_edit >= 3:
            last_edit = time.time()
            try:
                await bot.edit_message_text(
                    pvp_lobby_text(lb, left),
                    chat_id=lb["chat_id"],
                    message_id=lb["message_id"],
                    reply_markup=pvp_lobby_kb(lid),
                )
            except Exception:
                pass
        await asyncio.sleep(1)

    if lid not in pvp_lobbies or lb.get("started"):
        return
    try:
        await bot.delete_message(lb["chat_id"], lb["message_id"])
    except Exception:
        pass
    if len(lb["players"]) < PVP_MIN_PLAYERS:
        pvp_lobbies.pop(lid, None)
        try:
            await bot.send_message(lb["chat_id"], "⏰ Набор не собрал 2 игрока — дуэль отменена.")
        except Exception:
            pass
        return
    await _start_pvp_game(lid)


async def _start_pvp_game(lid: str):
    lb = pvp_lobbies.get(lid)
    if not lb or lb.get("started"):
        return
    players = list(lb["players"].values())
    bet = lb["bet"]
    for p in players:
        bal = await get_balance(p["uid"])
        if bal < bet:
            try:
                await bot.send_message(lb["chat_id"], f"❌ У {p['name']} недостаточно ⭐ — дуэль отменена.")
            except Exception:
                pass
            pvp_lobbies.pop(lid, None)
            return
    for p in players:
        await change_balance(p["uid"], -bet, p["name"])
        await add_turnover(p["uid"], bet)
    lb["started"] = True

    global _pvp_seq
    _pvp_seq += 1
    gid = f"g{int(time.time())}_{_pvp_seq}"
    g = {
        "id": gid,
        "players": [{"uid": p["uid"], "name": p["name"], "scars": 0.0, "nfts": 0} for p in players],
        "bet": bet,
        "bank": round(bet * len(players), 2),
        "case": lb["case"],
        "round": 1,
        "settled": False,
        "chat_id": lb["chat_id"],
        "animating": False,
        "is_bot_game": lb.get("is_bot_game", False),
    }
    pvp_games[gid] = g
    pvp_lobbies.pop(lid, None)
    try:
        await bot.delete_message(lb["chat_id"], lb["message_id"])
    except Exception:
        pass
    names = "\n".join(f"• <b>{p['name']}</b>" for p in g["players"])
    kb = InlineKeyboardBuilder()
    _btn(kb, "▶️ Следующий раунд", callback_data=f"pvp_round:{gid}")
    kb.adjust(1)
    await bot.send_message(
        lb["chat_id"],
        f"⚔️ <b>Дуэль началась!</b>\n\n"
        f"Кейс: <b>{CASES[g['case']]['name']}</b>\n"
        f"Банк: <b>{fmt(g['bank'])}⭐</b>\n"
        f"Участники:\n{names}\n\n"
        f"Раунд <b>1 / {PVP_ROUNDS}</b> — жми «Следующий раунд».",
        reply_markup=kb.as_markup(),
    )
    await _sync_now()


@dp.message(Command("pvp"))
async def cmd_pvp(message: Message):
    global _pvp_seq
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    args = message.text.split()
    if len(args) < 2:
        await message.answer(
            "⚔️ <b>PvP-дуэль (2–5 игроков)</b>\n\n"
            "Использование:\n"
            "• Ответь на сообщение игрока и напиши <code>/pvp 5</code> — ставка 5⭐\n"
            "• <code>/pvp 5 2</code> — ставка 5⭐, кейс 2\n"
            "• <code>/pvp 5 bot</code> — играть против бота\n\n"
            "Набор в игру — <b>1 минута</b>, потом сообщение исчезает.\n"
            "Минимум 2 игрока. Максимум 5.\n"
            "Победитель получает банк × множитель от шрамов."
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
    elif len(args) >= 3 and args[2].lower() == "bot":
        case_key = min(CASES.keys(), key=lambda k: abs(CASES[k]["price"] - bet))
    else:
        case_key = min(CASES.keys(), key=lambda k: abs(CASES[k]["price"] - bet))

    is_bot_game = (len(args) >= 3 and args[2].lower() == "bot")

    if is_bot_game:
        target = None
    else:
        if not message.reply_to_message or not message.reply_to_message.from_user:
            await message.answer("Нужно ответить на сообщение игрока, которого вызываешь. Или напиши <code>/pvp 5 bot</code> для игры с ботом.")
            return
        target = message.reply_to_message.from_user
        if target.id == message.from_user.id:
            await message.answer("Нельзя вызвать самого себя")
            return
        if target.is_bot:
            await message.answer("Нельзя вызвать бота. Для игры с ботом напиши <code>/pvp 5 bot</code>.")
            return

    bal = await get_balance(uid)
    if bal < bet:
        await message.answer(f"Недостаточно ⭐. Баланс: {fmt(bal)}⭐")
        return

    _pvp_seq += 1
    lid = f"pvp{int(time.time())}_{_pvp_seq}"
    players = {
        str(uid): {"uid": uid, "name": message.from_user.first_name or "Игрок"}
    }
    if is_bot_game:
        bot_uid = -1
        players[str(bot_uid)] = {"uid": bot_uid, "name": "🤖 Bot", "is_bot": True}

    lb = {
        "id": lid,
        "chat_id": message.chat.id,
        "message_id": None,
        "creator": uid,
        "bet": bet,
        "case": case_key,
        "players": players,
        "created": time.time(),
        "started": False,
        "is_bot_game": is_bot_game,
    }
    pvp_lobbies[lid] = lb

    sent = await message.answer(pvp_lobby_text(lb, PVP_LOBBY_SECONDS), reply_markup=pvp_lobby_kb(lid))
    lb["message_id"] = sent.message_id
    asyncio.create_task(_pvp_lobby_timer(lid))


@dp.callback_query(F.data.startswith("pvp_join:"))
async def cb_pvp_join(call: CallbackQuery):
    lid = call.data.split(":")[1]
    lb = pvp_lobbies.get(lid)
    if not lb or lb.get("started"):
        await call.answer("Дуэль уже стартовала или отменена", show_alert=True)
        return
    uid = call.from_user.id
    if str(uid) in lb["players"]:
        await call.answer("Ты уже в дуэли")
        return
    if len(lb["players"]) >= PVP_MAX_PLAYERS:
        await call.answer("Дуэль заполнена (макс. 5)", show_alert=True)
        return
    bal = await get_balance(uid)
    if bal < lb["bet"]:
        await call.answer(f"Недостаточно ⭐ ({fmt(bal)}⭐)", show_alert=True)
        return
    name = call.from_user.first_name or "Игрок"
    await register_user(uid, name, call.from_user.username)
    lb["players"][str(uid)] = {"uid": uid, "name": name}
    await call.answer("Ты в дуэли!")
    try:
        await call.message.edit_text(
            pvp_lobby_text(lb, PVP_LOBBY_SECONDS),
            reply_markup=pvp_lobby_kb(lid),
        )
    except Exception:
        pass


@dp.callback_query(F.data.startswith("pvp_start:"))
async def cb_pvp_start(call: CallbackQuery):
    lid = call.data.split(":")[1]
    lb = pvp_lobbies.get(lid)
    if not lb or lb.get("started"):
        await call.answer("Дуэль уже стартовала", show_alert=True)
        return
    if call.from_user.id != lb["creator"]:
        await call.answer("Только создатель может начать", show_alert=True)
        return
    if len(lb["players"]) < PVP_MIN_PLAYERS:
        await call.answer("Нужно минимум 2 игрока", show_alert=True)
        return
    await call.answer("Дуэль начинается!")
    await _start_pvp_game(lid)


@dp.callback_query(F.data.startswith("pvp_cancel:"))
async def cb_pvp_cancel(call: CallbackQuery):
    lid = call.data.split(":")[1]
    lb = pvp_lobbies.get(lid)
    if not lb or lb.get("started"):
        await call.answer("Нельзя отменить", show_alert=True)
        return
    if call.from_user.id != lb["creator"]:
        await call.answer("Только создатель может отменить", show_alert=True)
        return
    pvp_lobbies.pop(lid, None)
    await call.answer("Отменено")
    try:
        await call.message.edit_text("❌ Дуэль отменена.")
    except Exception:
        pass


async def _pvp_animate_round(game_id: str, game: dict, round_no: int):
    c = CASES[game["case"]]
    try:
        msg = await bot.send_message(
            game["chat_id"],
            f"🎰 <b>Раунд {round_no} / {PVP_ROUNDS}</b>\n\n"
            f"Кейс: <b>{c['name']}</b>\n"
            f"🎡 Крутим рулетку...\n\n"
            f"<code>▱▱▱▱▱▱▱▱▱▱▱▱▱▱</code> 0%"
        )
    except Exception:
        return
    steps = 4
    total_delay = PVP_ROUND_DURATION
    for i in range(steps):
        progress = int((i + 1) / steps * 100)
        bar_len = int(progress / 100 * 14)
        bar = "▰" * bar_len + "▱" * (14 - bar_len)
        try:
            await msg.edit_text(
                f"🎰 <b>Раунд {round_no} / {PVP_ROUNDS}</b>\n\n"
                f"Кейс: <b>{c['name']}</b>\n"
                f"🎡 Крутим рулетку...\n"
                f"<code>{bar}</code> {progress}%"
            )
        except Exception:
            pass
        await asyncio.sleep(total_delay / steps)
    game["animating"] = False
    try:
        await msg.delete()
    except Exception:
        pass


@dp.callback_query(F.data.startswith("pvp_round:"))
async def cb_pvp_round(call: CallbackQuery):
    gid = call.data.split(":")[1]
    g = pvp_games.get(gid)
    if not g or g.get("settled"):
        await call.answer("Дуэль уже завершена", show_alert=True)
        return
    uid = call.from_user.id
    if uid not in [p["uid"] for p in g["players"]]:
        await call.answer("Ты не участник", show_alert=True)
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
    lines = [f"🎰 <b>Раунд {round_no} / {PVP_ROUNDS}</b> — результат!", f"Кейс: <b>{c['name']}</b>", ""]
    for p in g["players"]:
        if p.get("is_bot"):
            nft_bonus = 1.25
        else:
            nft_bonus = _nft_bonus_multiplier(p["uid"])
        prize = pick(c["pool"], nft_bonus)
        val = _case_value(prize)
        p["scars"] = round(p["scars"] + val, 2)
        if prize["type"] == "nft":
            p["nfts"] = p.get("nfts", 0) + 1
            if not p.get("is_bot"):
                await add_nft_to_inventory(p["uid"], prize)
            lines.append(f"👤 <b>{p['name']}</b>: 🎁 {prize['name']} (+{fmt(val)}⭐)")
        else:
            lines.append(f"👤 <b>{p['name']}</b>: 💰 {prize['name']} (+{fmt(val)}⭐)")
    lines.append("")
    lines.append("🩸 <b>Шрамы:</b>")
    ordered = sorted(g["players"], key=lambda x: x["scars"], reverse=True)
    for p in ordered:
        lines.append(f"• <b>{p['name']}</b> — {fmt(p['scars'])}⭐")
    g["round"] += 1

    if g["round"] > PVP_ROUNDS:
        await _pvp_settle(g)
        await _sync_now()
        lines.append("")
        lines.append(_pvp_finish_text(g))
        kb = InlineKeyboardBuilder().as_markup()
        try:
            await bot.send_message(g["chat_id"], "\n".join(lines), reply_markup=kb)
        except Exception:
            pass
        await call.answer("Дуэль завершена!")
        return

    kb = InlineKeyboardBuilder()
    _btn(kb, "▶️ Следующий раунд", callback_data=f"pvp_round:{gid}")
    kb.adjust(1)
    lines.append("")
    lines.append(f"Дальше: раунд <b>{g['round']} / {PVP_ROUNDS}</b>")
    try:
        await bot.send_message(g["chat_id"], "\n".join(lines), reply_markup=kb.as_markup())
    except Exception:
        pass
    await call.answer()


# ─── АПГРЕЙД ────────────────────────────────────────────────
def upg_chance(bet_val: float, target_val: float) -> float:
    if bet_val <= 0 or target_val <= 0:
        return 0.0
    if target_val <= bet_val:
        return 0.0
    return min(0.95, max(0.01, bet_val / target_val))


def upg_main_kb(uid: int):
    kb = InlineKeyboardBuilder()
    _btn(kb, "⭐ Ставка: звёзды", callback_data="upg_stake:stars")
    _btn(kb, "🎁 Ставка: NFT", callback_data="upg_stake:nft")
    _btn(kb, "🎯 Цель: звёзды", callback_data="upg_target:stars")
    _btn(kb, "🎁 Цель: NFT", callback_data="upg_target:nft")
    _btn(kb, "🎡 Крутить", callback_data="upg_spin")
    kb.adjust(2, 2, 1)
    return kb.as_markup()


def upg_text(uid: int) -> str:
    st = upg_sessions.get(uid)
    if not st:
        return (
            "🎡 <b>Улучшение</b>\n\n"
            "Выбери, что ставишь (⭐ или NFT) и на что хочешь улучшить.\n"
            "Шанс считается автоматически: чем больше хочешь получить — тем ниже шанс."
        )
    stake_type = st.get("stake_type")
    stake_val = st.get("stake_val", 0)
    target_type = st.get("target_type")
    target_val = st.get("target_val", 0)
    chance = upg_chance(stake_val, target_val)
    lines = ["🎡 <b>Улучшение</b>", ""]
    lines.append(f"Ставка: <b>{stake_type or '-'}</b> {fmt(stake_val) if stake_type == 'stars' else ''}")
    lines.append(f"Цель: <b>{target_type or '-'}</b> {fmt(target_val) if target_type == 'stars' else ''}")
    lines.append(f"🎯 Шанс: <b>{round(chance * 100)}%</b>")
    return "\n".join(lines)


@dp.message(Command("upgrade"))
async def cmd_upgrade(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    upg_sessions.setdefault(uid, {})
    await message.answer(upg_text(uid), reply_markup=upg_main_kb(uid))


@dp.callback_query(F.data.startswith("upg_stake:"))
async def cb_upg_stake(call: CallbackQuery):
    uid = call.from_user.id
    kind = call.data.split(":")[1]
    upg_sessions.setdefault(uid, {})["stake_type"] = kind
    if kind == "stars":
        await call.message.edit_text(
            "⭐ <b>Введи сумму ставки в звёздах</b> (например 5):\n"
            "Просто напиши число в чат.",
            reply_markup=InlineKeyboardBuilder().as_markup(),
        )
    else:
        p = await get_profile(uid)
        inv = p.get("inventory", [])
        if not inv:
            await call.answer("Нет NFT в инвентаре", show_alert=True)
            return
        kb = InlineKeyboardBuilder()
        for i, item in enumerate(inv[:10]):
            _btn(kb, f"🎁 {item['name']} ({fmt(item['sell'])}⭐)", callback_data=f"upg_pick_nft:{i}")
        kb.adjust(1)
        await call.message.edit_text("🎁 <b>Выбери NFT для ставки:</b>", reply_markup=kb.as_markup())
    await call.answer()


@dp.callback_query(F.data.startswith("upg_pick_nft:"))
async def cb_upg_pick_nft(call: CallbackQuery):
    uid = call.from_user.id
    idx = int(call.data.split(":")[1])
    p = await get_profile(uid)
    inv = p.get("inventory", [])
    if idx < 0 or idx >= len(inv):
        await call.answer("Нет такого NFT", show_alert=True)
        return
    item = inv[idx]
    st = upg_sessions.setdefault(uid, {})
    st["stake_type"] = "nft"
    st["stake_idx"] = idx
    st["stake_val"] = float(item.get("sell", 0))
    await call.answer("NFT выбран")
    await call.message.edit_text(
        upg_text(uid) + "\n\nТеперь выбери цель:",
        reply_markup=upg_main_kb(uid),
    )


@dp.callback_query(F.data.startswith("upg_target:"))
async def cb_upg_target(call: CallbackQuery):
    uid = call.from_user.id
    kind = call.data.split(":")[1]
    upg_sessions.setdefault(uid, {})["target_type"] = kind
    if kind == "stars":
        await call.message.edit_text(
            "🎯 <b>Введи желаемую сумму в звёздах</b> (например 20):\n"
            "Просто напиши число в чат."
        )
    else:
        await call.message.edit_text("🎁 <b>Введи название NFT-цели</b> (текстом):")
    await call.answer()


@dp.message(F.text.regexp(r"^\d+([.,]\d+)?$"))
async def msg_upg_value(message: Message):
    uid = message.from_user.id
    st = upg_sessions.get(uid)
    if not st:
        return
    val = float(message.text.replace(",", "."))
    if st.get("stake_type") == "stars" and "stake_val" not in st:
        st["stake_val"] = val
    elif st.get("target_type") == "stars":
        st["target_val"] = val
    else:
        return
    chance = upg_chance(st.get("stake_val", 0), st.get("target_val", 0))
    await message.answer(
        upg_text(uid) + f"\n\n🎯 Шанс: <b>{round(chance * 100)}%</b>",
        reply_markup=upg_main_kb(uid),
    )


@dp.callback_query(F.data == "upg_spin")
async def cb_upg_spin(call: CallbackQuery):
    uid = call.from_user.id
    st = upg_sessions.get(uid)
    if not st or "stake_val" not in st or "target_val" not in st:
        await call.answer("Сначала настрой ставку и цель: /upgrade", show_alert=True)
        return
    stake_val = float(st.get("stake_val", 0))
    target_val = float(st.get("target_val", 0))
    chance = upg_chance(stake_val, target_val)
    if chance <= 0:
        await call.answer("Шанс 0% — увеличь цель или уменьши ставку", show_alert=True)
        return

    if st.get("stake_type") == "stars":
        bal = await get_balance(uid)
        if bal < stake_val:
            await call.answer("Недостаточно ⭐", show_alert=True)
            return
        await change_balance(uid, -stake_val)
        await add_turnover(uid, stake_val)
    else:
        item = await remove_nft_from_inventory(uid, int(st.get("stake_idx", -1)))
        if not item:
            await call.answer("NFT не найден", show_alert=True)
            return

    frames = ["🎡", "🎢", "🎠", "🎡", "🎢"]
    for fr in frames:
        try:
            await call.message.edit_text(
                f"🎡 <b>Крутим...</b>\n\nШанс: <b>{round(chance * 100)}%</b>\n{fr}",
            )
            await asyncio.sleep(0.35)
        except Exception:
            pass

    win = random.random() < chance
    if win:
        if st.get("target_type") == "stars":
            await change_balance(uid, target_val)
        else:
            try:
                await call.message.answer("🎁 Ты улучшил NFT до цели!")
            except Exception:
                pass
    await call.message.edit_text(
        f"🎡 <b>Улучшение</b>\n\n"
        f"Шанс: <b>{round(chance * 100)}%</b>\n"
        f"Результат: <b>{'Победа! 🎉' if win else 'Проигрыш 😔'}</b>"
    )
    await call.answer("Готово!")


# ─── ИНВЕНТАРЬ: НАДЕТЬ / ПРОДАТЬ ────────────────────────────
def inv_kb(profile: dict):
    kb = InlineKeyboardBuilder()
    inv = profile.get("inventory", [])
    eq = profile.get("equipped")
    eq_slug = eq.get("slug") if isinstance(eq, dict) else None

    for i, item in enumerate(inv[:10]):
        mark = "✅ " if item.get("slug") == eq_slug else ""
        _btn(kb, f"{mark}🎁 {item['name']} — {fmt(item['sell'])}⭐", callback_data=f"inv_item:{i}")

    if eq:
        _btn(kb, "🛑 Снять надетый NFT", callback_data="unequip")
    if inv:
        _btn(kb, f"💸 Продать все ({len(inv)})", callback_data="sell_all")
    kb.adjust(1)
    return kb.as_markup()


def inv_item_kb(profile: dict, idx: int):
    kb = InlineKeyboardBuilder()
    inv = profile.get("inventory", [])
    eq = profile.get("equipped")
    eq_slug = eq.get("slug") if isinstance(eq, dict) else None
    item = inv[idx] if 0 <= idx < len(inv) else None

    if item and item.get("slug") != eq_slug:
        _btn(kb, "👕 Надеть", callback_data=f"equip:{idx}")
    if item and item.get("slug") == eq_slug:
        _btn(kb, "🛑 Снять", callback_data="unequip")
    if item:
        _btn(kb, f"💰 Продать за {fmt(item['sell'])}⭐", callback_data=f"sell_inv:{idx}")
    _btn(kb, "⬅️ К инвентарю", callback_data="inv_back")
    kb.adjust(1)
    return kb.as_markup()


@dp.message(Command("inv"))
async def cmd_inv(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    p = await get_profile(uid)
    inv = p.get("inventory", [])
    if not inv:
        await message.answer("🎒 <b>Инвентарь</b>\n\nПока пусто — открой кейс, чтобы получить NFT.")
        return

    eq = p.get("equipped")
    eq_line = f"👕 Надето: <b>{eq['name']}</b>" if isinstance(eq, dict) else "👕 Надето: <i>ничего</i>"

    lines = ["🎒 <b>Инвентарь</b>", eq_line, ""]
    for i, item in enumerate(inv[:10]):
        mark = "✅ " if isinstance(eq, dict) and item.get("slug") == eq.get("slug") else ""
        lines.append(f"{i+1}. {mark}<b>{item['name']}</b> — {fmt(item['sell'])}⭐")
    lines.append("\nНажми на подарок, чтобы надеть / продать:")
    await message.answer("\n".join(lines), reply_markup=inv_kb(p))


@dp.callback_query(F.data.startswith("inv_item:"))
async def cb_inv_item(call: CallbackQuery):
    uid = call.from_user.id
    idx = int(call.data.split(":")[1])
    p = await get_profile(uid)
    inv = p.get("inventory", [])
    if idx < 0 or idx >= len(inv):
        await call.answer("Подарок не найден", show_alert=True)
        return
    item = inv[idx]
    link = nft_link(item["slug"])
    img = nft_image_url(item["slug"])
    eq = p.get("equipped")
    eq_slug = eq.get("slug") if isinstance(eq, dict) else None
    status = "✅ Надето" if eq_slug == item.get("slug") else "— не надето"
    caption = (
        f"🎁 <b>{item['name']}</b>\n"
        f"<a href=\"{link}\">Открыть подарок в Telegram</a>\n"
        f"Продажа: <b>{fmt(item['sell'])}⭐</b>\n"
        f"Статус: <b>{status}</b>"
    )
    await edit_or_photo(call, img, caption, reply_markup=inv_item_kb(p, idx))
    await call.answer()


@dp.callback_query(F.data.startswith("equip:"))
async def cb_equip(call: CallbackQuery):
    uid = call.from_user.id
    idx = int(call.data.split(":")[1])
    item = await equip_nft(uid, idx)
    if not item:
        await call.answer("Подарок не найден", show_alert=True)
        return
    await call.answer(f"Надето: {item['name']} 👕")
    p = await get_profile(uid)
    await edit_or_photo(
        call, nft_image_url(item["slug"]),
        f"👕 <b>Надето!</b>\n\n"
        f"🎁 <b>{item['name']}</b>\n"
        f"Теперь этот подарок показывается в профиле и в топе.",
        reply_markup=inv_item_kb(p, idx),
    )


@dp.callback_query(F.data == "unequip")
async def cb_unequip(call: CallbackQuery):
    uid = call.from_user.id
    eq = await unequip_nft(uid)
    await call.answer("Снято")
    p = await get_profile(uid)
    if eq:
        await edit_or_photo(
            call, nft_image_url(eq.get("slug", "")),
            f"🛑 <b>Снято:</b> {eq.get('name', 'NFT')}\n\nПрофиль снова без подарка.",
            reply_markup=inv_kb(p),
        )
    else:
        try:
            await call.message.edit_text("🎒 <b>Инвентарь</b>", reply_markup=inv_kb(p))
        except Exception:
            pass


@dp.callback_query(F.data == "inv_back")
async def cb_inv_back(call: CallbackQuery):
    uid = call.from_user.id
    p = await get_profile(uid)
    await call.answer()
    try:
        await call.message.edit_text("🎒 <b>Инвентарь</b>", reply_markup=inv_kb(p))
    except Exception:
        pass


@dp.message(Command("equip"))
async def cmd_equip(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    args = message.text.split()
    if len(args) < 2:
        await message.answer("Использование: <code>/equip 1</code> (номер NFT из /inv)")
        return
    try:
        idx = int(args[1]) - 1
    except Exception:
        await message.answer("Неверный номер. Пример: <code>/equip 1</code>")
        return
    item = await equip_nft(uid, idx)
    if not item:
        await message.answer("Нет такого NFT в инвентаре. Проверь /inv")
        return
    link = nft_link(item["slug"])
    await message.answer(
        f"👕 <b>Надето!</b>\n\n"
        f"🎁 <b>{item['name']}</b>\n"
        f"<a href=\"{link}\">Открыть подарок в Telegram</a>"
    )


@dp.message(Command("unequip"))
async def cmd_unequip(message: Message):
    uid = message.from_user.id
    eq = await unequip_nft(uid)
    if not eq:
        await message.answer("На тебе ничего не надето.")
        return
    await message.answer(f"🛑 Снято: <b>{eq.get('name', 'NFT')}</b>")


@dp.message(Command("equipsize"))
async def cmd_equipsize(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    args = message.text.split()
    if len(args) < 2:
        p = await get_profile(uid)
        cur = float(p.get("equipped_scale", 1.0))
        await message.answer(
            f"📐 <b>Размер надетого NFT</b>\n"
            f"Сейчас: <b>×{fmt(cur)}</b>\n\n"
            f"Использование: <code>/equipsize 1.5</code> (от 0.6 до 2.0)"
        )
        return
    try:
        val = float(args[1].replace(",", "."))
    except Exception:
        await message.answer("Неверное число. Пример: <code>/equipsize 1.5</code>")
        return
    val = max(0.6, min(2.0, val))
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        p["equipped_scale"] = round(val, 2)
        data[str(uid)] = p
        _save_raw(data)
    try:
        await git_commit_data(force=True)
    except Exception:
        pass
    await message.answer(f"📐 Размер обновлён: <b>×{fmt(val)}</b>")


# ─── АДМИН: ВЫДАТЬ NFT ПО ССЫЛКЕ ────────────────────────────
@dp.message(Command("addnft"))
async def cmd_addnft(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("Эта команда только для админа.")
        return

    args = message.text.split(maxsplit=2)
    if len(args) < 2:
        await message.answer(
            "🎁 <b>Выдать NFT в инвентарь</b>\n\n"
            "Использование:\n"
            "<code>/addnft &lt;ссылка&gt;</code> — себе, авто-цена\n"
            "<code>/addnft &lt;ссылка&gt; &lt;цена&gt;</code> — себе, своя цена\n"
            "<code>/addnft &lt;ссылка&gt; &lt;цена&gt; @username</code> — другому\n"
            "<code>/addnft &lt;ссылка&gt; &lt;цена&gt; &lt;id&gt;</code> — другому\n\n"
            "Пример:\n"
            "<code>/addnft https://t.me/nft/WitchHat-23079 250</code>"
        )
        return

    slug, name = parse_nft_slug(args[1])
    if not slug:
        await message.answer("Неверная ссылка. Пример: <code>https://t.me/nft/WitchHat-23079</code>")
        return

    target_id = message.from_user.id
    target_name = message.from_user.first_name or "Админ"
    sell = None

    if len(args) >= 3:
        tail = args[2].strip().split()
        if tail and re.match(r"^\d+([.,]\d+)?$", tail[0]):
            sell = round(float(tail[0].replace(",", ".")), 2)
            tail = tail[1:]
        if tail:
            tgt = tail[0]
            if tgt.startswith("@"):
                uname = tgt[1:].lower()
                data = _load_raw()
                found = None
                for k, v in data.items():
                    if k.startswith("_") or not isinstance(v, dict):
                        continue
                    nm = str(v.get("name", "")).lower()
                    if nm == uname:
                        found = int(k)
                        break
                if not found:
                    await message.answer(f"Пользователь {tgt} не найден в базе.")
                    return
                target_id = found
                target_name = data[str(found)].get("name", "Игрок")
            elif tgt.lstrip("-").isdigit():
                target_id = int(tgt)
                target_name = "Игрок"
                data = _load_raw()
                if str(target_id) in data:
                    target_name = data[str(target_id)].get("name", "Игрок")
            else:
                await message.answer("Не понял цель. Укажи @username или числовой id.")
                return

    if sell is None:
        sell = await fetch_nft_price_stars(slug)

    await register_user(target_id, target_name)
    await add_nft_to_inventory(target_id, {"name": name, "slug": slug, "sell": sell})

    img = nft_image_url(slug)
    link = nft_link(slug)
    kb = InlineKeyboardBuilder()
    _btn(kb, "🎁 Открыть NFT", url=link)
    kb.adjust(1)

    caption = (
        f"🎁 <b>NFT выдан!</b>\n\n"
        f"Кому: <b>{target_name}</b> (<code>{target_id}</code>)\n"
        f"Подарок: <b>{name}</b>\n"
        f"💰 Оценка: <b>{fmt(sell)}⭐</b>\n"
        f"<a href=\"{link}\">Открыть в Telegram</a>\n\n"
        f"Надеть: <code>/inv</code> → «👕 Надеть» или <code>/equip 1</code>"
    )
    await send_photo_safe(message.chat.id, img, caption, reply_markup=kb.as_markup())

    if target_id != message.from_user.id:
        try:
            await bot.send_message(
                target_id,
                f"🎁 Тебе выдан NFT-подарок от админа!\n"
                f"Подарок: <b>{name}</b>\n"
                f"💰 Оценка: <b>{fmt(sell)}⭐</b>\n\n"
                f"Проверь /inv и надень: «👕 Надеть»."
            )
        except Exception:
            pass


@dp.message(Command("resetstats"))
async def cmd_resetstats(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("Эта команда только для админа.")
        return
    async with _data_lock:
        data = _load_raw()
        count = 0
        for k, v in data.items():
            if isinstance(v, dict) and not k.startswith("_") and "balance" in v:
                v["turnover"] = 1000.0
                v["balance"] = 100.0
                v["snowflakes"] = 0
                v["bonus_last"] = 0
                data[k] = v
                count += 1
        _save_raw(data)
    await git_commit_data(force=True)
    await message.answer(
        f"✅ Сброшено у <b>{count}</b> игроков:\n"
        f"📈 Оборот = <b>1000</b>\n"
        f"⭐ Баланс = <b>100⭐</b>\n"
        f"❄️ Снежинки = <b>0</b>"
    )


# ─── ПРОДАТЬ ВСЁ ───────────────────────────────────────────
@dp.callback_query(F.data == "sell_all")
async def cb_sell_all(call: CallbackQuery):
    uid = call.from_user.id
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        inv = p.get("inventory", [])
        if not inv:
            await call.answer("Инвентарь пуст", show_alert=True)
            return
        total = round(sum(float(i.get("sell", 0)) for i in inv), 2)
        count = len(inv)
        p["balance"] = round(float(p.get("balance", 0.0)) + total, 2)
        p["inventory"] = []
        p["equipped"] = None
        data[str(uid)] = p
        _save_raw(data)
    await call.answer(f"+{fmt(total)}⭐ за {count} NFT!", show_alert=True)
    try:
        await call.message.edit_text(
            f"💸 <b>Продано всё!</b>\n\n"
            f"NFT: <b>{count}</b>\n"
            f"Зачислено: <b>+{fmt(total)}⭐</b>\n\n"
            f"⭐ Баланс: <b>{fmt(p['balance'])}⭐</b>"
        )
    except Exception:
        pass


# ─── РОЗЫГРЫШИ ─────────────────────────────────────────────
_NFT_LINK_RE = re.compile(r"t\.me/nft/([A-Za-z0-9_\-]+)", re.I)


def parse_nft_slug(text: str):
    if not text:
        return None, None
    m = _NFT_LINK_RE.search(text)
    if not m:
        return None, None
    slug = m.group(1).strip()
    parts = slug.rsplit("-", 1)
    if len(parts) == 2 and parts[1].isdigit():
        name = f"{parts[0]} #{parts[1]}"
    else:
        name = slug
    return slug, name


def save_giveaways_sync():
    try:
        data = _load_raw()
        data["_giveaways"] = giveaways
        _save_raw(data)
    except Exception as e:
        print("save_giveaways_sync error:", e)


def load_giveaways():
    global giveaways
    data = _load_raw()
    g = data.get("_giveaways")
    giveaways = g if isinstance(g, dict) else {}
    for gid, item in giveaways.items():
        if not isinstance(item, dict):
            continue
        if not isinstance(item.get("participants"), list):
            item["participants"] = []
        if not isinstance(item.get("participants_names"), dict):
            item["participants_names"] = {}
        item.setdefault("finished", False)
        item.setdefault("deleted", False)
        item.setdefault("winner_ids", [])


def giveaway_kb(gid: str, participants_count: int):
    kb = InlineKeyboardBuilder()
    _btn(kb, f"🎉 Участвовать ({participants_count})", callback_data=f"gw_join:{gid}")
    kb.adjust(1)
    return kb.as_markup()


def giveaway_admin_kb(gid: str):
    kb = InlineKeyboardBuilder()
    _btn(kb, "⏱ Изменить время", callback_data=f"gw_time:{gid}")
    _btn(kb, "🏆 Изменить победителей", callback_data=f"gw_winners:{gid}")
    _btn(kb, "🗑 Удалить", callback_data=f"gw_delete:{gid}")
    kb.adjust(1)
    return kb.as_markup()


def giveaway_text(g: dict, finished: bool = False) -> str:
    slug = g["slug"]
    name = g["name"]
    link = nft_link(slug)
    end_ts = int(g.get("ends_at", 0))
    winners_n = int(g.get("winners", 1))
    parts = g.get("participants", [])
    sell = float(g.get("sell", 15.0))
    if finished:
        wins = g.get("winner_ids", [])
        wins_txt = "\n".join(
            f"• <b>{g.get('participants_names', {}).get(str(w), 'Игрок')}</b>" for w in wins
        ) or "—"
        return (
            f"🏁 <b>Розыгрыш завершён!</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"🎁 Приз: <a href=\"{link}\">{name}</a>\n"
            f"💰 Оценка: <b>{fmt(sell)}⭐</b>\n"
            f"👥 Участников: <b>{len(parts)}</b>\n"
            f"🏆 Победители:\n{wins_txt}\n"
            f"━━━━━━━━━━━━━━\n"
            f"Подарок зачислен победителям в инвентарь 🎒\n"
            f"Поздравляем! 🎉"
        )
    left = max(0, end_ts - int(time.time()))
    h, rem = divmod(left, 3600)
    m, s = divmod(rem, 60)
    timer = f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"
    return (
        f"🎁 <b>Розыгрыш NFT!</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"Приз: <a href=\"{link}\">{name}</a>\n"
        f"💰 Оценка: <b>{fmt(sell)}⭐</b>\n"
        f"👥 Участников: <b>{len(parts)}</b>\n"
        f"🏆 Победителей: <b>{winners_n}</b>\n"
        f"⏳ До конца: <b>{timer}</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"Жми «🎉 Участвовать» или пиши /join"
    )


async def notify_new_giveaway(g: dict):
    gid = g["id"]
    slug = g["slug"]
    name = g["name"]
    link = nft_link(slug)
    img = nft_image_url(slug)
    end_ts = int(g.get("ends_at", 0))
    left = max(0, end_ts - int(time.time()))
    sell = float(g.get("sell", 15.0))
    text = (
        f"🎁 <b>Новый розыгрыш!</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"Приз: <a href=\"{link}\">{name}</a>\n"
        f"💰 Оценка: <b>{fmt(sell)}⭐</b>\n"
        f"🏆 Победителей: <b>{int(g.get('winners', 1))}</b>\n"
        f"⏳ До конца: <b>{fmt_time(left)}</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"Нажми «🎉 Участвовать», чтобы сразу попасть в список!"
    )
    kb = giveaway_kb(gid, 0)
    data = _load_raw()
    targets = set()
    chats = data.get("_chats")
    if isinstance(chats, dict):
        for cid in chats.keys():
            try:
                targets.add(int(cid))
            except Exception:
                pass
    users = data.get("_users")
    if isinstance(users, dict):
        for uid in users.keys():
            try:
                uid_int = int(uid)
                if uid_int > 0:
                    targets.add(uid_int)
            except Exception:
                pass
    for k in data.keys():
        if k.startswith("_") or not str(k).isdigit():
            continue
        try:
            uid_int = int(k)
            if uid_int > 0:
                targets.add(uid_int)
        except Exception:
            pass
    origin_chat = g.get("chat_id")
    if origin_chat:
        targets.discard(int(origin_chat))
    for t in targets:
        try:
            await bot.send_photo(t, img, caption=text, reply_markup=kb)
        except (TelegramForbiddenError, TelegramBadRequest):
            pass
        except Exception as e:
            print("notify_new_giveaway error:", t, e)
        await asyncio.sleep(0.05)


async def _delete_giveaway(gid: str, by_admin: bool = False):
    g = giveaways.get(gid)
    if not g:
        return False
    g["deleted"] = True
    g["finished"] = True
    g["winner_ids"] = []
    save_giveaways_sync()
    task = _giveaway_tasks.pop(gid, None)
    if task:
        task.cancel()
    return True


async def _finish_giveaway(gid: str):
    g = giveaways.get(gid)
    if not g or g.get("finished") or g.get("deleted"):
        return
    participants = g.get("participants", [])
    if not participants:
        g["finished"] = True
        g["winner_ids"] = []
        save_giveaways_sync()
        try:
            await bot.send_message(g["chat_id"], "🏁 Розыгрыш завершён, но участников не было.")
        except Exception:
            pass
        return
    winners_n = min(int(g.get("winners", 1)), len(participants))
    winner_ids = random.sample(participants, winners_n)
    g["finished"] = True
    g["winner_ids"] = winner_ids
    g["ended_at"] = time.time()
    save_giveaways_sync()
    slug = g["slug"]
    name = g["name"]
    link = nft_link(slug)
    img = nft_image_url(slug)
    sell = float(g.get("sell", 15.0))
    text = giveaway_text(g, finished=True)
    for w in winner_ids:
        try:
            await add_nft_to_inventory(int(w), {"name": name, "slug": slug, "sell": sell})
        except Exception as e:
            print("add_nft_to_inventory error:", w, e)
    try:
        kb = InlineKeyboardBuilder()
        _btn(kb, "🎁 Открыть NFT", url=link)
        await send_photo_safe(g["chat_id"], img, text, reply_markup=kb.as_markup())
    except Exception:
        pass
    for w in winner_ids:
        try:
            await bot.send_message(
                int(w),
                f"🏆 Ты выиграл розыгрыш!\n"
                f"Приз: <a href=\"{link}\">{name}</a>\n"
                f"💰 Оценка: <b>{fmt(sell)}⭐</b>\n\n"
                f"Подарок уже в твоём инвентаре 🎒\n"
                f"Проверь /inv"
            )
        except Exception:
            pass


async def _giveaway_timer(gid: str, seconds: int):
    try:
        await asyncio.sleep(seconds)
    except asyncio.CancelledError:
        return
    try:
        await _finish_giveaway(gid)
    except Exception as e:
        print("giveaway timer error:", e)


async def _schedule_giveaway(gid: str, ends_at: int):
    delay = max(1, ends_at - int(time.time()))
    old = _giveaway_tasks.pop(gid, None)
    if old:
        old.cancel()
    _giveaway_tasks[gid] = asyncio.create_task(_giveaway_timer(gid, delay))


async def _resume_giveaways():
    load_giveaways()
    now = int(time.time())
    for gid, g in giveaways.items():
        if g.get("finished") or g.get("deleted"):
            continue
        ends_at = int(g.get("ends_at", 0))
        if ends_at <= now:
            await _finish_giveaway(gid)
        else:
            await _schedule_giveaway(gid, ends_at)


# ─── АДМИН-ПАНЕЛЬ РОЗЫГРЫШЕЙ ───────────────────────────────
def admin_panel_kb():
    kb = InlineKeyboardBuilder()
    _btn(kb, "➕ Создать розыгрыш", callback_data="gw_create")
    _btn(kb, "📋 Активные розыгрыши", callback_data="gw_list")
    kb.adjust(1)
    return kb.as_markup()


def admin_panel_text() -> str:
    return (
        "🎛 <b>Панель управления розыгрышами</b>\n\n"
        "Здесь ты можешь создавать розыгрыши, менять время и число победителей, "
        "а также удалять активные розыгрыши."
    )


@dp.message(Command("gwpanel"))
async def cmd_gwpanel(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("Эта команда только для админа.")
        return
    await message.answer(admin_panel_text(), reply_markup=admin_panel_kb())


@dp.message(Command("giveaway"))
async def cmd_giveaway(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("Эта команда только для админа.")
        return
    uid = message.from_user.id
    _admin_drafts[uid] = {"chat_id": message.chat.id, "mode": "wait_nft"}
    await message.answer(
        "🎁 <b>Создание розыгрыша</b>\n\n"
        "Отправь ссылку на NFT (например <code>https://t.me/nft/WitchHat-23079</code>):",
        reply_markup=InlineKeyboardBuilder().button(
            text="❌ Отмена", callback_data="gw_cancel"
        ).as_markup(),
    )


@dp.callback_query(F.data == "gw_create")
async def cb_gw_create(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    uid = call.from_user.id
    _admin_drafts[uid] = {"chat_id": call.message.chat.id, "mode": "wait_nft"}
    kb = InlineKeyboardBuilder()
    _btn(kb, "❌ Отмена", callback_data="gw_cancel")
    await call.message.edit_text(
        "🎁 <b>Создание розыгрыша</b>\n\n"
        "Отправь ссылку на NFT (например <code>https://t.me/nft/WitchHat-23079</code>):",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@dp.callback_query(F.data == "gw_list")
async def cb_gw_list(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    load_giveaways()
    active = [g for g in giveaways.values() if not g.get("finished") and not g.get("deleted")]
    if not active:
        await call.answer("Активных розыгрышей нет", show_alert=True)
        return
    lines = ["📋 <b>Активные розыгрыши</b>\n"]
    kb = InlineKeyboardBuilder()
    for g in active:
        left = max(0, int(g["ends_at"]) - int(time.time()))
        lines.append(
            f"• <code>{g['id']}</code> — {g['name']} — "
            f"{len(g.get('participants', []))} участн., до конца {fmt_time(left)}"
        )
        _btn(kb, f"⚙️ {g['name']}", callback_data=f"gw_manage:{g['id']}")
    kb.adjust(1)
    await call.message.edit_text("\n".join(lines), reply_markup=kb.as_markup())
    await call.answer()


@dp.callback_query(F.data.startswith("gw_manage:"))
async def cb_gw_manage(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    gid = call.data.split(":")[1]
    load_giveaways()
    g = giveaways.get(gid)
    if not g:
        await call.answer("Розыгрыш не найден", show_alert=True)
        return
    left = max(0, int(g["ends_at"]) - int(time.time()))
    sell = float(g.get("sell", 15.0))
    text = (
        f"⚙️ <b>Управление розыгрышем</b>\n\n"
        f"Приз: {g['name']}\n"
        f"💰 Оценка: {fmt(sell)}⭐\n"
        f"Участников: {len(g.get('participants', []))}\n"
        f"Победителей: {g.get('winners', 1)}\n"
        f"До конца: {fmt_time(left)}\n"
        f"ID: <code>{gid}</code>"
    )
    await call.message.edit_text(text, reply_markup=giveaway_admin_kb(gid))
    await call.answer()


@dp.callback_query(F.data == "gw_cancel")
async def cb_gw_cancel(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    _admin_drafts.pop(call.from_user.id, None)
    await call.answer("Отменено")
    try:
        await call.message.edit_text("❌ Создание розыгрыша отменено.")
    except Exception:
        pass


def _draft_price_kb():
    kb = InlineKeyboardBuilder()
    _btn(kb, "🤖 Авто-оценка", callback_data="gw_auto_price")
    _btn(kb, "⬅️ Назад", callback_data="gw_back_to_nft")
    _btn(kb, "❌ Отмена", callback_data="gw_cancel")
    kb.adjust(1)
    return kb.as_markup()


def _draft_time_kb():
    kb = InlineKeyboardBuilder()
    _btn(kb, "10 мин", callback_data="gw_set_time:10")
    _btn(kb, "1 час", callback_data="gw_set_time:60")
    _btn(kb, "6 часов", callback_data="gw_set_time:360")
    _btn(kb, "24 часа", callback_data="gw_set_time:1440")
    _btn(kb, "✏️ Своё время (мин)", callback_data="gw_custom_time")
    _btn(kb, "⬅️ Назад", callback_data="gw_back_to_price")
    _btn(kb, "❌ Отмена", callback_data="gw_cancel")
    kb.adjust(2, 2, 1, 1, 1)
    return kb.as_markup()


def _draft_win_kb():
    kb = InlineKeyboardBuilder()
    _btn(kb, "🏆 1 победитель", callback_data="gw_set_win:1")
    _btn(kb, "🏆 3 победителя", callback_data="gw_set_win:3")
    _btn(kb, "✏️ Своё число", callback_data="gw_custom_win")
    _btn(kb, "⬅️ Назад", callback_data="gw_back_to_time")
    _btn(kb, "❌ Отмена", callback_data="gw_cancel")
    kb.adjust(2, 1, 1, 1)
    return kb.as_markup()


def _draft_confirm_kb():
    kb = InlineKeyboardBuilder()
    _btn(kb, "🚀 Запустить розыгрыш", callback_data="gw_launch")
    _btn(kb, "⬅️ Назад", callback_data="gw_back_to_win")
    _btn(kb, "❌ Отмена", callback_data="gw_cancel")
    kb.adjust(1)
    return kb.as_markup()


def _draft_text(d: dict) -> str:
    slug = d.get("slug")
    name = d.get("name")
    sec = d.get("seconds")
    win = d.get("winners")
    sell = d.get("sell", 15.0)
    lines = ["🎁 <b>Настройка розыгрыша</b>", ""]
    if slug:
        lines.append(f"Приз: <a href=\"{nft_link(slug)}\">{name}</a>")
        lines.append(f"💰 Оценка: <b>{fmt(sell)}⭐</b>")
    else:
        lines.append("Приз: <i>не выбран</i>")
    lines.append(f"Время: <b>{fmt_time(sec) if sec else 'не выбрано'}</b>")
    lines.append(f"Победителей: <b>{win if win else 'не выбрано'}</b>")
    return "\n".join(lines)


@dp.message(F.text.regexp(r".*t\.me/nft/.*"))
async def msg_nft_link(message: Message):
    uid = message.from_user.id
    if uid not in ADMIN_IDS:
        return
    d = _admin_drafts.get(uid)
    if not d or d.get("mode") != "wait_nft":
        return
    slug, name = parse_nft_slug(message.text)
    if not slug:
        await message.answer("Неверная ссылка на NFT. Пример: https://t.me/nft/WitchHat-23079")
        return
    d["slug"] = slug
    d["name"] = name
    d["mode"] = "wait_price"
    await message.answer(
        f"✅ Приз выбран: <b>{name}</b>\n\n"
        f"💰 <b>Введи оценку подарка в ⭐</b> (например 250)\n"
        f"или нажми «🤖 Авто-оценка»:",
        reply_markup=_draft_price_kb(),
    )


@dp.callback_query(F.data == "gw_auto_price")
async def cb_gw_auto_price(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    d = _admin_drafts.get(call.from_user.id)
    if not d or not d.get("slug"):
        await call.answer("Сначала отправь ссылку на NFT", show_alert=True)
        return
    sell = await fetch_nft_price_stars(d["slug"])
    d["sell"] = sell
    d["mode"] = "wait_time"
    await call.answer(f"Авто-оценка: {fmt(sell)}⭐")
    await call.message.edit_text(
        f"✅ Приз выбран: <b>{d['name']}</b>\n"
        f"💰 Оценка: <b>{fmt(sell)}⭐</b>\n\n"
        f"⏱ Выбери время розыгрыша:",
        reply_markup=_draft_time_kb(),
    )


@dp.callback_query(F.data == "gw_back_to_price")
async def cb_gw_back_to_price(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    d = _admin_drafts.get(call.from_user.id)
    if not d:
        await call.answer("Нет активного создания", show_alert=True)
        return
    d["mode"] = "wait_price"
    await call.message.edit_text(
        f"✅ Приз выбран: <b>{d['name']}</b>\n\n"
        f"💰 <b>Введи оценку подарка в ⭐</b> (например 250)\n"
        f"или нажми «🤖 Авто-оценка»:",
        reply_markup=_draft_price_kb(),
    )
    await call.answer()


@dp.callback_query(F.data == "gw_back_to_nft")
async def cb_gw_back_to_nft(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    d = _admin_drafts.get(call.from_user.id)
    if not d:
        await call.answer("Нет активного создания", show_alert=True)
        return
    d["mode"] = "wait_nft"
    await call.message.edit_text(
        "🎁 <b>Создание розыгрыша</b>\n\n"
        "Отправь ссылку на NFT (например <code>https://t.me/nft/WitchHat-23079</code>):",
        reply_markup=InlineKeyboardBuilder().button(
            text="❌ Отмена", callback_data="gw_cancel"
        ).as_markup(),
    )
    await call.answer()


@dp.callback_query(F.data == "gw_back_to_time")
async def cb_gw_back_to_time(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    d = _admin_drafts.get(call.from_user.id)
    if not d:
        await call.answer("Нет активного создания", show_alert=True)
        return
    d["mode"] = "wait_time"
    sell = d.get("sell", 15.0)
    await call.message.edit_text(
        f"✅ Приз выбран: <b>{d['name']}</b>\n"
        f"💰 Оценка: <b>{fmt(sell)}⭐</b>\n\n"
        f"⏱ Выбери время розыгрыша:",
        reply_markup=_draft_time_kb(),
    )
    await call.answer()


@dp.callback_query(F.data == "gw_back_to_win")
async def cb_gw_back_to_win(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    d = _admin_drafts.get(call.from_user.id)
    if not d:
        await call.answer("Нет активного создания", show_alert=True)
        return
    d["mode"] = "wait_win"
    await call.message.edit_text(
        f"✅ Время: <b>{fmt_time(d['seconds'])}</b>\n\n🏆 Выбери число победителей:",
        reply_markup=_draft_win_kb(),
    )
    await call.answer()


@dp.callback_query(F.data.startswith("gw_set_time:"))
async def cb_gw_set_time(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    minutes = int(call.data.split(":")[1])
    sec = minutes * 60
    d = _admin_drafts.setdefault(call.from_user.id, {"chat_id": call.message.chat.id})
    d["seconds"] = sec
    d["mode"] = "wait_win"
    await call.answer(f"Время: {minutes} мин")
    await call.message.edit_text(
        f"✅ Время: <b>{fmt_time(sec)}</b>\n\n🏆 Выбери число победителей:",
        reply_markup=_draft_win_kb(),
    )


@dp.callback_query(F.data.startswith("gw_set_win:"))
async def cb_gw_set_win(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    n = int(call.data.split(":")[1])
    d = _admin_drafts.setdefault(call.from_user.id, {"chat_id": call.message.chat.id})
    d["winners"] = n
    await call.answer(f"Победителей: {n}")
    await call.message.edit_text(
        _draft_text(d) + "\n\nВсё готово? Нажми «🚀 Запустить розыгрыш».",
        reply_markup=_draft_confirm_kb(),
    )


@dp.callback_query(F.data == "gw_custom_time")
async def cb_gw_custom_time(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    d = _admin_drafts.setdefault(call.from_user.id, {"chat_id": call.message.chat.id})
    d["mode"] = "custom_time"
    await call.answer()
    await call.message.answer("⏱ Введи время в <b>минутах</b> (например 30):")


@dp.callback_query(F.data == "gw_custom_win")
async def cb_gw_custom_win(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    d = _admin_drafts.setdefault(call.from_user.id, {"chat_id": call.message.chat.id})
    d["mode"] = "custom_win"
    await call.answer()
    await call.message.answer("🏆 Введи число победителей (например 5):")


@dp.message(F.text.regexp(r"^\d+([.,]\d+)?$"))
async def msg_custom_values(message: Message):
    uid = message.from_user.id
    if uid not in ADMIN_IDS:
        return
    d = _admin_drafts.get(uid)
    if not d:
        return
    mode = d.get("mode")
    val_str = message.text.replace(",", ".")
    try:
        val = float(val_str)
    except Exception:
        return

    if mode == "wait_price":
        sell = round(max(0.0, val), 2)
        d["sell"] = sell
        d["mode"] = "wait_time"
        await message.answer(
            f"✅ Оценка: <b>{fmt(sell)}⭐</b>\n\n⏱ Выбери время розыгрыша:",
            reply_markup=_draft_time_kb(),
        )
    elif mode == "custom_time":
        minutes = int(val)
        if minutes < 1:
            await message.answer("Минимум 1 минута.")
            return
        sec = minutes * 60
        d["seconds"] = sec
        d["mode"] = "wait_win"
        await message.answer(
            f"✅ Время: <b>{fmt_time(sec)}</b>\n\n🏆 Выбери число победителей:",
            reply_markup=_draft_win_kb(),
        )
    elif mode == "custom_win":
        n = int(val)
        if n < 1:
            await message.answer("Минимум 1 победитель.")
            return
        d["winners"] = min(50, n)
        d["mode"] = "confirm"
        await message.answer(
            _draft_text(d) + "\n\nВсё готово? Нажми «🚀 Запустить розыгрыш».",
            reply_markup=_draft_confirm_kb(),
        )
    elif mode == "edit_time":
        gid = d.get("edit_gid")
        load_giveaways()
        g = giveaways.get(gid)
        if not g:
            await message.answer("Розыгрыш не найден.")
            return
        minutes = int(val)
        if minutes < 1:
            await message.answer("Минимум 1 минута.")
            return
        sec = minutes * 60
        g["ends_at"] = int(time.time()) + sec
        giveaways[gid] = g
        save_giveaways_sync()
        await _schedule_giveaway(gid, g["ends_at"])
        await message.answer(f"⏱ Время обновлено: до {fmt_time(sec)}.")
        _admin_drafts.pop(uid, None)
    elif mode == "edit_win":
        gid = d.get("edit_gid")
        load_giveaways()
        g = giveaways.get(gid)
        if not g:
            await message.answer("Розыгрыш не найден.")
            return
        g["winners"] = max(1, min(50, int(val)))
        giveaways[gid] = g
        save_giveaways_sync()
        await message.answer(f"🏆 Число победителей обновлено: {g['winners']}.")
        _admin_drafts.pop(uid, None)


@dp.callback_query(F.data == "gw_launch")
async def cb_gw_launch(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    uid = call.from_user.id
    d = _admin_drafts.get(uid)
    if not d or not d.get("slug"):
        await call.answer("Сначала отправь ссылку на NFT", show_alert=True)
        return
    if not d.get("seconds"):
        await call.answer("Выбери время", show_alert=True)
        return
    if not d.get("winners"):
        await call.answer("Выбери число победителей", show_alert=True)
        return
    load_giveaways()
    gid = f"gw{int(time.time())}_{random.randint(100,999)}"
    ends_at = int(time.time()) + int(d["seconds"])
    g = {
        "id": gid, "slug": d["slug"], "name": d["name"],
        "chat_id": d.get("chat_id", call.message.chat.id),
        "creator": uid, "winners": int(d["winners"]),
        "participants": [], "participants_names": {},
        "created_at": int(time.time()), "ends_at": ends_at,
        "finished": False, "deleted": False, "winner_ids": [],
        "sell": float(d.get("sell", 15.0)),
    }
    giveaways[gid] = g
    save_giveaways_sync()
    await _schedule_giveaway(gid, ends_at)
    img = nft_image_url(g["slug"])
    kb = giveaway_kb(gid, 0)
    await send_photo_safe(g["chat_id"], img, giveaway_text(g), reply_markup=kb)
    _admin_drafts.pop(uid, None)
    asyncio.create_task(notify_new_giveaway(g))
    try:
        await call.message.edit_text("🚀 Розыгрыш запущен! Уведомления разосланы.")
    except Exception:
        pass
    await call.answer("Запущен!")


@dp.callback_query(F.data.startswith("gw_join:"))
async def cb_gw_join(call: CallbackQuery):
    gid = call.data.split(":")[1]
    load_giveaways()
    g = giveaways.get(gid)
    if not g or g.get("deleted"):
        await call.answer("Розыгрыш удалён", show_alert=True)
        return
    if g.get("finished"):
        await call.answer("Розыгрыш уже завершён", show_alert=True)
        return
    uid = str(call.from_user.id)
    participants = g.get("participants", [])
    if uid in participants:
        await call.answer("Ты уже участвуешь ✅")
        return
    participants.append(uid)
    g["participants"] = participants
    names = g.get("participants_names", {})
    names[uid] = call.from_user.first_name or "Игрок"
    g["participants_names"] = names
    giveaways[gid] = g
    save_giveaways_sync()
    await call.answer("Ты в розыгрыше! 🎉")
    try:
        await call.message.edit_reply_markup(reply_markup=giveaway_kb(gid, len(participants)))
    except Exception:
        pass


@dp.callback_query(F.data.startswith("gw_time:"))
async def cb_gw_time(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    gid = call.data.split(":")[1]
    load_giveaways()
    g = giveaways.get(gid)
    if not g:
        await call.answer("Розыгрыш не найден", show_alert=True)
        return
    d = _admin_drafts.setdefault(call.from_user.id, {"chat_id": call.message.chat.id})
    d["mode"] = "edit_time"
    d["edit_gid"] = gid
    await call.answer()
    await call.message.answer("⏱ Введи новое время в <b>минутах</b> (например 30):")


@dp.callback_query(F.data.startswith("gw_winners:"))
async def cb_gw_winners(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    gid = call.data.split(":")[1]
    load_giveaways()
    g = giveaways.get(gid)
    if not g:
        await call.answer("Розыгрыш не найден", show_alert=True)
        return
    d = _admin_drafts.setdefault(call.from_user.id, {"chat_id": call.message.chat.id})
    d["mode"] = "edit_win"
    d["edit_gid"] = gid
    await call.answer()
    await call.message.answer("🏆 Введи новое число победителей (например 3):")


@dp.callback_query(F.data.startswith("gw_delete:"))
async def cb_gw_delete(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    gid = call.data.split(":")[1]
    load_giveaways()
    g = giveaways.get(gid)
    if not g:
        await call.answer("Розыгрыш не найден", show_alert=True)
        return
    await _delete_giveaway(gid, by_admin=True)
    await call.answer("Розыгрыш удалён")
    try:
        await call.message.edit_text(f"🗑 <b>Розыгрыш удалён</b>\nПриз: {g['name']}")
    except Exception:
        pass


@dp.message(Command("delgiveaway"))
async def cmd_delgiveaway(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("Эта команда только для админа.")
        return
    args = message.text.split()
    if len(args) < 2:
        await message.answer("Использование: <code>/delgiveaway &lt;id&gt;</code>")
        return
    gid = args[1].strip()
    load_giveaways()
    g = giveaways.get(gid)
    if not g:
        await message.answer("Розыгрыш с таким ID не найден.")
        return
    await _delete_giveaway(gid, by_admin=True)
    await message.answer(f"🗑 Розыгрыш <b>{g['name']}</b> удалён.")


@dp.message(Command("delallgiveaways"))
async def cmd_delallgiveaways(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("Эта команда только для админа.")
        return
    load_giveaways()
    active_ids = [
        gid for gid, g in giveaways.items()
        if not g.get("finished") and not g.get("deleted")
    ]
    if not active_ids:
        await message.answer("Активных розыгрышей нет.")
        return
    for gid in active_ids:
        await _delete_giveaway(gid, by_admin=True)
    await message.answer(f"🗑 Удалено розыгрышей: <b>{len(active_ids)}</b>.")


@dp.message(Command("join"))
async def cmd_join(message: Message):
    load_giveaways()
    active = [
        gid for gid, g in giveaways.items()
        if not g.get("finished") and not g.get("deleted")
    ]
    if not active:
        await message.answer("Нет активных розыгрышей.")
        return
    args = message.text.split()
    gid = None
    if len(args) >= 2:
        gid = args[1].strip()
        if gid not in active:
            await message.answer("Розыгрыш с таким ID не найден или уже завершён.")
            return
    else:
        if len(active) == 1:
            gid = active[0]
        else:
            lines = ["🎁 <b>Активные розыгрыши</b>\n"]
            for g_id in active:
                gg = giveaways[g_id]
                left = max(0, int(gg["ends_at"]) - int(time.time()))
                lines.append(f"• <code>{g_id}</code> — {gg['name']} — до {fmt_time(left)}")
            lines.append("\nНапиши <code>/join &lt;id&gt;</code>, чтобы выбрать.")
            await message.answer("\n".join(lines))
            return
    g = giveaways[gid]
    uid = str(message.from_user.id)
    parts = g.get("participants", [])
    if uid in parts:
        await message.answer(f"Ты уже участвуешь в <b>{g['name']}</b> ✅")
        return
    parts.append(uid)
    g["participants"] = parts
    names = g.get("participants_names", {})
    names[uid] = message.from_user.first_name or "Игрок"
    g["participants_names"] = names
    giveaways[gid] = g
    save_giveaways_sync()
    await message.answer(
        f"🎉 Ты в розыгрыше <b>{g['name']}</b>!\n"
        f"Участников: <b>{len(parts)}</b>\n"
        f"До конца: <b>{fmt_time(max(0, int(g['ends_at']) - int(time.time())))}</b>"
    )


@dp.message(Command("giveaways"))
async def cmd_giveaways(message: Message):
    load_giveaways()
    active = [g for g in giveaways.values() if not g.get("finished") and not g.get("deleted")]
    if not active:
        await message.answer("Активных розыгрышей нет.")
        return
    lines = ["🎁 <b>Активные розыгрыши</b>\n"]
    for g in active:
        left = max(0, int(g["ends_at"]) - int(time.time()))
        lines.append(
            f"• <code>{g['id']}</code> — <a href=\"{nft_link(g['slug'])}\">{g['name']}</a> — "
            f"{len(g.get('participants', []))} участн., до конца {fmt_time(left)}"
        )
    lines.append("\nПрисоединиться: <code>/join</code> или кнопка под розыгрышем.")
    await message.answer("\n".join(lines))


# ─── ПРОЧИЕ КОМАНДЫ ────────────────────────────────────────
def profile_text(profile: dict) -> str:
    name = profile.get("name", "Игрок")
    bal = profile.get("balance", 0.0)
    inv = len(profile.get("inventory", []))
    snow = profile.get("snowflakes", 0)
    turnover = float(profile.get("turnover", 0.0))
    lvl = level_from_turnover(turnover)
    eq = profile.get("equipped")
    eq_name = eq.get("name") if isinstance(eq, dict) else "ничего"
    if bonus_available(profile):
        bonus_line = f"🎁 Бонус доступен — /bonus (+{fmt(BONUS_AMOUNT)}⭐)"
    else:
        bonus_line = f"⏳ Бонус через {fmt_time(bonus_left(profile))}"
    return (
        f"🎮 <b>Darkgram</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"👤 <b>{name}</b>\n"
        f"🏅 Уровень: <b>{lvl}</b>\n"
        f"📈 Оборот: <b>{fmt(turnover)}⭐</b>\n"
        f"⭐ Баланс: <b>{fmt(bal)}⭐</b>\n"
        f"❄️ Снежинки: <b>{snow}</b>\n"
        f"🎒 NFT в инвентаре: <b>{inv}</b>\n"
        f"👕 Надето: <b>{eq_name}</b>\n"
        f"{bonus_line}\n"
        f"━━━━━━━━━━━━━━\n"
        f"<b>Команды:</b>\n"
        f"/cases — кейсы\n"
        f"/chicken — коровка (с уровнями и машиной)\n"
        f"/pvp — PvP-дуэль (2–5 игроков или бот)\n"
        f"/upgrade — улучшение\n"
        f"/giveaways — активные розыгрыши\n"
        f"/join — присоединиться к розыгрышу\n"
        f"/inv — инвентарь\n"
        f"/equip — надеть NFT\n"
        f"/equipsize — размер надетого NFT\n"
        f"/unequip — снять NFT\n"
        f"/top — топ игроков\n"
        f"/bonus — бонус\n"
        f"/gift — подарить ⭐\n"
        f"/giftnft — подарить NFT\n"
        f"/play — открыть игру"
    )


@dp.message(CommandStart())
async def cmd_start(message: Message):
    uid = message.from_user.id
    name = message.from_user.first_name or "друг"
    await register_user(uid, name, message.from_user.username)
    p = await get_profile(uid)
    eq = p.get("equipped")
    if isinstance(eq, dict) and eq.get("slug"):
        caption = profile_text(p)
        await send_photo_safe(
            message.chat.id,
            nft_image_url(eq["slug"]),
            caption,
            reply_markup=InlineKeyboardBuilder().button(
                text="🎁 Открыть NFT", url=nft_link(eq["slug"])
            ).as_markup(),
        )
    else:
        await message.answer(profile_text(p))


@dp.message(Command("top"))
async def cmd_top(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок", message.from_user.username)
    data = _load_raw()
    stars = []
    snow = []
    levels = []
    for k, v in data.items():
        if isinstance(v, dict) and not k.startswith("_") and "balance" in v:
            name = v.get("name", "Игрок")
            stars.append((name, float(v.get("balance", 0))))
            snow.append((name, int(v.get("snowflakes", 0))))
            levels.append((name, level_from_turnover(float(v.get("turnover", 0.0)))))
    if not stars:
        await message.answer("🏆 <b>Таблица лидеров</b>\n\n<blockquote>Пока пусто — сыграй и попади в топ!</blockquote>")
        return
    stars.sort(key=lambda x: x[1], reverse=True)
    snow.sort(key=lambda x: x[1], reverse=True)
    levels.sort(key=lambda x: x[1], reverse=True)

    def render_top(raw, field):
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, (name, val) in enumerate(raw[:10], start=1):
            place = medals[i - 1] if i <= 3 else f"{i}."
            short = (name or "Игрок").replace("\n", " ")[:16]
            if field == "balance":
                lines.append(f"{place} <b>{short}</b> — <b>{fmt(val)}⭐</b>")
            elif field == "snowflakes":
                lines.append(f"{place} <b>{short}</b> — <b>{int(val)} ❄️</b>")
            else:
                lines.append(f"{place} <b>{short}</b> — <b>Ур. {int(val)}</b>")
        return "<blockquote>" + ("\n".join(lines) if lines else "— пока пусто —") + "</blockquote>"

    await message.answer(
        f"🏆 <b>Таблица лидеров</b>\n\n"
        f"🏅 <b>По уровню</b>\n{render_top(levels, 'level')}\n\n"
        f"⭐ <b>По звёздам</b>\n{render_top(stars, 'balance')}\n\n"
        f"❄️ <b>По снежинкам</b>\n{render_top(snow, 'snowflakes')}"
    )


@dp.message(Command("bonus"))
async def cmd_bonus(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    p = await get_profile(uid)
    if not bonus_available(p):
        await message.answer(
            f"🎁 Бонус ещё не готов.\nОсталось: <b>{fmt_time(bonus_left(p))}</b>\n"
            f"⭐ Баланс: <b>{fmt(p.get('balance', 0.0))}⭐</b>"
        )
        return
    p["bonus_last"] = time.time()
    p["balance"] = round(float(p.get("balance", 0.0)) + BONUS_AMOUNT, 2)
    await set_profile(uid, p)
    await message.answer(
        f"🎁 Бонус получен: <b>+{fmt(BONUS_AMOUNT)}⭐</b>\n"
        f"⭐ Баланс: <b>{fmt(p['balance'])}⭐</b>"
    )


@dp.message(Command("play"))
async def cmd_play(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок", message.from_user.username)
    kb = InlineKeyboardBuilder()
    _btn(kb, "🎮 Играть", url=WEBAPP_URL)
    await message.answer("🚀 Открываю игру — жми кнопку ниже:", reply_markup=kb.as_markup())


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок", message.from_user.username)
    base = (
        "<b>Команды:</b>\n"
        "/start — профиль\n"
        "/cases — кейсы\n"
        "/chicken — коровка (с уровнями и машиной)\n"
        "/pvp — PvP-дуэль (2–5 игроков или бот)\n"
        "/upgrade — улучшение\n"
        "/giveaways — активные розыгрыши\n"
        "/join — присоединиться к розыгрышу\n"
        "/inv — инвентарь\n"
        "/equip — надеть NFT\n"
        "/equipsize — размер надетого NFT\n"
        "/unequip — снять NFT\n"
        "/top — топ игроков\n"
        "/bonus — бонус\n"
        "/gift — подарить ⭐\n"
        "/giftnft — подарить NFT\n"
        "/play — открыть игру\n"
        "/help — помощь"
    )
    if message.from_user.id in ADMIN_IDS:
        base += (
            "\n\n<b>Админ-команды:</b>\n"
            "/addnft &lt;ссылка&gt; [цена] [@username|id] — выдать NFT\n"
            "/resetstats — сбросить всем оборот=1000 и баланс=100\n"
            "/gwpanel — панель управления розыгрышами\n"
            "/giveaway — создать розыгрыш (пошагово)\n"
            "/delgiveaway &lt;id&gt; — удалить розыгрыш\n"
            "/delallgiveaways — удалить все активные"
        )
    await message.answer(base)


@dp.message(Command("cases"))
async def cmd_cases(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок", message.from_user.username)
    bal = await get_balance(message.from_user.id)
    await message.answer(
        f"🎰 <b>Кейсы</b>\n⭐ Баланс: <b>{fmt(bal)}⭐</b>\n\nВыбери кейс:",
        reply_markup=cases_kb(),
    )


def cases_kb():
    kb = InlineKeyboardBuilder()
    for k, c in CASES.items():
        _btn(kb, f"{c['name']} — {fmt(c['price'])}⭐", callback_data=f"case_open:{k}")
    kb.adjust(1)
    return kb.as_markup()


@dp.callback_query(F.data.startswith("case_open:"))
async def cb_case_open(call: CallbackQuery):
    key = call.data.split(":")[1]
    c = CASES[key]
    uid = call.from_user.id
    bal = await get_balance(uid)
    if bal < c["price"]:
        await call.answer(f"Недостаточно ⭐. Нужно {fmt(c['price'])}⭐", show_alert=True)
        return
    player_name = call.from_user.first_name or "Игрок"
    await register_user(uid, player_name, call.from_user.username)
    await change_balance(uid, -c["price"], player_name)
    await add_turnover(uid, c["price"])
    nft_bonus = _nft_bonus_multiplier(uid)
    prize = pick(c["pool"], nft_bonus)
    if prize["type"] == "money":
        bal = await change_balance(uid, prize["amount"], player_name)
        await call.message.edit_text(
            f"🎰 <b>{c['name']}</b>\n\n"
            f"💰 <b>{prize['name']}</b>\nЗачислено на баланс.\n\n"
            f"⭐ Баланс: <b>{fmt(bal)}⭐</b>"
        )
        await call.answer("Крутим...")
        return
    p = await get_profile(uid)
    inv = p.get("inventory", [])
    inv.append({"name": prize["name"], "slug": prize["slug"], "sell": prize["sell"]})
    p["inventory"] = inv
    await set_profile(uid, p)
    bal = p.get("balance", 0.0)
    new_idx = len(inv) - 1
    img = nft_image_url(prize["slug"])
    link = nft_link(prize["slug"])
    caption = (
        f'🎁 <b>{prize["name"]}</b>\n\n'
        f'<a href="{link}">Открыть подарок в Telegram</a>\n'
        f'В инвентаре · Продажа: <b>{fmt(prize["sell"])}⭐</b>\n\n'
        f'⭐ Баланс: <b>{fmt(bal)}⭐</b>'
    )
    kb = InlineKeyboardBuilder()
    _btn(kb, f"💰 Продать за {fmt(prize['sell'])}⭐", callback_data=f"sell_inv:{new_idx}")
    _btn(kb, "🎁 Открыть NFT", url=link)
    kb.adjust(1, 1)
    await send_photo_safe(call.message.chat.id, img, caption, reply_markup=kb.as_markup(), delete_msg=call.message)
    await call.answer("Подарок!")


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
        p["balance"] = round(float(p.get("balance", 0.0)) + float(item["sell"]), 2)
        p["inventory"] = inv
        data[str(uid)] = p
        _save_raw(data)
    new_bal = p["balance"]
    await call.answer(f"+{fmt(item['sell'])}⭐!", show_alert=True)
    await edit_or_photo(
        call, nft_image_url(item["slug"]),
        f"💸 <b>Продано:</b> {item['name']}\n"
        f"Зачислено: <b>+{fmt(item['sell'])}⭐</b>\n\n"
        f"⭐ Баланс: <b>{fmt(new_bal)}⭐</b>\n"
        f"🎒 Осталось NFT: <b>{len(inv)}</b>"
    )


@dp.message(Command("gift"))
async def cmd_gift(message: Message):
    args = message.text.split()
    if len(args) < 2:
        await message.answer("Использование: ответь на сообщение пользователя и напиши <code>/gift 5</code> (сумма в ⭐)")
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
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    await register_user(target.id, target.first_name or "Игрок", target.username)
    bal = await get_balance(uid)
    if bal < amount:
        await message.answer(f"Недостаточно ⭐. Баланс: {fmt(bal)}⭐")
        return
    await change_balance(uid, -amount, message.from_user.first_name)
    await add_turnover(uid, amount)
    new_t_bal = await change_balance(target.id, amount, target.first_name)
    await message.answer(
        f"🎁 Подарок отправлен!\n"
        f"Кому: <b>{target.first_name or 'Игрок'}</b>\n"
        f"Сумма: <b>{fmt(amount)}⭐</b>\n"
        f"Твой баланс: <b>{fmt(await get_balance(uid))}⭐</b>"
    )
    try:
        await bot.send_message(
            target.id,
            f"🎁 Тебе подарок от <b>{message.from_user.first_name or 'Игрока'}</b>!\n"
            f"Сумма: <b>{fmt(amount)}⭐</b>\n"
            f"Твой баланс: <b>{fmt(new_t_bal)}⭐</b>"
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
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    await register_user(target.id, target.first_name or "Игрок", target.username)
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


@dp.callback_query(F.data == "noop")
async def cb_noop(call: CallbackQuery):
    await call.answer()


# ─── ЧАТ-МЕМБЕР ────────────────────────────────────────────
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
                "👋 <b>Darkgram</b> на связи!\n\n"
                "Команды:\n"
                "/start — профиль\n"
                "/cases — кейсы\n"
                "/chicken — коровка (с уровнями и машиной)\n"
                "/pvp — PvP-дуэль (2–5 игроков или бот)\n"
                "/upgrade — улучшение\n"
                "/giveaways — активные розыгрыши\n"
                "/join — присоединиться к розыгрышу\n"
                "/inv — инвентарь\n"
                "/equip — надеть NFT\n"
                "/equipsize — размер надетого NFT\n"
                "/unequip — снять NFT\n"
                "/top — топ игроков\n"
                "/bonus — бонус\n"
                "/gift — подарить ⭐\n"
                "/giftnft — подарить NFT\n"
                "/play — открыть игру",
            )
        except Exception:
            pass
    elif new in ("left", "kicked"):
        await remove_chat(chat.id)


# ─── STARTUP / MAIN ────────────────────────────────────────
async def on_startup():
    await _maybe_reset_v2()   # один раз сбрасывает всем оборот=1000, баланс=100
    await _resume_giveaways()
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="Играть", web_app=WebAppInfo(url=WEBAPP_URL))
    )
    await bot.set_my_commands([
        BotCommand(command="start", description="Профиль"),
        BotCommand(command="cases", description="Кейсы"),
        BotCommand(command="chicken", description="Коровка (с уровнями и машиной)"),
        BotCommand(command="pvp", description="PvP-дуэль (2–5 игроков)"),
        BotCommand(command="upgrade", description="Улучшение"),
        BotCommand(command="giveaways", description="Активные розыгрыши"),
        BotCommand(command="join", description="Присоединиться к розыгрышу"),
        BotCommand(command="inv", description="Инвентарь"),
        BotCommand(command="equip", description="Надеть NFT"),
        BotCommand(command="equipsize", description="Размер надетого NFT"),
        BotCommand(command="unequip", description="Снять NFT"),
        BotCommand(command="top", description="Топ игроков"),
        BotCommand(command="bonus", description="Бонус"),
        BotCommand(command="gift", description="Подарить ⭐"),
        BotCommand(command="giftnft", description="Подарить NFT"),
        BotCommand(command="play", description="Открыть игру"),
        BotCommand(command="help", description="Помощь"),
        BotCommand(command="addnft", description="Выдать NFT (админ)"),
        BotCommand(command="resetstats", description="Сброс статистики (админ)"),
        BotCommand(command="gwpanel", description="Панель розыгрышей (админ)"),
    ])


async def main():
    await git_pull_data()   # один раз при старте (с -X ours)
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
