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
    MenuButtonWebApp,
    Message,
    WebAppInfo,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

# ⬇⬇⬇ ВСТАВЬ СВОЙ ТОКЕН ⬇⬇⬇
BOT_TOKEN = "8873838451:AAGBnWjhCbxG4P5ORz8zDDFQJxNcKdLrEkI"
# ⬆⬆⬆ ВСТАВЬ СВОЙ ТОКЕН ⬆⬆⬆

WEBAPP_URL = "https://dbezborodov297-hub.github.io/astra-market/?v=2"

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

DATA_FILE = "data.json"
BONUS_INTERVAL = 600   # 10 минут
BONUS_AMOUNT = 0.05

_data_lock = asyncio.Lock()
_dirty = False


# ─── ХРАНИЛИЩЕ (data.json в репозитории) ────────────────────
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
            code, out, err = await _run_git("push", "origin", f"HEAD:{branch}")
            print("git push:", code, err.strip())
        _dirty = False
    except Exception as e:
        print("git_commit_data error:", e)


async def periodic_git_sync():
    while True:
        await asyncio.sleep(120)  # каждые 2 минуты
        try:
            await git_commit_data()
        except Exception as e:
            print("periodic_git_sync error:", e)


# ─── ПРОФИЛЬ / ПОЛЬЗОВАТЕЛИ ─────────────────────────────────
def _default_profile(name: str = "Игрок") -> dict:
    return {
        "name": name,
        "balance": 2.5,
        "bonus_last": 0,
        "inventory": [],
    }


async def get_profile(uid: int) -> dict:
    data = _load_raw()
    rec = data.get(str(uid))
    if not isinstance(rec, dict):
        rec = _default_profile()
    if "balance" not in rec:
        rec["balance"] = 2.5
    if "name" not in rec:
        rec["name"] = "Игрок"
    if "bonus_last" not in rec:
        rec["bonus_last"] = 0
    if "inventory" not in rec or not isinstance(rec["inventory"], list):
        rec["inventory"] = []
    return rec


async def set_profile(uid: int, profile: dict):
    async with _data_lock:
        data = _load_raw()
        data[str(uid)] = profile
        _save_raw(data)


async def get_balance(uid: int) -> float:
    p = await get_profile(uid)
    return float(p.get("balance", 2.5))


async def change_balance(uid: int, delta: float, name: str = None) -> float:
    p = await get_profile(uid)
    new_bal = round(float(p.get("balance", 2.5)) + delta, 2)
    p["balance"] = new_bal
    if name:
        p["name"] = name
    await set_profile(uid, p)
    return new_bal


async def register_user(user_id: int, name: str):
    p = await get_profile(user_id)
    if name:
        p["name"] = name
    async with _data_lock:
        data = _load_raw()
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
        except Exception:
            pass
        await asyncio.sleep(0.05)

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
        except Exception:
            pass
        await asyncio.sleep(0.05)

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
def main_menu(profile: dict):
    ready = bonus_available(profile)
    inv_count = len(profile.get("inventory", []))
    kb = InlineKeyboardBuilder()
    kb.button(text="🎰 Кейсы", callback_data="menu_cases")
    kb.button(text="💣 Минное поле", callback_data="menu_mine")
    kb.button(text=f"🎒 Инвентарь ({inv_count})", callback_data="menu_inv")
    kb.button(text="🏆 Топ игроков", callback_data="top")
    if ready:
        kb.button(text=f"🎁 Забрать бонус +{fmt(BONUS_AMOUNT)}", callback_data="claim_bonus")
    else:
        kb.button(text=f"⏳ Бонус через {fmt_time(bonus_left(profile))}", callback_data="bonus_wait")
    kb.button(text="🎮 Открыть игру", web_app=WebAppInfo(url=WEBAPP_URL))
    kb.adjust(1, 1, 1, 1, 1, 1)
    return kb.as_markup()


def cases_menu():
    kb = InlineKeyboardBuilder()
    for k, c in CASES.items():
        kb.button(text=f"{c['name']} — {fmt(c['price'])} ГРАМ", callback_data=f"case_open:{k}")
    kb.button(text="⬅ В меню", callback_data="menu_main")
    kb.adjust(1, 1, 1, 1)
    return kb.as_markup()


def mine_settings_menu(uid: int):
    st = mine_settings.get(uid, {"mines": 5, "bet": 1.0})
    kb = InlineKeyboardBuilder()
    kb.button(text=f"Ставка: {fmt(st['bet'])} ГРАМ", callback_data="noop")
    kb.button(text="➖", callback_data="mine_bet:minus")
    kb.button(text="➕", callback_data="mine_bet:plus")
    kb.button(text=f"Мин: {st['mines']}", callback_data="noop")
    kb.button(text="3", callback_data="mine_mines:3")
    kb.button(text="5", callback_data="mine_mines:5")
    kb.button(text="8", callback_data="mine_mines:8")
    kb.button(text="▶ Начать игру (5×5)", callback_data="mine_start")
    kb.button(text="⬅ В меню", callback_data="menu_main")
    kb.adjust(3, 3, 1, 1, 1)
    return kb.as_markup()


mine_games = {}
mine_settings = {}  # uid -> {"mines": 5, "bet": 1.0}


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


def inv_menu(profile: dict):
    kb = InlineKeyboardBuilder()
    inv = profile.get("inventory", [])
    if not inv:
        kb.button(text="⬅ В меню", callback_data="menu_main")
        return kb.as_markup()
    for i, item in enumerate(inv[:10]):
        kb.button(
            text=f"💰 Продать {item['name']} ({fmt(item['sell'])} ГРАМ)",
            callback_data=f"sell_inv:{i}",
        )
    kb.button(text="⬅ В меню", callback_data="menu_main")
    kb.adjust(1)
    return kb.as_markup()


def profile_text(profile: dict) -> str:
    name = profile.get("name", "Игрок")
    bal = profile.get("balance", 2.5)
    ready = bonus_available(profile)
    if ready:
        bonus_line = "🎁 Бонус доступен!"
    else:
        bonus_line = f"⏳ Бонус через {fmt_time(bonus_left(profile))}"
    return (
        f"🎮 <b>Astra Market</b>\n"
        f"━━━━━━━━━━━━━━\n"
        f"👤 <b>{name}</b>\n"
        f"💎 Баланс: <b>{fmt(bal)} ГРАМ</b>\n"
        f"🎒 NFT в инвентаре: <b>{len(profile.get('inventory', []))}</b>\n"
        f"{bonus_line}\n"
        f"━━━━━━━━━━━━━━\n"
        f"Выбирай раздел:"
    )


# ─── ГЛАВНОЕ МЕНЮ ────────────────────────────────────────────
@dp.callback_query(F.data == "menu_main")
async def cb_menu_main(call: CallbackQuery):
    p = await get_profile(call.from_user.id)
    if call.from_user.first_name:
        p["name"] = call.from_user.first_name
        await set_profile(call.from_user.id, p)
    await register_user(call.from_user.id, call.from_user.first_name or p["name"])
    await call.message.edit_text(profile_text(p), reply_markup=main_menu(p))
    await call.answer()


@dp.callback_query(F.data == "bonus_wait")
async def cb_bonus_wait(call: CallbackQuery):
    p = await get_profile(call.from_user.id)
    await call.answer(f"Бонус будет доступен через {fmt_time(bonus_left(p))}", show_alert=True)


@dp.callback_query(F.data == "claim_bonus")
async def cb_claim_bonus(call: CallbackQuery):
    p = await get_profile(call.from_user.id)
    if not bonus_available(p):
        await call.answer(f"Бонус ещё не готов — через {fmt_time(bonus_left(p))}", show_alert=True)
        return
    p["bonus_last"] = time.time()
    p["balance"] = round(float(p.get("balance", 2.5)) + BONUS_AMOUNT, 2)
    await set_profile(call.from_user.id, p)
    await call.answer(f"+{fmt(BONUS_AMOUNT)} ГРАМ!", show_alert=True)
    await call.message.edit_text(profile_text(p), reply_markup=main_menu(p))


# ─── КЕЙСЫ ───────────────────────────────────────────────────
@dp.callback_query(F.data == "menu_cases")
async def cb_menu_cases(call: CallbackQuery):
    bal = await get_balance(call.from_user.id)
    await call.message.edit_text(
        f"🎰 <b>Кейсы</b>\n💎 Баланс: <b>{fmt(bal)} ГРАМ</b>\n\nВыбери кейс:",
        reply_markup=cases_menu(),
    )
    await call.answer()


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

    # Если открыто в группе — запомним чат, чтобы не дублировать новость в этот же чат
    src_chat = call.message.chat.id if call.message.chat.type in ("group", "supergroup") else None

    if prize["type"] == "money":
        bal = await change_balance(uid, prize["amount"], player_name)
        await call.message.edit_text(
            f"🎰 <b>{c['name']}</b>\n\n"
            f"💰 <b>{prize['name']}</b>\nЗачислено на баланс.\n\n"
            f"💎 Баланс: <b>{fmt(bal)} ГРАМ</b>",
            reply_markup=main_menu(await get_profile(uid)),
        )
        await call.answer("Крутим...")
        asyncio.create_task(broadcast_news(
            f"🎉 Пользователь <b>{player_name}</b> открыл <b>{c['name']}</b> и выиграл <b>{prize['name']}</b>!",
            exclude_uid=uid,
            exclude_chat_id=src_chat,
        ))
        return

    # NFT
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
    kb.button(text="⬅ В меню", callback_data="menu_main")
    kb.adjust(1, 1, 1)

    try:
        await call.message.delete()
    except Exception:
        pass
    await call.message.answer_photo(photo=img, caption=caption, reply_markup=kb.as_markup())
    await call.answer("Подарок!")
    asyncio.create_task(broadcast_news(
        f"🎉 Пользователь <b>{player_name}</b> открыл <b>{c['name']}</b> и выиграл <b>{prize['name']}</b>!",
        photo=img,
        url=link,
        exclude_uid=uid,
        exclude_chat_id=src_chat,
    ))


# ─── ИНВЕНТАРЬ ──────────────────────────────────────────────
@dp.callback_query(F.data == "menu_inv")
async def cb_menu_inv(call: CallbackQuery):
    p = await get_profile(call.from_user.id)
    inv = p.get("inventory", [])
    if not inv:
        text = "🎒 <b>Инвентарь</b>\n\nПока пусто — открой кейс, чтобы получить NFT."
    else:
        lines = ["🎒 <b>Инвентарь</b>\n"]
        for i, item in enumerate(inv[:10]):
            lines.append(f"{i+1}. <b>{item['name']}</b> — {fmt(item['sell'])} ГРАМ")
        text = "\n".join(lines) + "\n\nНажми на подарок ниже, чтобы продать:"
    await call.message.edit_text(text, reply_markup=inv_menu(p))
    await call.answer()


@dp.callback_query(F.data.startswith("sell_inv:"))
async def cb_sell_inv(call: CallbackQuery):
    uid = call.from_user.id
    idx = int(call.data.split(":")[1])
    p = await get_profile(uid)
    inv = p.get("inventory", [])
    if idx < 0 or idx >= len(inv):
        await call.answer("Подарок уже продан", show_alert=True)
        return
    item = inv.pop(idx)
    p["balance"] = round(float(p.get("balance", 2.5)) + float(item["sell"]), 2)
    p["inventory"] = inv
    await set_profile(uid, p)
    await call.answer(f"+{fmt(item['sell'])} ГРАМ!", show_alert=True)
    await call.message.edit_text(profile_text(p), reply_markup=main_menu(p))
    asyncio.create_task(broadcast_news(
        f"💸 Пользователь <b>{call.from_user.first_name or 'Игрок'}</b> продал <b>{item['name']}</b> за <b>{fmt(item['sell'])} ГРАМ</b>",
        exclude_uid=uid,
    ))


# ─── МИННОЕ ПОЛЕ ─────────────────────────────────────────────
@dp.callback_query(F.data == "menu_mine")
async def cb_menu_mine(call: CallbackQuery):
    uid = call.from_user.id
    bal = await get_balance(uid)
    if uid not in mine_settings:
        mine_settings[uid] = {"mines": 5, "bet": 1.0}
    await call.message.edit_text(
        f"💣 <b>Минное поле 5×5</b>\n💎 Баланс: <b>{fmt(bal)} ГРАМ</b>\n\n"
        "Выбери количество мин и ставку, затем начни игру.\n"
        "Открывай 🔵 клетки, не попади на 💥. За каждой безопасной клеткой растёт множитель.",
        reply_markup=mine_settings_menu(uid),
    )
    await call.answer()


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
    await call.message.edit_reply_markup(reply_markup=mine_settings_menu(uid))
    await call.answer()


@dp.callback_query(F.data.startswith("mine_mines:"))
async def cb_mine_mines(call: CallbackQuery):
    uid = call.from_user.id
    if uid not in mine_settings:
        mine_settings[uid] = {"mines": 5, "bet": 1.0}
    m = int(call.data.split(":")[1])
    mine_settings[uid]["mines"] = m
    await call.message.edit_reply_markup(reply_markup=mine_settings_menu(uid))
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
    g = mine_games[uid]
    await call.message.edit_text(
        f"💣 <b>Минное поле</b>\n"
        f"Ставка: {fmt(bet)} ГРАМ · Мин: {mines}\n"
        f"Открыто: 0 / {size*size - mines}\n"
        f"Множитель за клетку: ×{step}\n\n"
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
    mult = min(6.0, step ** len(g["opened"]))
    g["win"] = round(g["bet"] * mult, 2)
    safe_total = g["size"] * g["size"] - g["mines"]
    if len(g["opened"]) >= safe_total:
        g["active"] = False
        bal = await change_balance(uid, g["win"], call.from_user.first_name)
        await call.message.edit_text(
            f"🎉 <b>Поле пройдено!</b>\nВыигрыш: <b>{fmt(g['win'])} ГРАМ</b>\n\n"
            f"💎 Баланс: <b>{fmt(bal)} ГРАМ</b>",
            reply_markup=main_menu(await get_profile(uid)),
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
        f"Выигрыш: <b>{fmt(g['win'])} ГРАМ</b>\n\n"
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
        f"💰 Забрано <b>{fmt(g['win'])} ГРАМ</b>\n\n💎 Баланс: <b>{fmt(bal)} ГРАМ</b>",
        reply_markup=main_menu(await get_profile(uid)),
    )
    await call.answer("Забрано")
    if g["win"] >= 1.0:
        asyncio.create_task(broadcast_news(
            f"💣 Пользователь <b>{call.from_user.first_name or 'Игрок'}</b> забрал в Минном поле <b>{fmt(g['win'])} ГРАМ</b>!",
            exclude_uid=uid,
        ))


@dp.callback_query(F.data == "noop")
async def cb_noop(call: CallbackQuery):
    await call.answer()


# ─── ТОП ─────────────────────────────────────────────────────
async def show_top(chat_id, edit=False, call=None, uid=None):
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
    kb = InlineKeyboardBuilder()
    kb.button(text="⬅ В меню", callback_data="menu_main")
    markup = kb.as_markup()
    if edit and call:
        await call.message.edit_text(text, reply_markup=markup)
    else:
        await bot.send_message(chat_id, text, reply_markup=markup)


@dp.callback_query(F.data == "top")
async def cb_top(call: CallbackQuery):
    await show_top(call.message.chat.id, edit=True, call=call)
    await call.answer()


# ─── КОМАНДЫ ─────────────────────────────────────────────────
@dp.message(CommandStart())
async def cmd_start(message: Message):
    uid = message.from_user.id
    name = message.from_user.first_name or "друг"
    await register_user(uid, name)
    p = await get_profile(uid)
    await message.answer(profile_text(p), reply_markup=main_menu(p))


@dp.message(Command("play"))
async def cmd_play(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    kb = InlineKeyboardBuilder()
    kb.button(text="🎮 Играть", web_app=WebAppInfo(url=WEBAPP_URL))
    await message.answer("🚀 Открываю игру — жми кнопку ниже:", reply_markup=kb.as_markup())


@dp.message(Command("top"))
async def cmd_top(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    await show_top(message.chat.id)


@dp.message(Command("bonus"))
async def cmd_bonus(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    p = await get_profile(uid)
    await message.answer(profile_text(p), reply_markup=main_menu(p))


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    p = await get_profile(message.from_user.id)
    await message.answer(
        "<b>Команды:</b>\n"
        "/start — профиль и меню\n"
        "/play — открыть WebApp\n"
        "/top — топ игроков\n"
        "/bonus — профиль и бонус\n"
        "/help — помощь",
        reply_markup=main_menu(p),
    )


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
                "/start — профиль и меню\n"
                "/top — топ игроков\n"
                "/play — открыть игру\n"
                "/bonus — бонусы\n"
                "/help — помощь\n\n"
                "Новости о выигрышах игроков будут появляться и здесь.",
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
        BotCommand(command="start", description="Профиль и меню"),
        BotCommand(command="play", description="Открыть игру"),
        BotCommand(command="top", description="Топ игроков"),
        BotCommand(command="bonus", description="Бонусы"),
        BotCommand(command="help", description="Помощь"),
    ])


async def main():
    await on_startup()
    sync_task = asyncio.create_task(periodic_git_sync())
    print("Бот запущен")
    try:
        # Работаем 5ч40м, потом мягко выходим и коммитим data.json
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
