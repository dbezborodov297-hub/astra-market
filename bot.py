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

PERMISSIONS = [
    ("cases", "🎁 Создавать кейсы"),
    ("market_add", "➕ Добавлять NFT в маркет"),
    ("market_price", "🛒 Менять цены NFT"),
    ("giveaways", "🎉 Создавать розыгрыши"),
    ("currency", "👤 Выдавать валюту"),
    ("season", "🎫 Управлять сезоном"),
    ("growth", "📈 Менять рост цен"),
]

# ============================================================
#  ХРАНИЛИЩЕ
# ============================================================
DEFAULT_DATA = {
    "users": {},
    "inventory": {},
    "nfts": {},
    "cases": {},
    "giveaways": {},
    "crash": {},
    "groups": [],
    "admins": {},
    "market_settings": {
        "growth_percent": 1.0,
        "max_price_mult": 5.0,
        "initial_prices": {},
    },
    "season": {
        "active": False,
        "title": "",
        "end_time": 0,
        "leaderboard": True,
        "levels": [],
        "tickets": {},
        "claimed": {},
    },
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
            "balance": 50.0,
            "snowflakes": 0, "equipped_nft": None,
            "last_bonus": 0
        }
        save_data(DATA)
    return DATA["users"][uid]

def update_user(uid: int, **kwargs):
    u = get_user(uid)
    u.update(kwargs)
    save_data(DATA)

def is_admin(uid: int) -> bool:
    return uid in ADMIN_IDS

def is_junior(uid: int) -> bool:
    return str(uid) in DATA.get("admins", {})

def has_perm(uid: int, perm: str) -> bool:
    if is_admin(uid):
        return True
    j = DATA.get("admins", {}).get(str(uid))
    return bool(j and perm in j.get("perms", []))

def can_admin(uid: int) -> bool:
    return is_admin(uid) or is_junior(uid)

def q(text: str) -> str:
    return f"<blockquote>{text}</blockquote>"

def mention(uid: int, username: str = None) -> str:
    if username:
        return f"@{username}"
    return f"<a href='tg://user?id={uid}'>игрок</a>"

# ============================================================
#  УРОВЕНЬ
# ============================================================
def level_from_turnover(turnover: float) -> int:
    if turnover < 100: return 1
    if turnover < 300: return 2
    if turnover < 700: return 3
    if turnover < 1500: return 4
    if turnover < 3000: return 5
    return 6 + int((turnover - 3000) // 3000)

def next_level_need(turnover: float) -> float:
    thresholds = [100, 300, 700, 1500, 3000]
    for t in thresholds:
        if turnover < t:
            return t - turnover
    rest = turnover - 3000
    return 3000 - (rest % 3000)

# ============================================================
#  ДИНАМИКА ЦЕН
# ============================================================
def ensure_initial_price(nid: str):
    ms = DATA["market_settings"]
    if nid not in ms["initial_prices"]:
        nft = DATA["nfts"].get(nid)
        if nft:
            ms["initial_prices"][nid] = float(nft.get("price", 0))
            save_data(DATA)

def bump_price(nid: str):
    nft = DATA["nfts"].get(nid)
    if not nft:
        return
    ensure_initial_price(nid)
    ms = DATA["market_settings"]
    initial = ms["initial_prices"].get(nid, nft["price"])
    if initial <= 0:
        return
    pct = ms.get("growth_percent", 1.0)
    factor = 1.0 + max(0.0, min(5.0, pct)) / 100.0
    max_price = initial * ms.get("max_price_mult", 5.0)
    nft["price"] = round(min(max_price, max(initial, nft["price"] * factor)), 2)
    save_data(DATA)

def price_line(nid: str) -> str:
    nft = DATA["nfts"].get(nid)
    if not nft:
        return ""
    ensure_initial_price(nid)
    initial = DATA["market_settings"]["initial_prices"].get(nid, nft["price"])
    if initial <= 0:
        return f"💰 Цена: <b>{nft['price']:.2f}⭐</b>"
    pct = (nft["price"] - initial) / initial * 100
    sign = "+" if pct >= 0 else ""
    return f"💰 Цена: <b>{nft['price']:.2f}⭐</b> (нач. {initial:.2f}⭐, {sign}{pct:.1f}%)"

# ============================================================
#  УВЕДОМЛЕНИЯ
# ============================================================
async def notify_all(text: str, kb=None):
    targets = list(DATA.get("groups", []))
    targets += [int(uid) for uid in DATA["users"].keys()]
    seen = set()
    for chat_id in targets:
        if chat_id in seen:
            continue
        seen.add(chat_id)
        try:
            await bot.send_message(chat_id, text, reply_markup=kb)
        except Exception:
            pass
        await asyncio.sleep(8 + random.random())

# ============================================================
#  СЕЗОН + АНТИФАРМ
# ============================================================
def add_tickets(uid: int, amount: int):
    if not DATA["season"].get("active"):
        return
    uid_s = str(uid)
    DATA["season"]["tickets"][uid_s] = DATA["season"]["tickets"].get(uid_s, 0) + amount
    save_data(DATA)

def try_ticket_drop(uid: int, chance: float, amount: int = 1):
    if random.random() < chance:
        add_tickets(uid, amount)

def season_level(uid: int) -> int:
    t = DATA["season"]["tickets"].get(str(uid), 0)
    total = 0
    lvl = 0
    for lv in DATA["season"].get("levels", []):
        total += lv["tickets_needed"]
        if t >= total:
            lvl = lv["level"]
        else:
            break
    return lvl

# ============================================================
#  ИИ-ГЕНЕРАТОР ПАССА
# ============================================================
TASKS_POOL = [
    "Открой 3 кейса", "Сделай 5 ставок в Краш-Ракетке", "Купи NFT на маркете",
    "Продай NFT в маркет", "Забери 3 бонуса", "Победи в дуэли",
    "Сделай оборот на 500⭐", "Загляни в инвентарь", "Улучши NFT",
    "Подари другу звёзды", "Забери топ-1 на день", "Открой 10 кейсов"
]
REWARD_STARS = [50, 75, 100, 150, 200, 250, 300, 400, 500]
REWARD_SNOW = [5, 10, 15, 20, 25, 30]

def generate_pass(levels_count: int) -> list:
    levels_count = max(1, min(20, levels_count))
    result = []
    total_tickets = 0
    for i in range(1, levels_count + 1):
        total_tickets += random.randint(3, 7) + (i - 1)
        task = random.choice(TASKS_POOL)
        r = random.random()
        if r < 0.7:
            rtype = "balance"
            rval = random.choice(REWARD_STARS) + i * 25
        elif r < 0.9:
            rtype = "snowflakes"
            rval = random.choice(REWARD_SNOW) + i * 2
        else:
            rtype = "nft"
            nfts = list(DATA["nfts"].keys())
            rval = random.choice(nfts) if nfts else "nft_unknown"
        result.append({
            "level": i,
            "task": f"{task} (уровень {i})",
            "tickets_needed": total_tickets,
            "reward_type": rtype,
            "reward_value": str(rval)
        })
    return result

# ============================================================
#  ПРОФИЛЬ
# ============================================================
def profile_text(uid: int) -> str:
    u = get_user(uid)
    inv = DATA["inventory"].get(str(uid), [])
    equipped = u.get("equipped_nft") or "—"
    turnover = u.get("turnover", 0.0)
    level = level_from_turnover(turnover)
    need = next_level_need(turnover)
    bonus_ready = (time.time() - u.get("last_bonus", 0)) >= 24 * 3600
    bonus_line = "🎁 Бонус доступен — жми /bonus (+10⭐)" if bonus_ready else \
        f"⏳ Бонус через {int(24*3600 - (time.time()-u.get('last_bonus',0)))} сек"
    season_line = ""
    if DATA["season"].get("active"):
        season_line = f"\n🎫 Сезон: ур. {season_level(uid)} | билетов: {DATA['season']['tickets'].get(str(uid), 0)}"
    return (
        "🎮 <b>DARKGRAM</b>\n" + q(
            f"👤 Игрок: <b>{u.get('username') or 'user'}</b>\n"
            f"🏅 Уровень: <b>{level}</b> (до следующего {need:.1f}⭐)\n"
            f"📈 Оборот: {turnover:.1f}⭐\n"
            f"⭐ Баланс: <b>{u.get('balance', 0):.1f}⭐</b>\n"
            f"❄️ Снежинки: {u.get('snowflakes', 0)}\n"
            f"🎒 NFT: {len(inv)}\n"
            f"👕 Надето: {equipped}\n"
            f"{bonus_line}{season_line}"
        )
    )

main_kb = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="/cases"), KeyboardButton(text="/pvp")],
        [KeyboardButton(text="/giveaways"), KeyboardButton(text="/join")],
        [KeyboardButton(text="/inv"), KeyboardButton(text="/equip")],
        [KeyboardButton(text="/equipsize"), KeyboardButton(text="/unequip")],
        [KeyboardButton(text="/top"), KeyboardButton(text="/bonus")],
        [KeyboardButton(text="/gift"), KeyboardButton(text="/giftnft")],
        [KeyboardButton(text="/market"), KeyboardButton(text="/season")],
        [KeyboardButton(text="/play")],
    ],
    resize_keyboard=True,
)

# ============================================================
#  СТАРТ / HELP / GROUPS
# ============================================================
@router.message(CommandStart())
async def cmd_start(m: Message):
    get_user(m.from_user.id)
    update_user(m.from_user.id, username=m.from_user.username or str(m.from_user.id))
    u = get_user(m.from_user.id)
    level = level_from_turnover(u.get("turnover", 0))
    welcome = (
        "👋 <b>Добро пожаловать в Darkgram!</b>\n"
        + q(f"👤 Игрок: <b>{u.get('username') or 'user'}</b>\n"
            f"🏅 Уровень: <b>{level}</b>\n"
            f"📈 Оборот: {u.get('turnover', 0):.1f}⭐\n"
            f"⭐ Баланс: <b>{u.get('balance', 50):.1f}⭐</b>") + "\n"
        "🎮 <b>Что доступно:</b>\n"
        + q("• /pvp — Краш-Ракетка (2–20 игроков, сбор 1 мин)\n"
            "• /cases — кейсы с NFT и валютой\n"
            "• /market — маркет NFT\n"
            "• /season — сезонный пропуск\n"
            "• /inv — инвентарь\n"
            "• /top — таблица лидеров\n"
            "• /bonus — ежедневный бонус +10⭐\n"
            "• /giveaways — розыгрыши") + "\n"
        "Подробнее: <b>/help</b>"
    )
    await m.answer(welcome, reply_markup=main_kb)

@router.message(Command("play"))
async def cmd_play(m: Message):
    await m.answer(profile_text(m.from_user.id), reply_markup=main_kb)

@router.message(Command("addgroup"))
async def cmd_addgroup(m: Message):
    if not can_admin(m.from_user.id):
        return
    gid = m.chat.id
    if gid not in DATA["groups"]:
        DATA["groups"].append(gid)
        save_data(DATA)
        await m.answer(q(f"✅ Группа добавлена: <code>{gid}</code>"))
    else:
        await m.answer(q("Группа уже в списке."))

@router.message(Command("help", "хелп"))
async def cmd_help(m: Message):
    text = "🆘 <b>Помощь</b>\n" + q(
        "🎁 /cases — кейсы\n"
        "🚀 /pvp — Краш-Ракетка\n"
        "🎫 /season — сезонный пропуск\n"
        "🛒 /market — маркет NFT\n"
        "🎒 /inv — инвентарь\n"
        "👕 /equip &lt;id&gt; — надеть\n"
        "👕 /unequip — снять\n"
        "💰 /bonus — бонус +10⭐\n"
        "🏆 /top — топ\n"
        "🎁 /gift &lt;id&gt; &lt;сумма&gt; — подарить ⭐\n"
        "🎁 /giftnft &lt;id&gt; &lt;nft_id&gt; — подарить NFT\n"
        "🎉 /giveaways — розыгрыши\n"
        "🎉 /join &lt;id&gt; — участвовать\n"
        "👥 /addgroup — добавить группу (админ)"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛠 Админ-панель", callback_data="admin_panel")]
    ]) if can_admin(m.from_user.id) else None
    await m.answer(text, reply_markup=kb)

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
    try_ticket_drop(m.from_user.id, 0.5, 1)
    await m.answer(q("🎁 Ты получил бонус: <b>+10⭐</b>\n+возможный билет сезона 🎫"))

@router.message(Command("top"))
async def cmd_top(m: Message):
    users = list(DATA["users"].items())
    users.sort(key=lambda x: x[1].get("turnover", 0), reverse=True)
    lines = []
    for i, (uid, u) in enumerate(users[:10], 1):
        name = u.get("username") or f"user_{uid}"
        lines.append(f"{i}. <b>{name}</b> — {u.get('turnover', 0):.1f}⭐")
    await m.answer("🏆 <b>Топ игроков по обороту</b>\n" + q("\n".join(lines) if lines else "Пока пусто."))

# ============================================================
#  СЕЗОН (игрок)
# ============================================================
@router.message(Command("season"))
async def cmd_season(m: Message):
    s = DATA["season"]
    if not s.get("active"):
        await m.answer(q("🎫 Сезонный пропуск сейчас не активен."))
        return
    uid = m.from_user.id
    tickets = s["tickets"].get(str(uid), 0)
    claimed = s.get("claimed", {}).get(str(uid), [])
    cur_lvl = season_level(uid)
    lines = [
        f"🎫 <b>{s['title']}</b>",
        f"⏳ До: {datetime.fromtimestamp(s['end_time']):%d.%m %H:%M}",
        f"🎟 Билетов: <b>{tickets}</b>",
        f"🏅 Уровень сезона: <b>{cur_lvl}</b>\n",
        "<b>Уровни:</b>"
    ]
    kb = []
    for lv in s.get("levels", []):
        rtype, rval = lv["reward_type"], lv["reward_value"]
        if rtype == "balance":
            rtxt = f"+{float(rval):.1f}⭐"
        elif rtype == "snowflakes":
            rtxt = f"+{int(float(rval))}❄️"
        else:
            nft = DATA["nfts"].get(str(rval), {})
            rtxt = f"NFT {nft.get('name', rval)}"
        mark = "✅" if lv["level"] in claimed else ("🎁" if cur_lvl >= lv["level"] else "🔒")
        lines.append(
            f"{mark} Ур. {lv['level']} — {lv['task']}\n"
            f"   🎟 {lv['tickets_needed']} | 🎁 {rtxt}"
        )
        if cur_lvl >= lv["level"] and lv["level"] not in claimed:
            kb.append([InlineKeyboardButton(
                text=f"🎁 Забрать ур. {lv['level']}",
                callback_data=f"season_claim:{lv['level']}"
            )])
    if s.get("leaderboard"):
        kb.append([InlineKeyboardButton(text="🏆 Топ сезона", callback_data="season_top")])
    await m.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb) if kb else None)

@router.callback_query(F.data.startswith("season_claim:"))
async def cb_season_claim(cb: CallbackQuery):
    s = DATA["season"]
    if not s.get("active"):
        await cb.answer("Сезон не активен", show_alert=True)
        return
    lvl_num = int(cb.data.split(":")[1])
    uid = cb.from_user.id
    claimed = s.setdefault("claimed", {}).setdefault(str(uid), [])
    if lvl_num in claimed:
        await cb.answer("Уже забрано", show_alert=True)
        return
    if season_level(uid) < lvl_num:
        await cb.answer("Недостаточно билетов", show_alert=True)
        return
    lv = next((x for x in s["levels"] if x["level"] == lvl_num), None)
    if not lv:
        await cb.answer("Уровень не найден", show_alert=True)
        return
    rtype, rval = lv["reward_type"], lv["reward_value"]
    if rtype == "balance":
        update_user(uid, balance=get_user(uid)["balance"] + float(rval))
        rtxt = f"+{float(rval):.1f}⭐"
    elif rtype == "snowflakes":
        update_user(uid, snowflakes=get_user(uid)["snowflakes"] + int(float(rval)))
        rtxt = f"+{int(float(rval))}❄️"
    else:
        nid = str(rval)
        DATA["inventory"].setdefault(str(uid), []).append(nid)
        save_data(DATA)
        rtxt = f"NFT {DATA['nfts'].get(nid, {}).get('name', nid)}"
    claimed.append(lvl_num)
    save_data(DATA)
    await cb.message.answer(q(f"🎉 Награда за уровень {lvl_num} получена: {rtxt}"))
    await cb.answer()

@router.callback_query(F.data == "season_top")
async def cb_season_top(cb: CallbackQuery):
    s = DATA["season"]
    if not s.get("active") or not s.get("leaderboard"):
        await cb.answer("Таблица лидеров отключена", show_alert=True)
        return
    arr = []
    for uid_s, t in s.get("tickets", {}).items():
        u = DATA["users"].get(uid_s, {})
        arr.append((u.get("username") or f"user_{uid_s}", t))
    arr.sort(key=lambda x: x[1], reverse=True)
    lines = [f"{i}. <b>{name}</b> — {t} 🎟" for i, (name, t) in enumerate(arr[:10], 1)]
    await cb.message.answer("🏆 <b>Топ сезона</b>\n" + q("\n".join(lines) if lines else "Пока пусто."))
    await cb.answer()

# ============================================================
#  ИНВЕНТАРЬ / ЭКИП / ПОДАРКИ
# ============================================================
@router.message(Command("inv"))
async def cmd_inv(m: Message):
    uid = str(m.from_user.id)
    inv = DATA["inventory"].get(uid, [])
    if not inv:
        await m.answer(q("🎒 Инвентарь пуст."))
        return
    lines = []
    kb_rows = []
    for nid in inv:
        nft = DATA["nfts"].get(nid, {"name": nid})
        lines.append(f"• <b>{nft.get('name', nid)}</b> (<code>{nid}</code>)")
        kb_rows.append([InlineKeyboardButton(
            text=f"🛒 Продать {nft.get('name', nid)}",
            callback_data=f"market_sell:{nid}"
        )])
    await m.answer("🎒 <b>Твой инвентарь</b>\n" + q("\n".join(lines)),
                   reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))

@router.message(Command("equip"))
async def cmd_equip(m: Message):
    args = m.text.split(maxsplit=1)
    if len(args) < 2:
        await m.answer(q("Использование: /equip &lt;id NFT&gt;"))
        return
    nid = args[1].strip()
    if nid not in DATA["inventory"].get(str(m.from_user.id), []):
        await m.answer(q("❌ У тебя нет такого NFT."))
        return
    update_user(m.from_user.id, equipped_nft=nid)
    await m.answer(q(f"👕 Надето: <b>{DATA['nfts'].get(nid, {}).get('name', nid)}</b>"))

@router.message(Command("unequip"))
async def cmd_unequip(m: Message):
    update_user(m.from_user.id, equipped_nft=None)
    await m.answer(q("👕 NFT снято."))

@router.message(Command("equipsize"))
async def cmd_equipsize(m: Message):
    u = get_user(m.from_user.id)
    if not u.get("equipped_nft"):
        await m.answer(q("Размер: 0x0"))
        return
    await m.answer(q(f"👕 Надето: {u['equipped_nft']}\n📐 Размер: 1x1"))

@router.message(Command("gift"))
async def cmd_gift(m: Message):
    args = m.text.split()
    if len(args) != 3:
        await m.answer(q("Использование: /gift &lt;user_id&gt; &lt;сумма⭐&gt;"))
        return
    try:
        target = int(args[1])
        amount = float(args[2].replace(",", "."))
    except ValueError:
        await m.answer(q("❌ Неверные параметры."))
        return
    u = get_user(m.from_user.id)
    if amount <= 0 or u["balance"] < amount:
        await m.answer(q("❌ Недостаточно средств."))
        return
    t = get_user(target)
    update_user(m.from_user.id, balance=u["balance"] - amount)
    update_user(target, balance=t["balance"] + amount)
    await m.answer(q(f"🎁 Ты подарил {amount:.1f}⭐ пользователю {target}"))

@router.message(Command("giftnft"))
async def cmd_giftnft(m: Message):
    args = m.text.split()
    if len(args) != 3:
        await m.answer(q("Использование: /giftnft &lt;user_id&gt; &lt;id NFT&gt;"))
        return
    try:
        target = int(args[1])
    except ValueError:
        await m.answer(q("❌ Неверный user_id."))
        return
    nid = args[2].strip()
    uid = str(m.from_user.id)
    inv = DATA["inventory"].get(uid, [])
    if nid not in inv:
        await m.answer(q("❌ У тебя нет такого NFT."))
        return
    inv.remove(nid)
    DATA["inventory"][uid] = inv
    DATA["inventory"].setdefault(str(target), []).append(nid)
    save_data(DATA)
    await m.answer(q(f"🎁 NFT <code>{nid}</code> подарен {target}"))

# ============================================================
#  КЕЙСЫ (с задержкой 3 сек и тегом)
# ============================================================
@router.message(Command("cases"))
async def cmd_cases(m: Message):
    if not DATA["cases"]:
        await m.answer(q("📦 Кейсов пока нет."))
        return
    lines = []
    kb = []
    for cid, c in DATA["cases"].items():
        lines.append(f"🎁 <b>{c['name']}</b> — {c['price']:.1f}⭐")
        kb.append([InlineKeyboardButton(
            text=f"Открыть {c['name']} ({c['price']:.1f}⭐)",
            callback_data=f"case_open:{cid}"
        )])
    await m.answer("📦 <b>Доступные кейсы</b>\n" + q("\n".join(lines)),
                   reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

def pick_case_item(items):
    total = sum(max(0, it["chance"]) for it in items)
    if total <= 0:
        return random.choice(items)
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
        await cb.answer("Кейс удалён", show_alert=True)
        return
    u = get_user(cb.from_user.id)
    if u["balance"] < c["price"]:
        await cb.answer("❌ Недостаточно средств", show_alert=True)
        return
    update_user(cb.from_user.id, balance=u["balance"] - c["price"],
                turnover=u.get("turnover", 0) + c["price"])
    items = c.get("items", [])
    if not items:
        await cb.answer("⚠️ В кейсе нет предметов.", show_alert=True)
        return

    # сообщение-заглушка с задержкой
    tg_mention = mention(cb.from_user.id, cb.from_user.username)
    loading_msg = await cb.message.answer(q(
        f"⏳ {tg_mention}, открываю кейс <b>{c['name']}</b>...\n"
        f"Подожди 3 секунды."
    ))
    await cb.answer()
    await asyncio.sleep(3)

    picked = pick_case_item(items)
    rtype, rval = picked["reward_type"], picked["reward_value"]

    if rtype == "balance":
        update_user(cb.from_user.id, balance=get_user(cb.from_user.id)["balance"] + float(rval))
        reward_txt = f"+{float(rval):.1f}⭐"
    elif rtype == "snowflakes":
        u2 = get_user(cb.from_user.id)
        update_user(cb.from_user.id, snowflakes=u2["snowflakes"] + int(float(rval)))
        reward_txt = f"+{int(float(rval))}❄️"
    else:
        nid = str(rval).strip()
        nft_meta = DATA["nfts"].get(nid)
        nft_name = nft_meta.get("name", nid) if nft_meta else nid
        if not nft_meta:
            DATA["nfts"][nid] = {
                "name": nid, "link": "", "price": 0,
                "is_auction": False, "auction_end": 0,
                "stock_total": 1, "stock_left": 1,
                "in_market": False, "owner_id": 0
            }
        DATA["inventory"].setdefault(str(cb.from_user.id), []).append(nid)
        save_data(DATA)
        reward_txt = f"NFT <b>{nft_name}</b> (<code>{nid}</code>)"

    try_ticket_drop(cb.from_user.id, 0.35, 1)
    u_now = get_user(cb.from_user.id)
    lvl = level_from_turnover(u_now.get("turnover", 0))
    update_user(cb.from_user.id, level=lvl)

    result_text = "🎉 <b>Открытие кейса</b>\n" + q(
        f"👤 {tg_mention}\n"
        f"Кейс: <b>{c['name']}</b>\n"
        f"Выпало: <b>{picked['name']}</b>\n"
        f"Шанс: {picked['chance']}%\n"
        f"Награда: {reward_txt}\n"
        f"🏅 Уровень: {lvl}"
    )
    try:
        await loading_msg.edit_text(result_text)
    except Exception:
        await cb.message.answer(result_text)

    for nid in list(DATA["nfts"].keys()):
        if DATA["nfts"][nid].get("in_market"):
            bump_price(nid)

# ============================================================
#  КРАШ-РАКЕТКА
# ============================================================
class CrashStates(StatesGroup):
    waiting_bet = State()

async def live_timer(chat_id: int, msg_id: int, started_at: int):
    while True:
        await asyncio.sleep(5)
        game = DATA["crash"]
        if not game or game.get("started_at") != started_at or not game.get("active"):
            return
        left = max(0, int(game["end_time"] - time.time()))
        players = len(game.get("players", []))
        text = (
            "🚀 <b>Краш-Ракетка — лобби</b>\n" + q(
                f"⏳ До старта: <b>{left} сек</b>\n"
                f"👥 Игроков: {players}/20\n"
                f"💰 Ставка: от 1⭐\n\n"
                "Жми кнопку «Присоединиться»"
            )
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Присоединиться", callback_data="crash_join")]
        ])
        try:
            await bot.edit_message_text(text, chat_id=chat_id, message_id=msg_id, reply_markup=kb)
        except Exception:
            return

@router.message(Command("pvp"))
async def cmd_pvp(m: Message, state: FSMContext):
    game = DATA["crash"]
    if game and game.get("active"):
        await m.answer(
            "🚀 <b>Краш-Ракетка</b>\n" + q(
                f"Игра уже идёт. Игроков: {len(game.get('players', []))}/20\n"
                f"Старт через {max(0, int(game['end_time']-time.time()))} сек."
            ),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🚀 Присоединиться", callback_data="crash_join")]
            ])
        )
        return

    DATA["crash"] = {
        "active": True,
        "started_at": int(time.time()),
        "end_time": int(time.time()) + 60,
        "players": [],
        "winner": None,
    }
    save_data(DATA)
    msg = await m.answer(
        "🚀 <b>Краш-Ракетка — лобби</b>\n" + q(
            "⏳ До старта: <b>60 сек</b>\n"
            "👥 Игроков: 0/20\n"
            "💰 Ставка: от 1⭐\n\n"
            "Жми кнопку «Присоединиться»"
        ),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Присоединиться", callback_data="crash_join")]
        ])
    )
    asyncio.create_task(crash_finish_later(DATA["crash"]["started_at"]))
    asyncio.create_task(live_timer(m.chat.id, msg.message_id, DATA["crash"]["started_at"]))
    asyncio.create_task(notify_all(
        "🚀 <b>Стартовала Краш-Ракетка!</b>\n" + q(
            "Набор 1 минута, ставки от 1⭐.\nЖми /pvp, чтобы присоединиться."
        ),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Присоединиться", callback_data="crash_join")]
        ])
    ))

@router.callback_query(F.data == "crash_join")
async def cb_crash_join(cb: CallbackQuery, state: FSMContext):
    game = DATA["crash"]
    if not game or not game.get("active"):
        await cb.answer("❌ Лобби закрыто.", show_alert=True)
        return
    if any(p["uid"] == cb.from_user.id for p in game.get("players", [])):
        await cb.answer("Ты уже в игре.", show_alert=True)
        return
    if len(game.get("players", [])) >= 20:
        await cb.answer("❌ Игра заполнена (20).", show_alert=True)
        return
    await state.set_state(CrashStates.waiting_bet)
    await cb.message.answer(q("💰 Введи ставку в ⭐ (минимум 1):"))
    await cb.answer()

@router.message(CrashStates.waiting_bet)
async def crash_bet(m: Message, state: FSMContext):
    try:
        bet = float(m.text.replace(",", "."))
        if bet < 1:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Введи число от 1."))
        return
    u = get_user(m.from_user.id)
    if u["balance"] < bet:
        await m.answer(q("❌ Недостаточно средств."))
        return
    game = DATA["crash"]
    if not game or not game.get("active"):
        await m.answer(q("❌ Игра завершилась."))
        await state.clear()
        return
    if len(game.get("players", [])) >= 20:
        await m.answer(q("❌ Игра заполнена (20)."))
        await state.clear()
        return
    if any(p["uid"] == m.from_user.id for p in game.get("players", [])):
        await m.answer(q("Ты уже в игре."))
        await state.clear()
        return
    update_user(m.from_user.id, balance=u["balance"] - bet)
    game.setdefault("players", []).append({
        "uid": m.from_user.id,
        "username": m.from_user.username or str(m.from_user.id),
        "bet": bet
    })
    DATA["crash"] = game
    save_data(DATA)
    await state.clear()
    try_ticket_drop(m.from_user.id, 0.25, 1)
    await m.answer(q(
        f"✅ Ты в игре! Ставка: {bet:.1f}⭐\n"
        f"Игроков: {len(game['players'])}/20\n"
        f"Старт через {max(0, int(game['end_time']-time.time()))} сек."
    ))

async def crash_finish_later(started_at: int):
    await asyncio.sleep(60)
    game = DATA["crash"]
    if not game or game.get("started_at") != started_at or not game.get("active"):
        return
    players = game.get("players", [])
    if len(players) < 2:
        for p in players:
            u = get_user(p["uid"])
            update_user(p["uid"], balance=u["balance"] + p["bet"])
        game["active"] = False
        DATA["crash"] = game
        save_data(DATA)
        if players:
            try:
                await bot.send_message(players[0]["uid"], q("🚀 Игра отменена: менее 2 игроков.\nСтавки возвращены."))
            except Exception:
                pass
        return
    winner = random.choice(players)
    total = sum(p["bet"] for p in players)
    u = get_user(winner["uid"])
    update_user(winner["uid"], balance=u["balance"] + total,
                turnover=u.get("turnover", 0) + total)
    u2 = get_user(winner["uid"])
    update_user(winner["uid"], level=level_from_turnover(u2.get("turnover", 0)))
    game["active"] = False
    game["winner"] = winner
    DATA["crash"] = game
    save_data(DATA)
    text = "🚀 <b>Краш-Ракетка завершена!</b>\n" + q(
        f"🏆 Победитель: <b>{winner['username']}</b>\n"
        f"💰 Банк: {total:.1f}⭐\n"
        f"📈 Множитель: ×{random.uniform(1.01, 10.0):.2f}\n"
        f"Игроков: {len(players)}"
    )
    for p in players:
        try:
            await bot.send_message(p["uid"], text)
        except Exception:
            pass
    for nid in list(DATA["nfts"].keys()):
        if DATA["nfts"][nid].get("in_market"):
            bump_price(nid)

# ============================================================
#  РОЗЫГРЫШИ
# ============================================================
@router.message(Command("giveaways"))
async def cmd_giveaways(m: Message):
    active = {gid: g for gid, g in DATA["giveaways"].items() if not g.get("finished")}
    if not active:
        await m.answer(q("🎉 Активных розыгрышей нет."))
        return
    lines = [
        f"#{gid} {g['title']} — {g['prize']} (до {datetime.fromtimestamp(g['end_time']):%d.%m %H:%M})"
        for gid, g in active.items()
    ]
    await m.answer("🎉 <b>Активные розыгрыши</b>\n" + q("\n".join(lines)) + "\nУчаствовать: /join &lt;id&gt;")

@router.message(Command("join"))
async def cmd_join(m: Message):
    args = m.text.split()
    if len(args) < 2:
        await m.answer(q("Использование: /join &lt;id&gt;"))
        return
    gid = args[1]
    g = DATA["giveaways"].get(gid)
    if not g or g.get("finished"):
        await m.answer(q("❌ Розыгрыш не найден."))
        return
    if m.from_user.id in g["participants"]:
        await m.answer(q("Ты уже участвуешь."))
        return
    g["participants"].append(m.from_user.id)
    save_data(DATA)
    await m.answer(q(f"✅ Ты участвуешь в розыгрыше #{gid}"))

# ============================================================
#  МАРКЕТ NFT
# ============================================================
class MarketStates(StatesGroup):
    sell_price = State()
    nft_link = State()
    nft_price = State()
    nft_auction = State()
    nft_stock = State()
    case_name = State()
    case_price = State()
    case_item_name = State()
    case_item_chance = State()
    case_item_type = State()
    case_item_value = State()
    chprice = State()
    give_title = State()
    give_prize = State()
    give_time = State()
    admin_gift_target = State()
    admin_gift_amount = State()
    growth_pct = State()
    manual_bump = State()
    season_title = State()
    season_hours = State()
    season_level_num = State()
    season_task = State()
    season_tickets = State()
    season_reward_type = State()
    season_reward_value = State()
    jadmin_username = State()
    ai_levels = State()

@router.message(Command("market"))
async def cmd_market(m: Message):
    lots = [(nid, n) for nid, n in DATA["nfts"].items()
            if n.get("in_market") and n.get("stock_left", 0) > 0]
    if not lots:
        await m.answer(q("🛒 Маркет пуст."))
        return
    lots.sort(key=lambda x: x[1].get("price", 0))
    lines = []
    kb = []
    for idx, (nid, n) in enumerate(lots, 1):
        ensure_initial_price(nid)
        link = n.get("link") or "—"
        tag = "🔨 АУКЦИОН" if n.get("is_auction") else "💰 Продажа"
        lines.append(
            f"{idx}. 🎁 <b>{n['name']}</b>\n"
            f"   {price_line(nid)}\n"
            f"   📦 Осталось: {n['stock_left']} шт. | {tag}\n"
            f"   🔗 {link}\n"
            f"   🆔 <code>{nid}</code>"
        )
        kb.append([InlineKeyboardButton(
            text=f"🛒 Купить {n['name']} за {n['price']:.2f}⭐",
            callback_data=f"market_buy:{nid}"
        )])
    text = "🛒 <b>Маркет NFT</b>\n" + q("\n\n".join(lines))
    await m.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

@router.callback_query(F.data.startswith("market_sell:"))
async def cb_market_sell(cb: CallbackQuery, state: FSMContext):
    nid = cb.data.split(":")[1]
    if nid not in DATA["inventory"].get(str(cb.from_user.id), []):
        await cb.answer("❌ Нет в инвентаре", show_alert=True)
        return
    await state.update_data(sell_nid=nid, seller_id=cb.from_user.id)
    await state.set_state(MarketStates.sell_price)
    await cb.message.answer(q(f"💬 Введи цену для <code>{nid}</code>:"))
    await cb.answer()

@router.message(MarketStates.sell_price)
async def mkt_price_set(m: Message, state: FSMContext):
    try:
        price = float(m.text.replace(",", "."))
        if price <= 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Число > 0."))
        return
    data = await state.get_data()
    nid, seller = data["sell_nid"], data["seller_id"]
    inv = DATA["inventory"].get(str(seller), [])
    if nid in inv:
        inv.remove(nid)
    DATA["inventory"][str(seller)] = inv
    existing = DATA["nfts"].get(nid, {})
    DATA["nfts"][nid] = {
        "name": existing.get("name", nid),
        "link": existing.get("link", ""),
        "price": price,
        "is_auction": False,
        "auction_end": 0,
        "stock_total": 1,
        "stock_left": 1,
        "in_market": True,
        "owner_id": 0
    }
    DATA["market_settings"]["initial_prices"][nid] = price
    save_data(DATA)
    await state.clear()
    await m.answer(q(f"✅ <b>{DATA['nfts'][nid]['name']}</b> выставлен за {price:.2f}⭐"))
    asyncio.create_task(notify_all(
        "🛒 <b>Новый лот в маркете!</b>\n" + q(
            f"🎁 <b>{DATA['nfts'][nid]['name']}</b>\n"
            f"💰 Цена: {price:.2f}⭐\n"
            f"Жми /market, чтобы купить."
        )
    ))

@router.callback_query(F.data.startswith("market_buy:"))
async def cb_market_buy(cb: CallbackQuery):
    nid = cb.data.split(":")[1]
    n = DATA["nfts"].get(nid)
    if not n or not n.get("in_market") or n.get("stock_left", 0) <= 0:
        await cb.answer("❌ Лот недоступен", show_alert=True)
        return
    buyer = get_user(cb.from_user.id)
    if buyer["balance"] < n["price"]:
        await cb.answer("❌ Недостаточно средств", show_alert=True)
        return
    update_user(cb.from_user.id, balance=buyer["balance"] - n["price"],
                turnover=buyer.get("turnover", 0) + n["price"])
    DATA["inventory"].setdefault(str(cb.from_user.id), []).append(nid)
    n["stock_left"] -= 1
    if n["stock_left"] <= 0:
        n["in_market"] = False
    save_data(DATA)
    try_ticket_drop(cb.from_user.id, 0.3, 1)
    b2 = get_user(cb.from_user.id)
    lvl = level_from_turnover(b2.get("turnover", 0))
    update_user(cb.from_user.id, level=lvl)
    await cb.message.answer(q(f"✅ Куплено <b>{n['name']}</b> за {n['price']:.2f}⭐\n🏅 Уровень: {lvl}"))
    await cb.answer()
    for fid in list(DATA["nfts"].keys()):
        if DATA["nfts"][fid].get("in_market"):
            bump_price(fid)

# ============================================================
#  АДМИН-ПАНЕЛЬ (редактирует сообщение, без спама)
# ============================================================
def admin_panel_kb(uid: int):
    kb_rows = []
    if has_perm(uid, "market_add"):
        kb_rows.append([InlineKeyboardButton(text="➕ Добавить NFT в маркет", callback_data="admin_nft_add")])
    if has_perm(uid, "market_price") or has_perm(uid, "market_add"):
        kb_rows.append([InlineKeyboardButton(text="🏪 Все NFT", callback_data="admin_nft_list")])
    if has_perm(uid, "cases"):
        kb_rows.append([InlineKeyboardButton(text="📦 Создать кейс", callback_data="admin_case_new")])
        kb_rows.append([InlineKeyboardButton(text="📃 Список кейсов", callback_data="admin_case_list")])
    if has_perm(uid, "giveaways"):
        kb_rows.append([InlineKeyboardButton(text="🎉 Создать розыгрыш", callback_data="admin_giveaway_new")])
    if has_perm(uid, "currency"):
        kb_rows.append([InlineKeyboardButton(text="👤 Выдать валюту", callback_data="admin_gift_currency")])
    if has_perm(uid, "growth"):
        kb_rows.append([InlineKeyboardButton(text="📈 Рост цен %", callback_data="admin_growth_pct")])
        kb_rows.append([InlineKeyboardButton(text="⭐ Поднять цены на N⭐", callback_data="admin_bump_stars")])
        kb_rows.append([InlineKeyboardButton(text="🔄 Сбросить рост цен", callback_data="admin_reset_growth")])
    if has_perm(uid, "season"):
        kb_rows.append([InlineKeyboardButton(text="🎫 Сезон", callback_data="admin_season")])
    if is_admin(uid):
        kb_rows.append([InlineKeyboardButton(text="👮 Младшие админы", callback_data="admin_jadmins")])
    return InlineKeyboardMarkup(inline_keyboard=kb_rows)

@router.callback_query(F.data == "admin_panel")
async def cb_admin_panel(cb: CallbackQuery):
    if not can_admin(cb.from_user.id):
        await cb.answer("❌ Нет доступа", show_alert=True)
        return
    text = "🛠 <b>Админ-панель</b>\n" + q("Выбери действие:")
    kb = admin_panel_kb(cb.from_user.id)
    try:
        await cb.message.edit_text(text, reply_markup=kb)
    except Exception:
        await cb.message.answer(text, reply_markup=kb)
    await cb.answer()

# ---- Младшие админы ----
@router.callback_query(F.data == "admin_jadmins")
async def cb_admin_jadmins(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    kb_rows = [[InlineKeyboardButton(text="➕ Добавить по @username / ID", callback_data="admin_jadmin_add")]]
    for uid_s, info in DATA["admins"].items():
        uname = info.get("username") or uid_s
        kb_rows.append([InlineKeyboardButton(text=f"⚙ {uname}", callback_data=f"admin_jadmin_perms:{uid_s}")])
        kb_rows.append([InlineKeyboardButton(text=f"🗑 Снять {uname}", callback_data=f"admin_jadmin_del:{uid_s}")])
    kb_rows.append([InlineKeyboardButton(text="⬅ Назад", callback_data="admin_panel")])
    text = q("Младших админов пока нет." if not DATA["admins"] else "Выбери действие:")
    try:
        await cb.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))
    except Exception:
        await cb.message.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))
    await cb.answer()

@router.callback_query(F.data == "admin_jadmin_add")
async def cb_admin_jadmin_add(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.jadmin_username)
    await cb.message.answer(q("👤 Введи @username (без @) или ID:"))
    await cb.answer()

@router.message(MarketStates.jadmin_username)
async def adm_jadmin_username(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    raw = m.text.strip().lstrip("@")
    target_uid = None
    target_name = raw
    if raw.isdigit():
        target_uid = raw
        if raw in DATA["users"]:
            target_name = DATA["users"][raw].get("username") or raw
    else:
        for uid_s, u in DATA["users"].items():
            if (u.get("username") or "").lower() == raw.lower():
                target_uid = uid_s
                target_name = u.get("username") or uid_s
                break
    if not target_uid:
        await m.answer(q("❌ Пользователь не найден. Пусть нажмёт /start."))
        await state.clear()
        return
    if str(target_uid) in DATA["admins"]:
        await m.answer(q("Уже младший админ."))
        await state.clear()
        return
    DATA["admins"][str(target_uid)] = {"username": target_name, "perms": []}
    save_data(DATA)
    await state.clear()
    await m.answer(q(f"✅ {target_name} теперь младший админ."))

@router.callback_query(F.data.startswith("admin_jadmin_perms:"))
async def cb_admin_jadmin_perms(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    uid_s = cb.data.split(":")[1]
    info = DATA["admins"].get(uid_s)
    if not info:
        await cb.answer("Не найден", show_alert=True)
        return
    kb_rows = []
    for perm_key, perm_label in PERMISSIONS:
        mark = "✅" if perm_key in info.get("perms", []) else "⬜"
        kb_rows.append([InlineKeyboardButton(
            text=f"{mark} {perm_label}",
            callback_data=f"admin_toggle_perm:{uid_s}:{perm_key}"
        )])
    kb_rows.append([InlineKeyboardButton(text="⬅ Назад", callback_data="admin_jadmins")])
    await cb.message.answer(q(f"⚙ Права <b>{info.get('username', uid_s)}</b>:"),
                            reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))
    await cb.answer()

@router.callback_query(F.data.startswith("admin_toggle_perm:"))
async def cb_admin_toggle_perm(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    _, uid_s, perm = cb.data.split(":")
    info = DATA["admins"].get(uid_s)
    if not info:
        await cb.answer("Не найден", show_alert=True)
        return
    perms = info.setdefault("perms", [])
    if perm in perms:
        perms.remove(perm)
    else:
        perms.append(perm)
    save_data(DATA)
    kb_rows = []
    for perm_key, perm_label in PERMISSIONS:
        mark = "✅" if perm_key in perms else "⬜"
        kb_rows.append([InlineKeyboardButton(
            text=f"{mark} {perm_label}",
            callback_data=f"admin_toggle_perm:{uid_s}:{perm_key}"
        )])
    kb_rows.append([InlineKeyboardButton(text="⬅ Назад", callback_data="admin_jadmins")])
    try:
        await cb.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))
    except Exception:
        pass
    await cb.answer("Обновлено")

@router.callback_query(F.data.startswith("admin_jadmin_del:"))
async def cb_admin_jadmin_del(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    uid_s = cb.data.split(":")[1]
    DATA["admins"].pop(uid_s, None)
    save_data(DATA)
    await cb.message.answer(q(f"🗑 Младший админ <code>{uid_s}</code> снят."))
    await cb.answer()

# ---- NFT ----
@router.callback_query(F.data == "admin_nft_add")
async def cb_admin_nft_add(cb: CallbackQuery, state: FSMContext):
    if not has_perm(cb.from_user.id, "market_add"):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.nft_link)
    await cb.message.answer(q("🔗 Отправь ссылку на NFT:"))
    await cb.answer()

@router.message(MarketStates.nft_link)
async def adm_nft_link(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "market_add"):
        await state.clear()
        return
    link = m.text.strip()
    name = link.rstrip("/").split("/")[-1] or "NFT подарок"
    await state.update_data(link=link, name=name)
    await state.set_state(MarketStates.nft_price)
    await m.answer(q(f"💰 Цена для <b>{name}</b>:"))

@router.message(MarketStates.nft_price)
async def adm_nft_price(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "market_add"):
        await state.clear()
        return
    try:
        price = float(m.text.replace(",", "."))
        if price <= 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Число > 0."))
        return
    await state.update_data(price=price)
    await state.set_state(MarketStates.nft_auction)
    await m.answer(q("🔨 Аукцион? (да/нет):"))

@router.message(MarketStates.nft_auction)
async def adm_nft_auction(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "market_add"):
        await state.clear()
        return
    auc = m.text.strip().lower() in ("да", "yes", "1", "д")
    await state.update_data(is_auction=auc,
                            auction_end=int(time.time()) + 3600 if auc else 0)
    await state.set_state(MarketStates.nft_stock)
    await m.answer(q("📦 Сколько штук всего?"))

@router.message(MarketStates.nft_stock)
async def adm_nft_stock(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "market_add"):
        await state.clear()
        return
    try:
        stock = int(m.text)
        if stock <= 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Целое > 0."))
        return
    data = await state.get_data()
    nid = "nft_" + uuid.uuid4().hex[:10]
    DATA["nfts"][nid] = {
        "name": data["name"],
        "link": data["link"],
        "price": data["price"],
        "is_auction": data["is_auction"],
        "auction_end": data["auction_end"],
        "stock_total": stock,
        "stock_left": stock,
        "in_market": True,
        "owner_id": 0
    }
    DATA["market_settings"]["initial_prices"][nid] = data["price"]
    save_data(DATA)
    await state.clear()
    await m.answer(q(
        f"✅ NFT <b>{data['name']}</b> добавлен!\n"
        f"ID: <code>{nid}</code>\nЦена: {data['price']:.2f}⭐\nВсего: {stock} шт."
    ))
    asyncio.create_task(notify_all(
        "🛒 <b>Новый подарок в маркете!</b>\n" + q(
            f"🎁 <b>{data['name']}</b>\n💰 Цена: {data['price']:.2f}⭐\nЖми /market"
        )
    ))

@router.callback_query(F.data == "admin_nft_list")
async def cb_admin_nft_list(cb: CallbackQuery):
    if not (has_perm(cb.from_user.id, "market_price") or has_perm(cb.from_user.id, "market_add")):
        await cb.answer("❌", show_alert=True)
        return
    if not DATA["nfts"]:
        await cb.message.answer(q("Нет NFT."))
        await cb.answer()
        return
    for nid, n in DATA["nfts"].items():
        kb_rows = []
        if has_perm(cb.from_user.id, "market_price"):
            kb_rows.append([InlineKeyboardButton(text="💲 Изменить цену", callback_data=f"admin_chprice:{nid}")])
        if is_admin(cb.from_user.id):
            kb_rows.append([InlineKeyboardButton(text="🗑 Удалить", callback_data=f"admin_delnft:{nid}")])
        await cb.message.answer(q(
            f"🏷 <b>{n['name']}</b>\n🆔 <code>{nid}</code>\n{price_line(nid)}\n"
            f"📦 Осталось: {n['stock_left']}/{n['stock_total']}"
        ), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows) if kb_rows else None)
    await cb.answer()

@router.callback_query(F.data.startswith("admin_chprice:"))
async def cb_admin_chprice(cb: CallbackQuery, state: FSMContext):
    if not has_perm(cb.from_user.id, "market_price"):
        await cb.answer("❌", show_alert=True)
        return
    nid = cb.data.split(":")[1]
    await state.update_data(chprice_nid=nid)
    await state.set_state(MarketStates.chprice)
    await cb.message.answer(q(f"Введи новую цену для <code>{nid}</code>:"))
    await cb.answer()

@router.message(MarketStates.chprice)
async def adm_chprice_set(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "market_price"):
        await state.clear()
        return
    try:
        price = float(m.text.replace(",", "."))
        if price <= 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Число > 0."))
        return
    data = await state.get_data()
    nid = data["chprice_nid"]
    if nid in DATA["nfts"]:
        DATA["nfts"][nid]["price"] = price
        DATA["market_settings"]["initial_prices"][nid] = price
        save_data(DATA)
        await m.answer(q(f"✅ Цена изменена на {price:.2f}⭐"))
    else:
        await m.answer(q("❌ NFT не найден."))
    await state.clear()

@router.callback_query(F.data.startswith("admin_delnft:"))
async def cb_admin_delnft(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    nid = cb.data.split(":")[1]
    DATA["nfts"].pop(nid, None)
    DATA["market_settings"]["initial_prices"].pop(nid, None)
    save_data(DATA)
    await cb.message.answer(q(f"🗑 NFT <code>{nid}</code> удалён."))
    await cb.answer()

# ---- Рост цен ----
@router.callback_query(F.data == "admin_growth_pct")
async def cb_admin_growth_pct(cb: CallbackQuery, state: FSMContext):
    if not has_perm(cb.from_user.id, "growth"):
        await cb.answer("❌", show_alert=True)
        return
    cur = DATA["market_settings"].get("growth_percent", 1.0)
    await state.set_state(MarketStates.growth_pct)
    await cb.message.answer(q(f"📈 Текущий рост: <b>{cur}%</b>.\nВведи новый процент (0–50):"))
    await cb.answer()

@router.message(MarketStates.growth_pct)
async def adm_growth_pct_set(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "growth"):
        await state.clear()
        return
    try:
        pct = float(m.text.replace(",", "."))
        if pct < 0 or pct > 50:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Число от 0 до 50."))
        return
    DATA["market_settings"]["growth_percent"] = pct
    save_data(DATA)
    await state.clear()
    await m.answer(q(f"✅ Рост цен: <b>{pct}%</b>."))

@router.callback_query(F.data == "admin_bump_stars")
async def cb_admin_bump_stars(cb: CallbackQuery, state: FSMContext):
    if not has_perm(cb.from_user.id, "growth"):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.manual_bump)
    await cb.message.answer(q("⭐ На сколько звёзд поднять цены?"))
    await cb.answer()

@router.message(MarketStates.manual_bump)
async def adm_manual_bump_set(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "growth"):
        await state.clear()
        return
    try:
        delta = float(m.text.replace(",", "."))
        if delta == 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Введи число."))
        return
    ms = DATA["market_settings"]
    for nid, n in DATA["nfts"].items():
        if not n.get("in_market"):
            continue
        ensure_initial_price(nid)
        initial = ms["initial_prices"].get(nid, n["price"])
        n["price"] = round(max(initial, n["price"] + delta), 2)
    save_data(DATA)
    await state.clear()
    await m.answer(q(f"✅ Цены изменены на {delta:+.2f}⭐"))

@router.callback_query(F.data == "admin_reset_growth")
async def cb_admin_reset_growth(cb: CallbackQuery):
    if not has_perm(cb.from_user.id, "growth"):
        await cb.answer("❌", show_alert=True)
        return
    ms = DATA["market_settings"]
    for nid, n in DATA["nfts"].items():
        if nid in ms["initial_prices"]:
            n["price"] = round(ms["initial_prices"][nid], 2)
    ms["growth_percent"] = 1.0
    save_data(DATA)
    await cb.message.answer(q("🔄 Рост сброшен."))
    await cb.answer()

# ---- Кейсы ----
@router.callback_query(F.data == "admin_case_new")
async def cb_admin_case_new(cb: CallbackQuery, state: FSMContext):
    if not has_perm(cb.from_user.id, "cases"):
        await cb.answer("❌", show_alert=True)
        return
    await state.clear()
    await state.update_data(case_items=[])
    await state.set_state(MarketStates.case_name)
    await cb.message.answer(q("📦 Название кейса:"))
    await cb.answer()

@router.message(MarketStates.case_name)
async def adm_case_name(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "cases"):
        await state.clear()
        return
    await state.update_data(case_name=m.text.strip(), case_items=[])
    await state.set_state(MarketStates.case_price)
    await m.answer(q("💰 Цена кейса:"))

@router.message(MarketStates.case_price)
async def adm_case_price(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "cases"):
        await state.clear()
        return
    try:
        price = float(m.text.replace(",", "."))
        if price <= 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Число > 0."))
        return
    await state.update_data(case_price=price)
    await state.set_state(MarketStates.case_item_name)
    await m.answer(q("🎁 Название предмета (или 'готово'):"))

@router.message(MarketStates.case_item_name)
async def adm_case_item_name(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "cases"):
        await state.clear()
        return
    if m.text.strip().lower() in ("готово", "done"):
        data = await state.get_data()
        if not data.get("case_items"):
            await m.answer(q("⚠️ Добавь хотя бы один предмет."))
            return
        cid = "case_" + uuid.uuid4().hex[:8]
        author = mention(m.from_user.id, m.from_user.username)
        DATA["cases"][cid] = {
            "name": data["case_name"],
            "price": data["case_price"],
            "items": data["case_items"],
            "author": author
        }
        save_data(DATA)
        await state.clear()
        await m.answer(q(
            f"✅ Кейс <b>{data['case_name']}</b> создан!\n"
            f"👤 Автор: {author}\n"
            f"ID: <code>{cid}</code>"
        ))
        asyncio.create_task(notify_all(
            "📦 <b>Новый кейс!</b>\n" + q(
                f"🎁 <b>{data['case_name']}</b>\n"
                f"💰 Цена: {data['case_price']:.2f}⭐\n"
                f"👤 Автор: {author}\n"
                f"Жми /cases"
            )
        ))
        return
    await state.update_data(cur_item_name=m.text.strip())
    await state.set_state(MarketStates.case_item_chance)
    await m.answer(q("📊 Шанс (0–100):"))

@router.message(MarketStates.case_item_chance)
async def adm_case_item_chance(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "cases"):
        await state.clear()
        return
    try:
        ch = float(m.text.replace(",", "."))
        if not (0 < ch <= 100):
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Число от 1 до 100."))
        return
    await state.update_data(cur_item_chance=ch)
    await state.set_state(MarketStates.case_item_type)
    await m.answer(q("🎯 Тип: balance / snowflakes / nft"))

@router.message(MarketStates.case_item_type)
async def adm_case_item_type(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "cases"):
        await state.clear()
        return
    t = m.text.strip().lower()
    if t not in ("balance", "snowflakes", "nft"):
        await m.answer(q("❌ Только balance / snowflakes / nft"))
        return
    await state.update_data(cur_item_type=t)
    await state.set_state(MarketStates.case_item_value)
    if t == "balance":
        await m.answer(q("💰 Сколько ⭐?"))
    elif t == "snowflakes":
        await m.answer(q("❄️ Сколько снежинок?"))
    else:
        await m.answer(q("🎁 Введи ID NFT:"))

@router.message(MarketStates.case_item_value)
async def adm_case_item_value(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "cases"):
        await state.clear()
        return
    data = await state.get_data()
    items = data.get("case_items", [])
    items.append({
        "name": data["cur_item_name"],
        "chance": data["cur_item_chance"],
        "reward_type": data["cur_item_type"],
        "reward_value": m.text.strip()
    })
    await state.update_data(case_items=items)
    await state.set_state(MarketStates.case_item_name)
    await m.answer(q("✅ Предмет добавлен. Следующий или 'готово':"))

@router.callback_query(F.data == "admin_case_list")
async def cb_admin_case_list(cb: CallbackQuery):
    if not has_perm(cb.from_user.id, "cases"):
        await cb.answer("❌", show_alert=True)
        return
    if not DATA["cases"]:
        await cb.message.answer(q("Кейсов нет."))
        await cb.answer()
        return
    for cid, c in DATA["cases"].items():
        kb_rows = []
        if is_admin(cb.from_user.id):
            kb_rows.append([InlineKeyboardButton(text="🗑 Удалить", callback_data=f"admin_delcase:{cid}")])
        items_txt = "\n".join(
            f"  • {it['name']} — {it['chance']}% ({it['reward_type']}: {it['reward_value']})"
            for it in c["items"]
        )
        await cb.message.answer(q(
            f"📦 <b>{c['name']}</b> — {c['price']:.2f}⭐\n"
            f"ID: <code>{cid}</code>\n"
            f"👤 Автор: {c.get('author', '—')}\n"
            f"{items_txt}"
        ), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows) if kb_rows else None)
    await cb.answer()

@router.callback_query(F.data.startswith("admin_delcase:"))
async def cb_admin_delcase(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    cid = cb.data.split(":")[1]
    DATA["cases"].pop(cid, None)
    save_data(DATA)
    await cb.message.answer(q(f"🗑 Кейс <code>{cid}</code> удалён."))
    await cb.answer()

# ---- Розыгрыш ----
@router.callback_query(F.data == "admin_giveaway_new")
async def cb_admin_giveaway_new(cb: CallbackQuery, state: FSMContext):
    if not has_perm(cb.from_user.id, "giveaways"):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.give_title)
    await cb.message.answer(q("🎉 Название розыгрыша:"))
    await cb.answer()

@router.message(MarketStates.give_title)
async def adm_give_title(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "giveaways"):
        await state.clear()
        return
    await state.update_data(give_title=m.text.strip())
    await state.set_state(MarketStates.give_prize)
    await m.answer(q("🏆 Приз:"))

@router.message(MarketStates.give_prize)
async def adm_give_prize(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "giveaways"):
        await state.clear()
        return
    await state.update_data(give_prize=m.text.strip())
    await state.set_state(MarketStates.give_time)
    await m.answer(q("⏰ Через сколько часов конец?"))

@router.message(MarketStates.give_time)
async def adm_give_time(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "giveaways"):
        await state.clear()
        return
    try:
        hours = float(m.text.replace(",", "."))
        if hours <= 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Число > 0."))
        return
    data = await state.get_data()
    gid = str(len(DATA["giveaways"]) + 1)
    DATA["giveaways"][gid] = {
        "title": data["give_title"],
        "prize": data["give_prize"],
        "end_time": int(time.time() + hours * 3600),
        "finished": False,
        "participants": []
    }
    save_data(DATA)
    await state.clear()
    await m.answer(q(f"✅ Розыгрыш #{gid} создан на {hours} ч."))
    asyncio.create_task(notify_all(
        "🎉 <b>Новый розыгрыш!</b>\n" + q(
            f"🏆 Приз: {data['give_prize']}\n"
            f"⏰ До: {datetime.fromtimestamp(DATA['giveaways'][gid]['end_time']):%d.%m %H:%M}\n"
            f"Участвуй: /join {gid}"
        )
    ))

# ---- Выдача валюты ----
@router.callback_query(F.data == "admin_gift_currency")
async def cb_admin_gift_currency(cb: CallbackQuery, state: FSMContext):
    if not has_perm(cb.from_user.id, "currency"):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.admin_gift_target)
    await cb.message.answer(q("👤 Введи user_id:"))
    await cb.answer()

@router.message(MarketStates.admin_gift_target)
async def adm_gift_target(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "currency"):
        await state.clear()
        return
    try:
        target = int(m.text.strip())
    except ValueError:
        await m.answer(q("❌ Неверный user_id."))
        return
    await state.update_data(target=target)
    await state.set_state(MarketStates.admin_gift_amount)
    await m.answer(q("💰 Сколько ⭐?"))

@router.message(MarketStates.admin_gift_amount)
async def adm_gift_amount(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "currency"):
        await state.clear()
        return
    try:
        amount = float(m.text.replace(",", "."))
        if amount <= 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Число > 0."))
        return
    data = await state.get_data()
    target = data["target"]
    t = get_user(target)
    update_user(target, balance=t["balance"] + amount)
    await state.clear()
    await m.answer(q(f"✅ Выдано {amount:.1f}⭐ пользователю {target}"))

# ============================================================
#  АДМИН: СЕЗОН + ИИ-ГЕНЕРАТОР
# ============================================================
@router.callback_query(F.data == "admin_season")
async def cb_admin_season(cb: CallbackQuery):
    if not has_perm(cb.from_user.id, "season"):
        await cb.answer("❌", show_alert=True)
        return
    s = DATA["season"]
    status = "активен" if s.get("active") else "не активен"
    title = s.get("title") or "—"
    levels_count = len(s.get("levels", []))
    info = f"Статус: {status}\nНазвание: {title}\nУровней: {levels_count}"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🆕 Создать новый сезон", callback_data="admin_season_new")],
        [InlineKeyboardButton(text="🤖 Создать сезон через ИИ", callback_data="admin_season_ai")],
        [InlineKeyboardButton(text="➕ Добавить уровень", callback_data="admin_season_level")],
        [InlineKeyboardButton(text="📋 Список уровней", callback_data="admin_season_levels")],
        [InlineKeyboardButton(text="📊 Топ: вкл/выкл", callback_data="admin_season_lb")],
        [InlineKeyboardButton(text="⏹ Остановить сезон", callback_data="admin_season_stop")],
        [InlineKeyboardButton(text="⬅ Назад", callback_data="admin_panel")],
    ])
    await cb.message.answer("🎫 <b>Сезонный пропуск</b>\n" + q(info), reply_markup=kb)
    await cb.answer()

# ---- ИИ-генератор пасса ----
@router.callback_query(F.data == "admin_season_ai")
async def cb_admin_season_ai(cb: CallbackQuery, state: FSMContext):
    if not has_perm(cb.from_user.id, "season"):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.ai_levels)
    await cb.message.answer(q("🤖 Сколько уровней сгенерировать? (1–20)\nПример: 5"))
    await cb.answer()

@router.message(MarketStates.ai_levels)
async def adm_ai_levels(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "season"):
        await state.clear()
        return
    try:
        count = int(m.text.strip())
        if not (1 <= count <= 20):
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Число от 1 до 20."))
        return
    levels = generate_pass(count)
    DATA["_ai_preview"] = levels
    save_data(DATA)
    await state.clear()
    lines = []
    for lv in levels:
        rtype, rval = lv["reward_type"], lv["reward_value"]
        if rtype == "balance":
            rtxt = f"+{float(rval):.1f}⭐"
        elif rtype == "snowflakes":
            rtxt = f"+{int(float(rval))}❄️"
        else:
            rtxt = f"NFT {rval}"
        lines.append(
            f"Ур. {lv['level']} — {lv['task']}\n"
            f"  🎟 {lv['tickets_needed']} | 🎁 {rtxt}"
        )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Принять и выпустить", callback_data="ai_accept")],
        [InlineKeyboardButton(text="🔄 Сгенерировать заново", callback_data="admin_season_ai")],
        [InlineKeyboardButton(text="❌ Отклонить", callback_data="ai_reject")],
    ])
    await m.answer("🤖 <b>ИИ сгенерировал сезон:</b>\n" + q("\n\n".join(lines)),
                   reply_markup=kb)

@router.callback_query(F.data == "ai_accept")
async def cb_ai_accept(cb: CallbackQuery):
    if not has_perm(cb.from_user.id, "season"):
        await cb.answer("❌", show_alert=True)
        return
    levels = DATA.pop("_ai_preview", None)
    if not levels:
        await cb.answer("Нет сгенерированного сезона", show_alert=True)
        return
    DATA["season"] = {
        "active": True,
        "title": f"Сезон от ИИ #{random.randint(100, 999)}",
        "end_time": int(time.time() + 7 * 24 * 3600),
        "leaderboard": True,
        "levels": levels,
        "tickets": {},
        "claimed": {},
    }
    save_data(DATA)
    await cb.message.edit_text(q("✅ ИИ-сезон принят и выпущен!"))
    await cb.answer()
    asyncio.create_task(notify_all(
        "🎫 <b>Новый сезон от ИИ!</b>\n" + q(f"Название: <b>{DATA['season']['title']}</b>\nЖми /season")
    ))

@router.callback_query(F.data == "ai_reject")
async def cb_ai_reject(cb: CallbackQuery):
    if not has_perm(cb.from_user.id, "season"):
        await cb.answer("❌", show_alert=True)
        return
    DATA.pop("_ai_preview", None)
    save_data(DATA)
    await cb.message.edit_text(q("❌ Сгенерированный сезон отклонён."))
    await cb.answer()

@router.callback_query(F.data == "admin_season_new")
async def cb_admin_season_new(cb: CallbackQuery, state: FSMContext):
    if not has_perm(cb.from_user.id, "season"):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.season_title)
    await cb.message.answer(q("🎫 Введи название сезона:"))
    await cb.answer()

@router.message(MarketStates.season_title)
async def adm_season_title(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "season"):
        await state.clear()
        return
    await state.update_data(season_title=m.text.strip())
    await state.set_state(MarketStates.season_hours)
    await m.answer(q("⏰ Через сколько часов конец сезона?"))

@router.message(MarketStates.season_hours)
async def adm_season_hours(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "season"):
        await state.clear()
        return
    try:
        hours = float(m.text.replace(",", "."))
        if hours <= 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Число > 0."))
        return
    data = await state.get_data()
    DATA["season"] = {
        "active": True,
        "title": data["season_title"],
        "end_time": int(time.time() + hours * 3600),
        "leaderboard": True,
        "levels": [],
        "tickets": {},
        "claimed": {},
    }
    save_data(DATA)
    await state.clear()
    await m.answer(q(f"✅ Сезон <b>{data['season_title']}</b> запущен!"))
    asyncio.create_task(notify_all(
        "🎫 <b>Новый сезон!</b>\n" + q(f"Название: <b>{data['season_title']}</b>\nЖми /season")
    ))

@router.callback_query(F.data == "admin_season_level")
async def cb_admin_season_level(cb: CallbackQuery, state: FSMContext):
    if not has_perm(cb.from_user.id, "season"):
        await cb.answer("❌", show_alert=True)
        return
    if not DATA["season"].get("active"):
        await cb.answer("Сначала создай сезон", show_alert=True)
        return
    await state.set_state(MarketStates.season_level_num)
    await cb.message.answer(q("🔢 Номер уровня:"))
    await cb.answer()

@router.message(MarketStates.season_level_num)
async def adm_season_level_num(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "season"):
        await state.clear()
        return
    try:
        lvl = int(m.text.strip())
        if lvl <= 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Целое > 0."))
        return
    await state.update_data(season_level_num=lvl)
    await state.set_state(MarketStates.season_task)
    await m.answer(q("📝 Задача уровня:"))

@router.message(MarketStates.season_task)
async def adm_season_task(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "season"):
        await state.clear()
        return
    await state.update_data(season_task=m.text.strip())
    await state.set_state(MarketStates.season_tickets)
    await m.answer(q("🎟 Сколько билетов нужно?"))

@router.message(MarketStates.season_tickets)
async def adm_season_tickets(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "season"):
        await state.clear()
        return
    try:
        tickets = int(m.text.strip())
        if tickets <= 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Целое > 0."))
        return
    await state.update_data(season_tickets=tickets)
    await state.set_state(MarketStates.season_reward_type)
    await m.answer(q("🎁 Тип: balance / snowflakes / nft"))

@router.message(MarketStates.season_reward_type)
async def adm_season_reward_type(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "season"):
        await state.clear()
        return
    t = m.text.strip().lower()
    if t not in ("balance", "snowflakes", "nft"):
        await m.answer(q("❌ Только balance / snowflakes / nft"))
        return
    await state.update_data(season_reward_type=t)
    await state.set_state(MarketStates.season_reward_value)
    if t == "balance":
        await m.answer(q("💰 Сколько ⭐?"))
    elif t == "snowflakes":
        await m.answer(q("❄️ Сколько снежинок?"))
    else:
        await m.answer(q("🎁 Введи ID NFT:"))

@router.message(MarketStates.season_reward_value)
async def adm_season_reward_value(m: Message, state: FSMContext):
    if not has_perm(m.from_user.id, "season"):
        await state.clear()
        return
    data = await state.get_data()
    lvl = {
        "level": data["season_level_num"],
        "task": data["season_task"],
        "tickets_needed": data["season_tickets"],
        "reward_type": data["season_reward_type"],
        "reward_value": m.text.strip()
    }
    DATA["season"]["levels"].append(lvl)
    DATA["season"]["levels"].sort(key=lambda x: x["level"])
    save_data(DATA)
    await state.clear()
    await m.answer(q(f"✅ Уровень {lvl['level']} добавлен!"))

@router.callback_query(F.data == "admin_season_levels")
async def cb_admin_season_levels(cb: CallbackQuery):
    if not has_perm(cb.from_user.id, "season"):
        await cb.answer("❌", show_alert=True)
        return
    s = DATA["season"]
    if not s.get("levels"):
        await cb.message.answer(q("Уровней пока нет."))
        await cb.answer()
        return
    lines = [f"Ур. {lv['level']} — {lv['task']}\n  🎟 {lv['tickets_needed']} | 🎁 {lv['reward_type']}: {lv['reward_value']}"
             for lv in s["levels"]]
    await cb.message.answer("🎫 <b>Уровни сезона</b>\n" + q("\n\n".join(lines)))
    await cb.answer()

@router.callback_query(F.data == "admin_season_lb")
async def cb_admin_season_lb(cb: CallbackQuery):
    if not has_perm(cb.from_user.id, "season"):
        await cb.answer("❌", show_alert=True)
        return
    s = DATA["season"]
    s["leaderboard"] = not s.get("leaderboard", True)
    save_data(DATA)
    await cb.message.answer(q(f"📊 Топ сезона: {'вкл' if s['leaderboard'] else 'выкл'}"))
    await cb.answer()

@router.callback_query(F.data == "admin_season_stop")
async def cb_admin_season_stop(cb: CallbackQuery):
    if not has_perm(cb.from_user.id, "season"):
        await cb.answer("❌", show_alert=True)
        return
    DATA["season"]["active"] = False
    save_data(DATA)
    await cb.message.answer(q("⏹ Сезон остановлен."))
    await cb.answer()

# ============================================================
#  ЗАПУСК
# ============================================================
async def main():
    log.info("Бот запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
