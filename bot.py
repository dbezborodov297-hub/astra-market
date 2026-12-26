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
BOT_TOKEN = "8873838451:AAFd-26aK1pIObOOLJCBT1FnceAN9HGs7hY"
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
START_BALANCE_MIN = 20.0
START_BALANCE_MAX = 25.0

_data_lock = asyncio.Lock()
_dirty = False

giveaways = {}
_giveaway_tasks = {}
_admin_drafts = {}


# ─── GIT СИНХРОНИЗАЦИЯ ──────────────────────────────────────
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
        await _run_git("pull", "--rebase", "origin", "main")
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
            rows.append({
                "id": uid_int,
                "name": v.get("name", "Игрок"),
                "avatar": v.get("avatar", ""),
                "balance": round(float(v.get("balance", 0)), 2),
                "snowflakes": int(v.get("snowflakes", 0)),
                "level": level_from_turnover(turnover),
                "turnover": round(turnover, 2),
                "nft_count": nft_count,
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
    if not os.path.exists(".git") or os.getenv("GITHUB_ACTIONS") != "true":
        _dirty = False
        return
    try:
        await export_leaderboard()
        await _run_git("config", "user.name", "astra-bot")
        await _run_git("config", "user.email", "bot@astra.local")
        await _run_git("pull", "--rebase", "origin", "main")
        await _run_git("add", DATA_FILE, LEADERBOARD_FILE)
        code, _, _ = await _run_git("diff", "--cached", "--quiet")
        if code != 0:
            await _run_git("commit", "-m", "update data [skip ci]")
            _, branch_out, _ = await _run_git("rev-parse", "--abbrev-ref", "HEAD")
            branch = branch_out.strip() or "main"
            await _run_git("push", "origin", f"HEAD:{branch}")
        _dirty = False
    except Exception as e:
        print("git_commit_data error:", e)


async def _sync_now():
    try:
        await git_commit_data(force=True)
    except Exception as e:
        print("_sync_now error:", e)


async def periodic_git_sync():
    while True:
        await asyncio.sleep(90)
        try:
            await git_pull_data()
            await _sync_now()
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
        "turnover": 0.0,
        "avatar": "",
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
    rec.setdefault("turnover", 0.0)
    rec.setdefault("avatar", "")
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


async def fetch_avatar_url(uid: int) -> str:
    try:
        photos = await bot.get_user_profile_photos(uid, limit=1)
        if photos.total_count > 0:
            file_id = photos.photos[0][0].file_id
            file = await bot.get_file(file_id)
            return f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file.file_path}"
    except Exception as e:
        print("fetch_avatar_url error:", e)
    return ""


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
    try:
        p2 = get_profile_sync(user_id)
        if not p2.get("avatar"):
            av = await fetch_avatar_url(user_id)
            if av:
                p2["avatar"] = av
                await set_profile(user_id, p2)
    except Exception as e:
        print("register_user avatar error:", e)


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
    await _sync_now()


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


# ─── АДМИН-ПАНЕЛЬ РОЗЫГРЫШЕЙ ────────────────────────────────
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
        "id": gid,
        "slug": d["slug"],
        "name": d["name"],
        "chat_id": d.get("chat_id", call.message.chat.id),
        "creator": uid,
        "winners": int(d["winners"]),
        "participants": [],
        "participants_names": {},
        "created_at": int(time.time()),
        "ends_at": ends_at,
        "finished": False,
        "deleted": False,
        "winner_ids": [],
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
    await _sync_now()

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
    await _sync_now()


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
    await _sync_now()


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
    await _sync_now()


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


# ─── PVP ────────────────────────────────────────────────────
PVP_ROUNDS = 5
PVP_MAX_PLAYERS = 4
PVP_MIN_PLAYERS = 2
PVP_ROUND_DURATION = 5.6

pvp_challenges = {}
pvp_games = {}
_pvp_seq = 0


def _case_value(item: dict) -> float:
    if item.get("type") == "money":
        return float(item.get("amount", 0))
    return float(item.get("sell", 0))


def _pvp_multiplier(scars: float) -> float:
    if scars >= 350:
        return 6.0
    if scars >= 200:
        return 5.0
    if scars >= 120:
        return 4.2
    if scars >= 80:
        return 3.4
    if scars >= 50:
        return 2.8
    if scars >= 30:
        return 2.2
    return 1.0


def _pvp_rounds_kb(game_id: str):
    kb = InlineKeyboardBuilder()
    _btn(kb, "▶️ Следующий раунд", callback_data=f"pvp_round:{game_id}")
    kb.adjust(1)
    return kb.as_markup()


def _pvp_finish_text(g: dict) -> str:
    players = g["players"]
    lines = ["🏁 <b>Дуэль завершена!</b>", "", "🩸 <b>Шрамы:</b>"]
    ordered = sorted(players, key=lambda p: p["scars"], reverse=True)
    medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
    for i, p in enumerate(ordered):
        m = medals[i] if i < len(medals) else f"{i+1}."
        lines.append(f"{m} <b>{p['name']}</b> — {fmt(p['scars'])}⭐")
    lines.append("")
    top = ordered[0]["scars"]
    winners = [p for p in ordered if abs(p["scars"] - top) < 1e-9]
    bet = g["bet"]
    bank = g["bank"]

    if len(winners) == len(players):
        lines.append("🤝 <b>Полная ничья!</b> Все ставки возвращаются.")
        return "\n".join(lines)

    if len(winners) == 1:
        w = winners[0]
        mult = _pvp_multiplier(w["scars"])
        payout = round(bank * mult, 2)
        lines.append(f"🏆 Победитель: <b>{w['name']}</b>!")
        lines.append(f"🩸 Шрамы: <b>{fmt(w['scars'])}⭐</b> → множитель <b>×{fmt(mult)}</b>")
        lines.append(f"💰 Банк: <b>{fmt(bank)}⭐</b>")
        lines.append(f"💎 Получает: <b>{fmt(payout)}⭐</b>")
    else:
        share = round(bank / len(winners), 2)
        names = ", ".join(f"<b>{w['name']}</b>" for w in winners)
        lines.append(f"🤝 Ничья лидеров: {names}")
        lines.append(f"Банк делится: по <b>{fmt(share)}⭐</b> каждому")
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


@dp.message(Command("pvp"))
async def cmd_pvp(message: Message):
    args = message.text.split()
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")

    if len(args) < 2:
        await message.answer(
            "⚔️ <b>PvP-дуэль (2–4 игрока)</b>\n\n"
            "Использование:\n"
            "• Ответь на сообщение игрока и напиши <code>/pvp 5</code> — ставка 5⭐\n"
            "• <code>/pvp 5 2</code> — ставка 5⭐, кейс 2\n\n"
            "Правила: 5 раундов, каждый открывает кейс. NFT падают в инвентарь. "
            "Победитель по шрамам получает банк × множитель:\n"
            "30–49 → ×2.2 · 50–79 → ×2.8 · 80–119 → ×3.4 · 120–199 → ×4.2 · 200+ → ×5.0"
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
        await message.answer(f"Недостаточно ⭐. Баланс: {fmt(bal)}⭐")
        return
    tbal = await get_balance(target.id)
    if tbal < bet:
        await message.answer(f"У соперника недостаточно ⭐ ({fmt(tbal)}⭐)")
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
            str(uid): {"uid": uid, "name": message.from_user.first_name or "Игрок", "status": "accepted"}
        },
        "invited": {
            str(target.id): {"uid": target.id, "name": target.first_name or "Игрок", "status": "pending"}
        },
        "created": time.time(),
        "started": False,
    }
    pvp_challenges[cid] = challenge

    kb = InlineKeyboardBuilder()
    _btn(kb, f"✅ Присоединиться · {fmt(bet)}⭐", callback_data=f"pvp_join:{cid}")
    _btn(kb, "❌ Отклонить", callback_data=f"pvp_decline:{cid}")
    _btn(kb, "🚀 Начать дуэль", callback_data=f"pvp_start:{cid}")
    kb.adjust(1)

    await message.answer(
        f"⚔️ <b>Вызов на дуэль!</b>\n\n"
        f"Организатор: <b>{challenge['creator_name']}</b>\n"
        f"Кейс: <b>{c['name']}</b>\n"
        f"Ставка: <b>{fmt(bet)}⭐</b> с каждого\n"
        f"Раундов: <b>{PVP_ROUNDS}</b>\n"
        f"Игроков: до <b>{PVP_MAX_PLAYERS}</b>\n\n"
        f"<b>{target.first_name or 'Игрок'}</b>, присоединяйся!\n"
        f"Победитель забирает банк × множитель от шрамов.",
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
        await call.answer(f"Недостаточно ⭐ ({fmt(bal)}⭐)", show_alert=True)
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
            f"Ставка: <b>{fmt(ch['bet'])}⭐</b>\n"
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
            f"Ставка: <b>{fmt(ch['bet'])}⭐</b>\n\n"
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
            await call.answer(f"У {p['name']} недостаточно ⭐", show_alert=True)
            return

    for p in players:
        await change_balance(p["uid"], -bet, p["name"])
        await add_turnover(p["uid"], bet)
    ch["started"] = True
    await _sync_now()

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
            f"Банк: <b>{fmt(g['bank'])}⭐</b>\n"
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

    steps = 4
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
        await asyncio.sleep(total_delay / steps)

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
        nft_bonus = _nft_bonus_multiplier(p["uid"])
        prize = pick(c["pool"], nft_bonus)
        val = _case_value(prize)
        p["scars"] = round(p["scars"] + val, 2)
        if prize["type"] == "nft":
            p["nfts"] = p.get("nfts", 0) + 1
            await add_nft_to_inventory(p["uid"], prize)
            lines.append(f"👤 <b>{p['name']}</b>: 🎁 {prize['name']} (+{fmt(val)}⭐, NFT в инвентарь)")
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


# ─── УЛУЧШЕНИЕ ──────────────────────────────────────────────
upg_sessions = {}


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
    kb.adjust(2, 2)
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
    lines.append(f"Ставка: <b>{stake_type or '-'}</b> {fmt(stake_val) if stake_type=='stars' else ''}")
    lines.append(f"Цель: <b>{target_type or '-'}</b> {fmt(target_val) if target_type=='stars' else ''}")
    lines.append(f"🎯 Шанс: <b>{round(chance*100)}%</b>")
    return "\n".join(lines)


@dp.message(Command("upgrade"))
async def cmd_upgrade(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    upg_sessions.setdefault(uid, {})
    await message.answer(upg_text(uid), reply_markup=upg_main_kb(uid))


@dp.callback_query(F.data.startswith("upg_stake:"))
async def cb_upg_stake(call: CallbackQuery):
    uid = call.from_user.id
    kind = call.data.split(":")[1]
    upg_sessions.setdefault(uid, {})["stake_type"] = kind
    if kind == "stars":
        await call.message.edit_text("⭐ <b>Введи сумму ставки в звёздах</b> (например 5):")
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
        await call.message.edit_text("🎯 <b>Введи желаемую сумму в звёздах</b> (например 20):")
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
        upg_text(uid) + f"\n\n🎯 Шанс: <b>{round(chance*100)}%</b>",
        reply_markup=upg_main_kb(uid),
    )


@dp.message(Command("upgspin"))
async def cmd_upgspin(message: Message):
    uid = message.from_user.id
    st = upg_sessions.get(uid)
    if not st or "stake_val" not in st or "target_val" not in st:
        await message.answer("Сначала настрой ставку и цель: /upgrade")
        return
    stake_val = float(st.get("stake_val", 0))
    target_val = float(st.get("target_val", 0))
    chance = upg_chance(stake_val, target_val)

    if st.get("stake_type") == "stars":
        bal = await get_balance(uid)
        if bal < stake_val:
            await message.answer("Недостаточно ⭐")
            return
        await change_balance(uid, -stake_val)
        await add_turnover(uid, stake_val)
    else:
        item = await remove_nft_from_inventory(uid, int(st.get("stake_idx", -1)))
        if not item:
            await message.answer("NFT не найден")
            return

    win = random.random() < chance
    if win:
        if st.get("target_type") == "stars":
            await change_balance(uid, target_val)
        else:
            await message.answer("🎁 Ты улучшил NFT до цели!")
    await message.answer(
        f"🎡 <b>Улучшение</b>\n\n"
        f"Шанс: <b>{round(chance*100)}%</b>\n"
        f"Результат: <b>{'Победа! 🎉' if win else 'Проигрыш 😔'}</b>"
    )
    await _sync_now()


# ─── КРАШ-РАКЕТКА ───────────────────────────────────────────
crash_games = {}
_crash_seq = 0
CRASH_LOBBY_SECONDS = 35.0
CRASH_MIN_PLAYERS = 1
CRASH_MAX_PLAYERS = 15


def crash_kb(gid: str, running: bool):
    kb = InlineKeyboardBuilder()
    if not running:
        _btn(kb, "🚀 Зайти в игру", callback_data=f"crash_join:{gid}")
    else:
        _btn(kb, "💰 Забрать", callback_data=f"crash_cashout:{gid}")
    kb.adjust(1)
    return kb.as_markup()


def crash_text(g: dict, lobby_left: int = 0) -> str:
    lines = ["🚀 <b>Краш-ракетка</b>", "━━━━━━━━━━━━━━"]
    if g.get("running"):
        lines.append(f"Множитель: <b>×{fmt(g.get('mult', 1.0))}</b>")
    else:
        lines.append(f"⏳ Набор: <b>{lobby_left} сек</b>")
    lines.append(f"Игроков: <b>{len(g.get('players', []))} / {CRASH_MAX_PLAYERS}</b>")
    lines.append("")
    lines.append("👥 <b>Игроки:</b>")
    if not g.get("players"):
        lines.append("• пока никого")
    for p in g.get("players", []):
        if p.get("cashed"):
            status = f"забрал ×{fmt(p.get('cash_mult', 1.0))}"
        elif g.get("running"):
            status = "в игре"
        else:
            status = "ждёт старта"
        lines.append(f"• <b>{p['name']}</b> — {fmt(p['bet'])}⭐ ({status})")
    return "\n".join(lines)


async def _safe_edit_crash(g: dict, text: str, kb):
    try:
        await bot.edit_message_text(text, chat_id=g["chat_id"], message_id=g["message_id"], reply_markup=kb)
    except TelegramBadRequest:
        pass
    except Exception:
        pass


async def _crash_lobby(gid: str):
    g = crash_games.get(gid)
    if not g:
        return
    start_ts = time.time()
    while time.time() - start_ts < CRASH_LOBBY_SECONDS:
        if gid not in crash_games:
            return
        left = int(CRASH_LOBBY_SECONDS - (time.time() - start_ts))
        if left <= 0:
            break
        await _safe_edit_crash(g, crash_text(g, left), crash_kb(gid, False))
        await asyncio.sleep(1.0)
    if gid not in crash_games:
        return
    if not g["players"]:
        g["finished"] = True
        crash_games.pop(gid, None)
        await _safe_edit_crash(g, "🚀 <b>Краш-ракетка отменена</b>\n\nНикто не зашёл.", InlineKeyboardBuilder().as_markup())
        return
    await _crash_run(gid, g)


async def _crash_run(gid: str, g: dict):
    g["running"] = True
    g["mult"] = 1.0
    g["started_at"] = time.time()
    crash_point = random.uniform(1.15, 6.0)
    g["crash_point"] = crash_point
    last_edit = 0.0
    while gid in crash_games and g.get("running"):
        elapsed = time.time() - g["started_at"]
        cur_mult = round(1.0 + elapsed * 0.35, 2)
        if cur_mult >= crash_point:
            g["mult"] = round(crash_point, 2)
            g["running"] = False
            g["crashed"] = True
            break
        g["mult"] = cur_mult
        now = time.time()
        if now - last_edit >= 0.8:
            last_edit = now
            await _safe_edit_crash(g, crash_text(g), crash_kb(gid, True))
        await asyncio.sleep(0.2)
    if gid not in crash_games:
        return
    crash_games.pop(gid, None)
    results = []
    for p in g["players"]:
        if p.get("cashed"):
            payout = round(p["bet"] * p.get("cash_mult", 1.0), 2)
            await change_balance(p["uid"], payout)
            await add_snowflakes(p["uid"], 1)
            await add_turnover(p["uid"], p["bet"])
            results.append(f"✅ <b>{p['name']}</b> забрал {fmt(payout)}⭐ (×{fmt(p.get('cash_mult', 1.0))})")
        else:
            await add_turnover(p["uid"], p["bet"])
            results.append(f"❌ <b>{p['name']}</b> потерял {fmt(p['bet'])}⭐")
    await _safe_edit_crash(g, f"💥 <b>Краш! Ракета взорвалась на ×{fmt(g['mult'])}</b>\n\n" + "\n".join(results), InlineKeyboardBuilder().as_markup())
    await _sync_now()


@dp.message(Command("crash"))
async def cmd_crash(message: Message):
    global _crash_seq
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    args = message.text.split()
    if len(args) < 2:
        await message.answer(
            "🚀 <b>Краш-ракетка</b>\n\n"
            "Использование: <code>/crash 5</code> — ставка 5⭐\n"
            f"Набор в игру: <b>{int(CRASH_LOBBY_SECONDS)} секунд</b>. Можно играть одному.\n"
            "Нажми «Зайти в игру», затем в любой момент — «💰 Забрать».\n"
            "За игру начисляются ❄️ снежинки."
        )
        return
    try:
        bet = float(args[1].replace(",", "."))
    except Exception:
        await message.answer("Неверная ставка. Пример: <code>/crash 5</code>")
        return
    if bet <= 0:
        await message.answer("Ставка должна быть больше 0")
        return
    bal = await get_balance(uid)
    if bal < bet:
        await message.answer(f"Недостаточно ⭐. Баланс: {fmt(bal)}⭐")
        return
    _crash_seq += 1
    gid = f"cr{int(time.time())}_{_crash_seq}"
    g = {
        "id": gid, "chat_id": message.chat.id, "message_id": None,
        "players": [{"uid": uid, "name": message.from_user.first_name or "Игрок", "bet": bet, "cashed": False, "cash_mult": 0.0}],
        "running": False, "mult": 1.0, "crashed": False, "finished": False,
    }
    crash_games[gid] = g
    await change_balance(uid, -bet)
    sent = await message.answer(crash_text(g, int(CRASH_LOBBY_SECONDS)), reply_markup=crash_kb(gid, False))
    g["message_id"] = sent.message_id
    asyncio.create_task(_crash_lobby(gid))


@dp.callback_query(F.data.startswith("crash_join:"))
async def cb_crash_join(call: CallbackQuery):
    gid = call.data.split(":")[1]
    g = crash_games.get(gid)
    if not g or g.get("running") or g.get("crashed") or g.get("finished"):
        await call.answer("Игра уже началась", show_alert=True)
        return
    if len(g["players"]) >= CRASH_MAX_PLAYERS:
        await call.answer("Игроков уже максимум (15)", show_alert=True)
        return
    if any(p["uid"] == call.from_user.id for p in g["players"]):
        await call.answer("Ты уже в игре")
        return
    base_bet = g["players"][0]["bet"] if g["players"] else 0
    bal = await get_balance(call.from_user.id)
    if bal < base_bet:
        await call.answer(f"Нужно {fmt(base_bet)}⭐", show_alert=True)
        return
    await change_balance(call.from_user.id, -base_bet)
    g["players"].append({"uid": call.from_user.id, "name": call.from_user.first_name or "Игрок", "bet": base_bet, "cashed": False, "cash_mult": 0.0})
    await call.answer("Ты в игре! 🚀")
    await _safe_edit_crash(g, crash_text(g, int(CRASH_LOBBY_SECONDS)), crash_kb(gid, False))


@dp.callback_query(F.data.startswith("crash_cashout:"))
async def cb_crash_cashout(call: CallbackQuery):
    gid = call.data.split(":")[1]
    g = crash_games.get(gid)
    if not g or not g.get("running"):
        await call.answer("Игра не идёт", show_alert=True)
        return
    for p in g["players"]:
        if p["uid"] == call.from_user.id:
            if p.get("cashed"):
                await call.answer("Ты уже забрал", show_alert=True)
                return
            p["cashed"] = True
            p["cash_mult"] = g["mult"]
            await call.answer(f"Забрано ×{fmt(g['mult'])}! 💰")
            await _safe_edit_crash(g, crash_text(g), crash_kb(gid, True))
            return
    await call.answer("Ты не в игре", show_alert=True)


# ─── МИННОЕ ПОЛЕ ────────────────────────────────────────────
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
            _btn(kb, "✅", callback_data="noop")
        elif finished and lost and grid[i]:
            _btn(kb, "💥", callback_data="noop")
        elif finished:
            _btn(kb, "⬜", callback_data="noop")
        else:
            _btn(kb, "🔵", callback_data=f"mine_click:{i}")
    kb.adjust(*([size] * size))
    if g["active"] and g["opened"]:
        _btn(kb, "💰 Забрать", callback_data="mine_cashout")
        kb.adjust(*([size] * size), 1)
    return kb.as_markup()


def mine_settings_kb(st: dict):
    kb = InlineKeyboardBuilder()
    _btn(kb, f"💵 Ставка: {fmt(st['bet'])}⭐", callback_data="noop")
    _btn(kb, "➖", callback_data="mine_bet:minus")
    _btn(kb, "➕", callback_data="mine_bet:plus")
    _btn(kb, f"💣 Мин: {st['mines']}", callback_data="noop")
    _btn(kb, "3", callback_data="mine_mines:3")
    _btn(kb, "5", callback_data="mine_mines:5")
    _btn(kb, "8", callback_data="mine_mines:8")
    _btn(kb, "▶ Начать игру (5×5)", callback_data="mine_start")
    kb.adjust(3, 3, 1)
    return kb.as_markup()


@dp.message(Command("mine"))
async def cmd_mine(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    if uid not in mine_settings:
        mine_settings[uid] = {"mines": 5, "bet": 1.0}
    st = mine_settings[uid]
    bal = await get_balance(uid)
    await message.answer(
        f"💣 <b>Минное поле 5×5</b>\n⭐ Баланс: <b>{fmt(bal)}⭐</b>\n\n"
        "Выбери ставку и количество мин, затем начни игру.\n"
        "Открывай 🔵, не попади на 💥.",
        reply_markup=mine_settings_kb(st),
    )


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
        await call.answer("Недостаточно ⭐", show_alert=True)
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
    await add_turnover(uid, bet)
    step = mine_step_mult(size, mines)
    max_m = mine_max_mult(size, mines)
    g = mine_games[uid]
    await call.message.edit_text(
        f"💣 <b>Минное поле</b>\n"
        f"Ставка: {fmt(bet)}⭐ · Мин: {mines}\n"
        f"Открыто: 0 / {size*size - mines}\n"
        f"Множитель за клетку: ×{step} · Максимум ×{max_m}\n\n"
        "Жми 🔵:",
        reply_markup=mine_grid_kb(g),
    )
    await call.answer()
    await _sync_now()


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
            f"💥 <b>Мина!</b>\nСтавка {fmt(g['bet'])}⭐ потеряна.\n\n"
            f"⭐ Баланс: <b>{fmt(bal)}⭐</b>",
            reply_markup=mine_grid_kb(g),
        )
        await call.answer("Мина!")
        await _sync_now()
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
            f"🎉 <b>Поле пройдено!</b>\nВыигрыш: <b>{fmt(g['win'])}⭐</b>\n\n"
            f"⭐ Баланс: <b>{fmt(bal)}⭐</b>"
        )
        await call.answer("Победа!")
        await _sync_now()
        return
    await call.message.edit_text(
        f"💣 <b>Минное поле</b>\n"
        f"Ставка: {fmt(g['bet'])}⭐ · Мин: {g['mines']}\n"
        f"Открыто: {len(g['opened'])} / {safe_total}\n"
        f"Выигрыш: <b>{fmt(g['win'])}⭐</b> (×{mult})\n\n"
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
    await call.message.edit_text(f"💰 Забрано <b>{fmt(g['win'])}⭐</b>\n\n⭐ Баланс: <b>{fmt(bal)}⭐</b>")
    await call.answer("Забрано")
    await _sync_now()


@dp.callback_query(F.data == "noop")
async def cb_noop(call: CallbackQuery):
    await call.answer()


# ─── ПОДАРКИ ────────────────────────────────────────────────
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
    await register_user(uid, message.from_user.first_name or "Игрок")
    await register_user(target.id, target.first_name or "Игрок")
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
    await _sync_now()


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
    await _sync_now()


# ─── ПРОЧИЕ КОМАНДЫ ────────────────────────────────────────
def profile_text(profile: dict) -> str:
    name = profile.get("name", "Игрок")
    bal = profile.get("balance", 0.0)
    inv = len(profile.get("inventory", []))
    snow = profile.get("snowflakes", 0)
    turnover = float(profile.get("turnover", 0.0))
    lvl = level_from_turnover(turnover)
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
        f"{bonus_line}\n"
        f"━━━━━━━━━━━━━━\n"
        f"<b>Команды:</b>\n"
        f"/cases — кейсы\n"
        f"/mine — минное поле\n"
        f"/pvp — PvP-дуэль\n"
        f"/crash — краш-ракетка\n"
        f"/upgrade — улучшение\n"
        f"/giveaways — активные розыгрыши\n"
        f"/join — присоединиться к розыгрышу\n"
        f"/inv — инвентарь\n"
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
    await register_user(uid, name)
    p = await get_profile(uid)
    await message.answer(profile_text(p))
    await _sync_now()


@dp.message(Command("top"))
async def cmd_top(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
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
    await register_user(uid, message.from_user.first_name or "Игрок")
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
    await _sync_now()


@dp.message(Command("play"))
async def cmd_play(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    kb = InlineKeyboardBuilder()
    _btn(kb, "🎮 Играть", url=WEBAPP_URL)
    await message.answer("🚀 Открываю игру — жми кнопку ниже:", reply_markup=kb.as_markup())


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    base = (
        "<b>Команды:</b>\n"
        "/start — профиль\n"
        "/cases — кейсы\n"
        "/mine — минное поле\n"
        "/pvp — PvP-дуэль\n"
        "/crash — краш-ракетка\n"
        "/upgrade — улучшение\n"
        "/giveaways — активные розыгрыши\n"
        "/join — присоединиться к розыгрышу\n"
        "/inv — инвентарь\n"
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
            "/gwpanel — панель управления розыгрышами\n"
            "/giveaway — создать розыгрыш (пошагово)\n"
            "/delgiveaway &lt;id&gt; — удалить розыгрыш\n"
            "/delallgiveaways — удалить все активные\n"
            "/gw_time &lt;id&gt; &lt;мин&gt; — изменить время\n"
            "/gw_winners &lt;id&gt; &lt;n&gt; — изменить число победителей"
        )
    await message.answer(base)


@dp.message(Command("cases"))
async def cmd_cases(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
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


def inv_kb(profile: dict):
    kb = InlineKeyboardBuilder()
    inv = profile.get("inventory", [])
    for i, item in enumerate(inv[:10]):
        _btn(kb, f"💰 {item['name']} — {fmt(item['sell'])}⭐", callback_data=f"sell_inv:{i}")
    kb.adjust(1)
    return kb.as_markup()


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
        lines.append(f"{i+1}. <b>{item['name']}</b> — {fmt(item['sell'])}⭐")
    lines.append("\nНажми на подарок ниже, чтобы продать:")
    await message.answer("\n".join(lines), reply_markup=inv_kb(p))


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
    await register_user(uid, player_name)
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
        await _sync_now()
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
    await _sync_now()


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
    await _sync_now()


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
                "/mine — минное поле\n"
                "/pvp — PvP-дуэль\n"
                "/crash — краш-ракетка\n"
                "/upgrade — улучшение\n"
                "/giveaways — активные розыгрыши\n"
                "/join — присоединиться к розыгрышу\n"
                "/inv — инвентарь\n"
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
    await _resume_giveaways()
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="Играть", web_app=WebAppInfo(url=WEBAPP_URL))
    )
    await bot.set_my_commands([
        BotCommand(command="start", description="Профиль"),
        BotCommand(command="cases", description="Кейсы"),
        BotCommand(command="mine", description="Минное поле"),
        BotCommand(command="pvp", description="PvP-дуэль (2–4 игрока)"),
        BotCommand(command="crash", description="Краш-ракетка"),
        BotCommand(command="upgrade", description="Улучшение"),
        BotCommand(command="giveaways", description="Активные розыгрыши"),
        BotCommand(command="join", description="Присоединиться к розыгрышу"),
        BotCommand(command="inv", description="Инвентарь"),
        BotCommand(command="top", description="Топ игроков"),
        BotCommand(command="bonus", description="Бонус"),
        BotCommand(command="gift", description="Подарить ⭐"),
        BotCommand(command="giftnft", description="Подарить NFT"),
        BotCommand(command="play", description="Открыть игру"),
        BotCommand(command="help", description="Помощь"),
        BotCommand(command="gwpanel", description="Панель розыгрышей (админ)"),
    ])


async def main():
    await git_pull_data()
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
