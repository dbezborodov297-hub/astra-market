BOT_TOKEN = "9170337350:AAHvVVtbHCNpk3VhfbRgoUNLT4hYRa2-O3U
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
#  ХРАНИЛИЩЕ
# ============================================================
DEFAULT_DATA = {
    "users": {},
    "inventory": {},
    "nfts": {},
    "cases": {},
    "giveaways": {},
    "crash": {},
    "market_settings": {
        "growth_percent": 1.0,
        "max_price_mult": 5.0,
        "initial_prices": {},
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

def q(text: str) -> str:
    return f"<blockquote>{text}</blockquote>"

# ============================================================
#  УРОВЕНЬ ОТ ОБОРОТА
# ============================================================
def level_from_turnover(turnover: float) -> int:
    if turnover < 100:
        return 1
    if turnover < 300:
        return 2
    if turnover < 700:
        return 3
    if turnover < 1500:
        return 4
    if turnover < 3000:
        return 5
    return 6 + int((turnover - 3000) // 3000)

def next_level_need(turnover: float) -> float:
    thresholds = [100, 300, 700, 1500, 3000]
    for t in thresholds:
        if turnover < t:
            return t - turnover
    rest = turnover - 3000
    step = 3000
    return step - (rest % step)

# ============================================================
#  ДИНАМИКА ЦЕН
# ============================================================
def ensure_initial_price(nid: str):
    ms = DATA["market_settings"]
    if nid not in ms["initial_prices"]:
        nft = DATA["nfts"].get(nid)
        if nft:
            ms["initial_prices"][nid] = nft["price"]
            save_data(DATA)

def bump_price(nid: str, factor: float = None):
    nft = DATA["nfts"].get(nid)
    if not nft:
        return
    ensure_initial_price(nid)
    ms = DATA["market_settings"]
    initial = ms["initial_prices"].get(nid, nft["price"])
    if factor is None:
        pct = ms.get("growth_percent", 1.0)
        factor = 1.0 + max(0.0, min(5.0, pct)) / 100.0
    max_price = initial * ms.get("max_price_mult", 5.0)
    new_price = min(max_price, nft["price"] * factor)
    nft["price"] = round(max(initial, new_price), 2)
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
#  РАССЫЛКА ВСЕМ С ЗАДЕРЖКОЙ
# ============================================================
async def broadcast(text: str, kb=None):
    uids = list(DATA["users"].keys())
    for uid_s in uids:
        try:
            await bot.send_message(int(uid_s), text, reply_markup=kb)
        except Exception:
            pass
        await asyncio.sleep(8 + random.random())

# ============================================================
#  ПРОФИЛЬ / КЛАВИАТУРА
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
    return (
        "🎮 <b>DARKGRAM</b>\n" + q(
            f"👤 Игрок: <b>{u.get('username') or 'user'}</b>\n"
            f"🏅 Уровень: <b>{level}</b> (до следующего {need:.1f}⭐)\n"
            f"📈 Оборот: {turnover:.1f}⭐\n"
            f"⭐ Баланс: <b>{u.get('balance', 0):.1f}⭐</b>\n"
            f"❄️ Снежинки: {u.get('snowflakes', 0)}\n"
            f"🎒 NFT: {len(inv)}\n"
            f"👕 Надето: {equipped}\n"
            f"{bonus_line}"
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
        [KeyboardButton(text="/market"), KeyboardButton(text="/play")],
    ],
    resize_keyboard=True,
)

# ============================================================
#  СТАРТ / HELP
# ============================================================
@router.message(CommandStart())
async def cmd_start(m: Message):
    u = get_user(m.from_user.id)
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
        + q("• /pvp — Краш-Ракетка (2–20 игроков, сбор 1 мин, ставки от 1⭐)\n"
            "• /cases — открывай кейсы с NFT и валютой\n"
            "• /market — покупай и продавай NFT\n"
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

@router.message(Command("help", "хелп"))
async def cmd_help(m: Message):
    text = "🆘 <b>Помощь и инструкции</b>\n" + q(
        "🎁 <b>Кейсы</b>\nЖми /cases → выбери кейс → кнопка «Открыть».\n\n"
        "🚀 <b>Краш-Ракетка (/pvp)</b>\nСбор 1 мин, 2–20 игроков.\n"
        "Ставка — любая от 1⭐. Победитель забирает банк.\n\n"
        "🛒 <b>Маркет NFT</b>\n/market — общий список лотов с ценами и ссылками.\n"
        "Цены растут с активностью игроков.\n"
        "Продать: /inv → «Продать» → введи цену.\n\n"
        "🎒 <b>Инвентарь</b>\n/inv — список NFT\n/equip &lt;id&gt; — надеть\n/unequip — снять\n\n"
        "💰 <b>Экономика</b>\n/bonus — +10⭐ раз в 24ч\n/top — топ по обороту\n"
        "/gift &lt;id&gt; &lt;сумма&gt; — подарить ⭐\n"
        "/giftnft &lt;id&gt; &lt;nft_id&gt; — подарить NFT\n\n"
        "🎉 <b>Розыгрыши</b>\n/giveaways — активные\n/join &lt;id&gt; — участвовать"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛠 Админ-панель", callback_data="admin_panel", style="primary")]
    ]) if is_admin(m.from_user.id) else None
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
    await m.answer(q("🎁 Ты получил бонус: <b>+10⭐</b>\nЗаходи завтра ещё!"))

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
#  ИНВЕНТАРЬ / ЭКИП / ПОДАРКИ
# ============================================================
@router.message(Command("inv"))
async def cmd_inv(m: Message):
    uid = str(m.from_user.id)
    inv = DATA["inventory"].get(uid, [])
    if not inv:
        await m.answer(q("🎒 Инвентарь пуст.\nОткрой кейс (/cases) или купи NFT (/market)."))
        return
    lines = []
    kb_rows = []
    for nid in inv:
        nft = DATA["nfts"].get(nid, {"name": nid})
        lines.append(f"• <b>{nft.get('name', nid)}</b> (<code>{nid}</code>)")
        kb_rows.append([InlineKeyboardButton(
            text=f"🛒 Продать {nft.get('name', nid)}",
            callback_data=f"market_sell:{nid}",
            style="primary"
        )])
    await m.answer("🎒 <b>Твой инвентарь</b>\n" + q("\n".join(lines)),
                   reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))

@router.message(Command("equip"))
async def cmd_equip(m: Message):
    args = m.text.split(maxsplit=1)
    if len(args) < 2:
        await m.answer(q("Использование: /equip &lt;id NFT&gt;\nСписок ID: /inv"))
        return
    nid = args[1].strip()
    if nid not in DATA["inventory"].get(str(m.from_user.id), []):
        await m.answer(q("❌ У тебя нет такого NFT. Проверь /inv"))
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
        await m.answer(q("Размер: 0x0 (ничего не надето)"))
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
#  КЕЙСЫ
# ============================================================
@router.message(Command("cases"))
async def cmd_cases(m: Message):
    if not DATA["cases"]:
        await m.answer(q("📦 Кейсов пока нет. Админ скоро добавит!"))
        return
    lines = []
    kb = []
    for cid, c in DATA["cases"].items():
        lines.append(f"🎁 <b>{c['name']}</b> — {c['price']:.1f}⭐")
        kb.append([InlineKeyboardButton(
            text=f"Открыть {c['name']} ({c['price']:.1f}⭐)",
            callback_data=f"case_open:{cid}",
            style="primary"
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
        await cb.message.answer(q("⚠️ В кейсе нет предметов."))
        await cb.answer()
        return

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

    u_now = get_user(cb.from_user.id)
    lvl = level_from_turnover(u_now.get("turnover", 0))
    update_user(cb.from_user.id, level=lvl)

    await cb.message.answer("🎉 <b>Открытие кейса</b>\n" + q(
        f"Кейс: <b>{c['name']}</b>\n"
        f"Выпало: <b>{picked['name']}</b>\n"
        f"Шанс: {picked['chance']}%\n"
        f"Награда: {reward_txt}\n"
        f"🏅 Уровень: {lvl}"
    ))
    for nid in list(DATA["nfts"].keys()):
        if DATA["nfts"][nid].get("in_market"):
            bump_price(nid)
    await cb.answer()

# ============================================================
#  КРАШ-РАКЕТКА
# ============================================================
class CrashStates(StatesGroup):
    waiting_bet = State()

@router.message(Command("pvp"))
async def cmd_pvp(m: Message, state: FSMContext):
    game = DATA["crash"]
    if game and game.get("active"):
        await m.answer(
            "🚀 <b>Краш-Ракетка</b>\n" + q(
                f"Игра уже идёт. Игроков: {len(game.get('players', []))}/20\n"
                f"Старт через {max(0, int(game['end_time']-time.time()))} сек.\n"
                "Жми кнопку ниже, чтобы присоединиться."
            ),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="🚀 Присоединиться", callback_data="crash_join", style="primary")]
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
    await m.answer(
        "🚀 <b>Краш-Ракетка — лобби открыто!</b>\n" + q(
            "Набор игроков: 1 минута\n"
            "Игроков: 2–20\n"
            "Ставка: от 1⭐\n\n"
            "Жми кнопку «Присоединиться», чтобы сделать ставку."
        ),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Присоединиться", callback_data="crash_join", style="primary")]
        ])
    )
    asyncio.create_task(crash_finish_later(DATA["crash"]["started_at"]))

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
        await m.answer(q("❌ Введи число от 1 и больше."))
        return
    u = get_user(m.from_user.id)
    if u["balance"] < bet:
        await m.answer(q("❌ Недостаточно средств."))
        return
    game = DATA["crash"]
    if not game or not game.get("active"):
        await m.answer(q("❌ Игра уже завершилась."))
        await state.clear()
        return
    if len(game.get("players", [])) >= 20:
        await m.answer(q("❌ Игра заполнена (20 игроков)."))
        await state.clear()
        return
    if any(p["uid"] == m.from_user.id for p in game.get("players", [])):
        await m.answer(q("Ты уже сделал ставку в этом раунде."))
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
#  МАРКЕТ NFT (списком, без спама)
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

@router.message(Command("market"))
async def cmd_market(m: Message):
    lots = [(nid, n) for nid, n in DATA["nfts"].items()
            if n.get("in_market") and n.get("stock_left", 0) > 0]
    if not lots:
        await m.answer(q("🛒 Маркет пуст. Выстави NFT из /inv."))
        return
    lots.sort(key=lambda x: x[1].get("price", 0))
    lines = []
    kb = []
    for idx, (nid, n) in enumerate(lots, 1):
        ensure_initial_price(nid)
        initial = DATA["market_settings"]["initial_prices"].get(nid, n["price"])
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
            callback_data=f"market_buy:{nid}",
            style="primary"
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
    await cb.message.answer(q(f"💬 Введи цену для <code>{nid}</code> в ⭐:"))
    await cb.answer()

@router.message(MarketStates.sell_price)
async def mkt_price_set(m: Message, state: FSMContext):
    try:
        price = float(m.text.replace(",", "."))
        if price <= 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Введи число > 0."))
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
    asyncio.create_task(broadcast(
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
    b2 = get_user(cb.from_user.id)
    lvl = level_from_turnover(b2.get("turnover", 0))
    update_user(cb.from_user.id, level=lvl)
    await cb.message.answer(q(f"✅ Куплено <b>{n['name']}</b> за {n['price']:.2f}⭐\n🏅 Уровень: {lvl}"))
    await cb.answer()
    for fid in list(DATA["nfts"].keys()):
        if DATA["nfts"][fid].get("in_market"):
            bump_price(fid)

# ============================================================
#  АДМИН-ПАНЕЛЬ
# ============================================================
@router.callback_query(F.data == "admin_panel")
async def cb_admin_panel(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌ Нет доступа", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Добавить NFT в маркет", callback_data="admin_nft_add", style="primary")],
        [InlineKeyboardButton(text="🏪 Все NFT (цена/удалить)", callback_data="admin_nft_list", style="primary")],
        [InlineKeyboardButton(text="📦 Создать кейс", callback_data="admin_case_new", style="primary")],
        [InlineKeyboardButton(text="📃 Список кейсов", callback_data="admin_case_list", style="primary")],
        [InlineKeyboardButton(text="🎉 Создать розыгрыш", callback_data="admin_giveaway_new", style="primary")],
        [InlineKeyboardButton(text="👤 Выдать валюту юзеру", callback_data="admin_gift_currency", style="primary")],
        [InlineKeyboardButton(text="📈 Рост цен: настроить %", callback_data="admin_growth_pct", style="primary")],
        [InlineKeyboardButton(text="⭐ Поднять цены на N⭐", callback_data="admin_bump_stars", style="primary")],
        [InlineKeyboardButton(text="🔄 Сбросить рост цен", callback_data="admin_reset_growth", style="primary")],
    ])
    await cb.message.answer("🛠 <b>Админ-панель</b>\n" + q("Выбери действие кнопкой ниже:"), reply_markup=kb)
    await cb.answer()

# ---- NFT ----
@router.callback_query(F.data == "admin_nft_add")
async def cb_admin_nft_add(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.nft_link)
    await cb.message.answer(q("🔗 Отправь ссылку на NFT-подарок (название возьмётся из ссылки):"))
    await cb.answer()

@router.message(MarketStates.nft_link)
async def adm_nft_link(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    link = m.text.strip()
    name = link.rstrip("/").split("/")[-1] or "NFT подарок"
    await state.update_data(link=link, name=name)
    await state.set_state(MarketStates.nft_price)
    await m.answer(q(f"💰 Цена (⭐) для <b>{name}</b>:"))

@router.message(MarketStates.nft_price)
async def adm_nft_price(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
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
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    auc = m.text.strip().lower() in ("да", "yes", "1", "д")
    await state.update_data(is_auction=auc,
                            auction_end=int(time.time()) + 3600 if auc else 0)
    await state.set_state(MarketStates.nft_stock)
    await m.answer(q("📦 Сколько штук всего можно купить?"))

@router.message(MarketStates.nft_stock)
async def adm_nft_stock(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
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
        f"🆔 ID: <code>{nid}</code>\n"
        f"💰 Цена: {data['price']:.2f}⭐\n"
        f"📦 Всего: {stock} шт."
    ))
    asyncio.create_task(broadcast(
        "🛒 <b>Новый подарок в маркете!</b>\n" + q(
            f"🎁 <b>{data['name']}</b>\n"
            f"💰 Цена: {data['price']:.2f}⭐\n"
            f"Жми /market, чтобы купить."
        )
    ))

@router.callback_query(F.data == "admin_nft_list")
async def cb_admin_nft_list(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    if not DATA["nfts"]:
        await cb.message.answer(q("Нет NFT."))
        await cb.answer()
        return
    for nid, n in DATA["nfts"].items():
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💲 Изменить цену", callback_data=f"admin_chprice:{nid}", style="primary")],
            [InlineKeyboardButton(text="🗑 Удалить", callback_data=f"admin_delnft:{nid}", style="primary")],
        ])
        await cb.message.answer(q(
            f"🏷 <b>{n['name']}</b>\n"
            f"🆔 ID: <code>{nid}</code>\n"
            f"{price_line(nid)}\n"
            f"📦 Осталось: {n['stock_left']}/{n['stock_total']}\n"
            f"📌 В маркете: {'да' if n.get('in_market') else 'нет'}"
        ), reply_markup=kb)
    await cb.answer()

@router.callback_query(F.data.startswith("admin_chprice:"))
async def cb_admin_chprice(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    nid = cb.data.split(":")[1]
    await state.update_data(chprice_nid=nid)
    await state.set_state(MarketStates.chprice)
    await cb.message.answer(q(f"Введи новую цену для <code>{nid}</code>:"))
    await cb.answer()

@router.message(MarketStates.chprice)
async def adm_chprice_set(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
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
        await m.answer(q(f"✅ Цена <code>{nid}</code> изменена на {price:.2f}⭐"))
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
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    cur = DATA["market_settings"].get("growth_percent", 1.0)
    await state.set_state(MarketStates.growth_pct)
    await cb.message.answer(q(f"📈 Текущий рост: <b>{cur}%</b>.\nВведи новый процент (0–50):"))
    await cb.answer()

@router.message(MarketStates.growth_pct)
async def adm_growth_pct_set(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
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
    await m.answer(q(f"✅ Рост цен: <b>{pct}%</b> за активность."))

@router.callback_query(F.data == "admin_bump_stars")
async def cb_admin_bump_stars(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.manual_bump)
    await cb.message.answer(q("⭐ На сколько звёзд поднять цены всех лотов? (можно отрицательное):"))
    await cb.answer()

@router.message(MarketStates.manual_bump)
async def adm_manual_bump_set(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    try:
        delta = float(m.text.replace(",", "."))
        if delta == 0:
            raise ValueError
    except ValueError:
        await m.answer(q("❌ Введи число (например 5 или -3)."))
        return
    ms = DATA["market_settings"]
    for nid, n in DATA["nfts"].items():
        if not n.get("in_market"):
            continue
        ensure_initial_price(nid)
        initial = ms["initial_prices"].get(nid, n["price"])
        new_price = max(initial, n["price"] + delta)
        n["price"] = round(new_price, 2)
    save_data(DATA)
    await state.clear()
    await m.answer(q(f"✅ Цены лотов изменены на {delta:+.2f}⭐"))

@router.callback_query(F.data == "admin_reset_growth")
async def cb_admin_reset_growth(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    ms = DATA["market_settings"]
    for nid, n in DATA["nfts"].items():
        if nid in ms["initial_prices"]:
            n["price"] = round(ms["initial_prices"][nid], 2)
    ms["growth_percent"] = 1.0
    save_data(DATA)
    await cb.message.answer(q("🔄 Рост сброшен, цены возвращены к начальным."))
    await cb.answer()

# ---- Кейсы ----
@router.callback_query(F.data == "admin_case_new")
async def cb_admin_case_new(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    await state.clear()
    await state.update_data(case_items=[])
    await state.set_state(MarketStates.case_name)
    await cb.message.answer(q("📦 Название кейса:"))
    await cb.answer()

@router.message(MarketStates.case_name)
async def adm_case_name(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    await state.update_data(case_name=m.text.strip(), case_items=[])
    await state.set_state(MarketStates.case_price)
    await m.answer(q("💰 Цена кейса (⭐):"))

@router.message(MarketStates.case_price)
async def adm_case_price(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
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
    await m.answer(q("🎁 Название предмета (или 'готово' чтобы сохранить):"))

@router.message(MarketStates.case_item_name)
async def adm_case_item_name(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    if m.text.strip().lower() in ("готово", "done"):
        data = await state.get_data()
        if not data.get("case_items"):
            await m.answer(q("⚠️ Добавь хотя бы один предмет."))
            return
        cid = "case_" + uuid.uuid4().hex[:8]
        DATA["cases"][cid] = {
            "name": data["case_name"],
            "price": data["case_price"],
            "items": data["case_items"]
        }
        save_data(DATA)
        await state.clear()
        await m.answer(q(
            f"✅ Кейс <b>{data['case_name']}</b> создан!\n"
            f"ID: <code>{cid}</code>\n"
            f"Предметов: {len(data['case_items'])}"
        ))
        asyncio.create_task(broadcast(
            "📦 <b>Новый кейс в игре!</b>\n" + q(
                f"🎁 <b>{data['case_name']}</b>\n"
                f"💰 Цена: {data['case_price']:.2f}⭐\n"
                f"Жми /cases, чтобы открыть."
            )
        ))
        return
    await state.update_data(cur_item_name=m.text.strip())
    await state.set_state(MarketStates.case_item_chance)
    await m.answer(q("📊 Шанс (0–100):"))

@router.message(MarketStates.case_item_chance)
async def adm_case_item_chance(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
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
    await m.answer(q("🎯 Тип награды: balance / snowflakes / nft"))

@router.message(MarketStates.case_item_type)
async def adm_case_item_type(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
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
    if not is_admin(m.from_user.id):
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
    await m.answer(q("✅ Предмет добавлен. Следующий предмет или 'готово':"))

@router.callback_query(F.data == "admin_case_list")
async def cb_admin_case_list(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    if not DATA["cases"]:
        await cb.message.answer(q("Кейсов нет."))
        await cb.answer()
        return
    for cid, c in DATA["cases"].items():
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🗑 Удалить кейс", callback_data=f"admin_delcase:{cid}", style="primary")]
        ])
        items_txt = "\n".join(
            f"  • {it['name']} — {it['chance']}% ({it['reward_type']}: {it['reward_value']})"
            for it in c["items"]
        )
        await cb.message.answer(q(
            f"📦 <b>{c['name']}</b> — {c['price']:.2f}⭐\n"
            f"ID: <code>{cid}</code>\n{items_txt}"
        ), reply_markup=kb)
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
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.give_title)
    await cb.message.answer(q("🎉 Название розыгрыша:"))
    await cb.answer()

@router.message(MarketStates.give_title)
async def adm_give_title(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    await state.update_data(give_title=m.text.strip())
    await state.set_state(MarketStates.give_prize)
    await m.answer(q("🏆 Приз (например 100⭐ или NFT ID):"))

@router.message(MarketStates.give_prize)
async def adm_give_prize(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    await state.update_data(give_prize=m.text.strip())
    await state.set_state(MarketStates.give_time)
    await m.answer(q("⏰ Через сколько часов закончится? (число):"))

@router.message(MarketStates.give_time)
async def adm_give_time(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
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
    await m.answer(q(f"✅ Розыгрыш #{gid} создан на {hours} ч.\nПриз: {data['give_prize']}"))
    asyncio.create_task(broadcast(
        "🎉 <b>Новый розыгрыш!</b>\n" + q(
            f"🏆 Приз: {data['give_prize']}\n"
            f"⏰ До: {datetime.fromtimestamp(DATA['giveaways'][gid]['end_time']):%d.%m %H:%M}\n"
            f"Участвуй: /join {gid}"
        )
    ))

# ---- Выдача валюты ----
@router.callback_query(F.data == "admin_gift_currency")
async def cb_admin_gift_currency(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.admin_gift_target)
    await cb.message.answer(q("👤 Введи user_id получателя:"))
    await cb.answer()

@router.message(MarketStates.admin_gift_target)
async def adm_gift_target(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    try:
        target = int(m.text.strip())
    except ValueError:
        await m.answer(q("❌ Неверный user_id."))
        return
    await state.update_data(target=target)
    await state.set_state(MarketStates.admin_gift_amount)
    await m.answer(q("💰 Сколько ⭐ выдать?"))

@router.message(MarketStates.admin_gift_amount)
async def adm_gift_amount(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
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
#  ЗАПУСК
# ============================================================
async def main():
    log.info("Бот запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
