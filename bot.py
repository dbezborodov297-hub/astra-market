BOT_TOKEN = "8720082091:AAHsJyGCCUZi_p6fEYM8tIW018hqNZNhuyQ"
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

def nft_title_from_link(link: str) -> str:
    # вытаскиваем название из ссылки: /nft/xxx или последний сегмент
    try:
        part = link.rstrip("/").split("/")[-1]
        return part if part else "NFT подарок"
    except Exception:
        return "NFT подарок"

# ============================================================
#  UI / ПРОФИЛЬ
# ============================================================
def profile_text(uid: int) -> str:
    u = get_user(uid)
    inv = DATA["inventory"].get(str(uid), [])
    equipped = u.get("equipped_nft") or "—"
    bonus_ready = (time.time() - u.get("last_bonus", 0)) >= 24 * 3600
    bonus_line = "🎁 Бонус доступен — жми /bonus (+10⭐)" if bonus_ready else \
        f"⏳ Бонус через {int(24*3600 - (time.time()-u.get('last_bonus',0)))} сек"
    return (
        "🎮 <b>DARKGRAM</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👤 Игрок: <b>{u.get('username') or 'user'}</b>\n"
        f"🏅 Уровень: {u.get('level', 1)}\n"
        f"📈 Оборот: {u.get('turnover', 0):.1f}⭐\n"
        f"⭐ Баланс: <b>{u.get('balance', 0):.1f}⭐</b>\n"
        f"❄️ Снежинки: {u.get('snowflakes', 0)}\n"
        f"🎒 NFT: {len(inv)}\n"
        f"👕 Надето: {equipped}\n"
        f"{bonus_line}\n"
        "━━━━━━━━━━━━━━━━━━"
    )

main_kb = ReplyKeyboardMarkup(
    keyboard=[
        [KeyboardButton(text="/cases"), KeyboardButton(text="/chicken")],
        [KeyboardButton(text="/pvp"), KeyboardButton(text="/upgrade")],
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
#  СТАРТ / ИНСТРУКЦИИ / HELP
# ============================================================
@router.message(CommandStart())
async def cmd_start(m: Message):
    get_user(m.from_user.id)
    update_user(m.from_user.id, username=m.from_user.username or str(m.from_user.id))
    welcome = (
        "👋 <b>Добро пожаловать в Darkgram!</b>\n\n"
        "Это игровой бот с кейсами, дуэлями, маркетом NFT и кучей азарта.\n"
        "💸 Тебе уже начислено <b>50⭐</b> на старт!\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "🎮 <b>Как играть:</b>\n"
        "• /chicken — крути коровку, выбирай ставку и забирай банк\n"
        "• /pvp — вызови соперника на дуэль (победитель забирает всё)\n"
        "• /upgrade — улучшай ставку с шансом ×2 (60%)\n"
        "• /cases — открывай кейсы с NFT и валютой\n"
        "• /market — покупай и продавай NFT\n"
        "• /inv — твой инвентарь\n"
        "• /top — таблица лидеров\n"
        "• /bonus — забирай бесплатные 10⭐ каждый день\n"
        "• /giveaways — участвуй в розыгрышах\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Жми <b>/help</b>, чтобы увидеть все команды и подробные инструкции."
    )
    await m.answer(welcome, reply_markup=main_kb)

@router.message(Command("play"))
async def cmd_play(m: Message):
    await m.answer(profile_text(m.from_user.id), reply_markup=main_kb)

@router.message(Command("help", "хелп"))
async def cmd_help(m: Message):
    text = (
        "🆘 <b>Помощь по командам</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "🎁 <b>Кейсы</b>\n"
        "/cases — список кейсов и открытие\n"
        "Как открыть: жми /cases → выбери кейс → нажми кнопку.\n\n"
        "🎲 <b>Игры</b>\n"
        "/chicken — коровка. Выбери ставку кнопкой, шанс и множитель указаны.\n"
        "/pvp — дуэль с ботом. Победитель забирает ставку.\n"
        "/upgrade &lt;ставка&gt; — шанс ×2 (60%). Пример: /upgrade 50\n\n"
        "🎉 <b>Розыгрыши</b>\n"
        "/giveaways — активные розыгрыши\n"
        "/join &lt;id&gt; — участвовать\n\n"
        "🎒 <b>Инвентарь</b>\n"
        "/inv — NFT в инвентаре\n"
        "/equip &lt;id&gt; — надеть NFT\n"
        "/unequip — снять\n"
        "/equipsize — размер надетого\n\n"
        "🛒 <b>Маркет NFT</b>\n"
        "/market — купить/продать NFT\n"
        "Как продать: /inv → нажми «Продать» → введи цену.\n\n"
        "💰 <b>Экономика</b>\n"
        "/bonus — бонус +10⭐ раз в 24ч\n"
        "/top — топ по обороту\n"
        "/gift &lt;id&gt; &lt;сумма&gt; — подарить ⭐\n"
        "/giftnft &lt;id&gt; &lt;nft_id&gt; — подарить NFT\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "🎮 /play — профиль и клавиатура"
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
        await m.answer(f"⏳ Бонус ещё не готов. Подожди {left} сек.")
        return
    update_user(m.from_user.id, balance=u["balance"] + 10.0, last_bonus=int(time.time()))
    await m.answer("🎁 Ты получил бонус: <b>+10⭐</b>\nЗаходи завтра ещё!")

@router.message(Command("top"))
async def cmd_top(m: Message):
    users = list(DATA["users"].items())
    users.sort(key=lambda x: x[1].get("turnover", 0), reverse=True)
    text = "🏆 <b>Топ игроков по обороту:</b>\n\n"
    for i, (uid, u) in enumerate(users[:10], 1):
        text += f"{i}. {u.get('username') or uid} — {u.get('turnover', 0):.1f}⭐ (баланс {u.get('balance', 0):.1f}⭐)\n"
    await m.answer(text if users else "Пока пусто.")

# ============================================================
#  ИНВЕНТАРЬ / ЭКИП / ПОДАРКИ
# ============================================================
@router.message(Command("inv"))
async def cmd_inv(m: Message):
    uid = str(m.from_user.id)
    inv = DATA["inventory"].get(uid, [])
    if not inv:
        await m.answer("🎒 Инвентарь пуст.\nОткрой кейс (/cases) или купи NFT (/market).")
        return
    text = "🎒 <b>Твой инвентарь:</b>\n\n"
    kb_rows = []
    for nid in inv:
        nft = DATA["nfts"].get(nid, {"name": nid})
        text += f"• <b>{nft.get('name', nid)}</b>  (<code>{nid}</code>)\n"
        kb_rows.append([InlineKeyboardButton(
            text=f"🛒 Продать {nft.get('name', nid)}",
            callback_data=f"market_sell:{nid}",
            style="primary"
        )])
    await m.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))

@router.message(Command("equip"))
async def cmd_equip(m: Message):
    args = m.text.split(maxsplit=1)
    if len(args) < 2:
        await m.answer("Использование: /equip &lt;id NFT&gt;\nСписок ID: /inv")
        return
    nid = args[1].strip()
    if nid not in DATA["inventory"].get(str(m.from_user.id), []):
        await m.answer("❌ У тебя нет такого NFT. Проверь /inv")
        return
    update_user(m.from_user.id, equipped_nft=nid)
    await m.answer(f"👕 Надето: <b>{DATA['nfts'].get(nid, {}).get('name', nid)}</b>")

@router.message(Command("unequip"))
async def cmd_unequip(m: Message):
    update_user(m.from_user.id, equipped_nft=None)
    await m.answer("👕 NFT снято.")

@router.message(Command("equipsize"))
async def cmd_equipsize(m: Message):
    u = get_user(m.from_user.id)
    if not u.get("equipped_nft"):
        await m.answer("Размер: 0x0 (ничего не надето)")
        return
    await m.answer(f"👕 Надето: {u['equipped_nft']}\n📐 Размер: 1x1")

@router.message(Command("gift"))
async def cmd_gift(m: Message):
    args = m.text.split()
    if len(args) != 3:
        await m.answer("Использование: /gift &lt;user_id&gt; &lt;сумма⭐&gt;\nПример: /gift 123456789 50")
        return
    try:
        target = int(args[1])
        amount = float(args[2].replace(",", "."))
    except ValueError:
        await m.answer("❌ Неверные параметры.")
        return
    u = get_user(m.from_user.id)
    if amount <= 0 or u["balance"] < amount:
        await m.answer("❌ Недостаточно средств.")
        return
    t = get_user(target)
    update_user(m.from_user.id, balance=u["balance"] - amount)
    update_user(target, balance=t["balance"] + amount)
    await m.answer(f"🎁 Ты подарил {amount:.1f}⭐ пользователю {target}")

@router.message(Command("giftnft"))
async def cmd_giftnft(m: Message):
    args = m.text.split()
    if len(args) != 3:
        await m.answer("Использование: /giftnft &lt;user_id&gt; &lt;id NFT&gt;")
        return
    try:
        target = int(args[1])
    except ValueError:
        await m.answer("❌ Неверный user_id.")
        return
    nid = args[2].strip()
    uid = str(m.from_user.id)
    inv = DATA["inventory"].get(uid, [])
    if nid not in inv:
        await m.answer("❌ У тебя нет такого NFT.")
        return
    inv.remove(nid)
    DATA["inventory"][uid] = inv
    DATA["inventory"].setdefault(str(target), []).append(nid)
    save_data(DATA)
    await m.answer(f"🎁 NFT <code>{nid}</code> подарен {target}")

# ============================================================
#  КЕЙСЫ
# ============================================================
@router.message(Command("cases"))
async def cmd_cases(m: Message):
    if not DATA["cases"]:
        await m.answer("📦 Кейсов пока нет. Админ скоро добавит!")
        return
    text = "📦 <b>Доступные кейсы:</b>\n\n"
    kb = []
    for cid, c in DATA["cases"].items():
        text += f"🎁 <b>{c['name']}</b> — {c['price']:.1f}⭐\n"
        kb.append([InlineKeyboardButton(
            text=f"Открыть {c['name']} ({c['price']:.1f}⭐)",
            callback_data=f"case_open:{cid}",
            style="primary"
        )])
    await m.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))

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
    update_user(cb.from_user.id, balance=u["balance"] - c["price"])

    items = c.get("items", [])
    if not items:
        await cb.message.answer("⚠️ В кейсе нет предметов.")
        await cb.answer()
        return

    r = random.uniform(0, 100)
    acc = 0
    picked = items[-1]
    for it in items:
        acc += it["chance"]
        if r <= acc:
            picked = it
            break

    rtype, rval = picked["reward_type"], picked["reward_value"]
    if rtype == "balance":
        update_user(cb.from_user.id, balance=get_user(cb.from_user.id)["balance"] + float(rval))
        reward_txt = f"+{float(rval):.1f}⭐"
    elif rtype == "snowflakes":
        u2 = get_user(cb.from_user.id)
        update_user(cb.from_user.id, snowflakes=u2["snowflakes"] + int(float(rval)))
        reward_txt = f"+{int(float(rval))}❄️"
    else:
        DATA["inventory"].setdefault(str(cb.from_user.id), []).append(rval)
        save_data(DATA)
        reward_txt = f"NFT <code>{rval}</code>"

    await cb.message.answer(
        f"🎉 Ты открыл <b>{c['name']}</b>\nВыпало: <b>{picked['name']}</b> ({reward_txt})"
    )
    await cb.answer()

# ============================================================
#  ИГРЫ
# ============================================================
@router.message(Command("chicken"))
async def cmd_chicken(m: Message):
    u = get_user(m.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="50⭐ (шанс 50%)", callback_data="chick:50:50", style="primary")],
        [InlineKeyboardButton(text="100⭐ (шанс 55%)", callback_data="chick:100:55", style="primary")],
        [InlineKeyboardButton(text="250⭐ (шанс 60%)", callback_data="chick:250:60", style="primary")],
        [InlineKeyboardButton(text="500⭐ (шанс 65%)", callback_data="chick:500:65", style="primary")],
    ])
    await m.answer(
        f"🐔 <b>Коровка</b>\nБаланс: {u['balance']:.1f}⭐\nВыбери ставку:",
        reply_markup=kb
    )

@router.callback_query(F.data.startswith("chick:"))
async def cb_chicken(cb: CallbackQuery):
    _, bet_s, chance_s = cb.data.split(":")
    bet = float(bet_s)
    chance = float(chance_s) / 100
    u = get_user(cb.from_user.id)
    if u["balance"] < bet:
        await cb.answer("❌ Недостаточно средств", show_alert=True)
        return
    if random.random() < chance:
        update_user(cb.from_user.id, balance=u["balance"] + bet)
        await cb.message.answer(f"🐔 Коровка принесла <b>+{bet:.1f}⭐</b>! Победа!")
    else:
        update_user(cb.from_user.id, balance=u["balance"] - bet)
        await cb.message.answer(f"🐔 Коровка убежала... <b>-{bet:.1f}⭐</b>")
    await cb.answer()

@router.message(Command("pvp"))
async def cmd_pvp(m: Message):
    u = get_user(m.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="50⭐", callback_data="pvp:50", style="primary")],
        [InlineKeyboardButton(text="100⭐", callback_data="pvp:100", style="primary")],
        [InlineKeyboardButton(text="250⭐", callback_data="pvp:250", style="primary")],
    ])
    await m.answer(
        f"⚔️ <b>PvP-дуэль</b>\nБаланс: {u['balance']:.1f}⭐\nВыбери ставку (победитель забирает всё):",
        reply_markup=kb
    )

@router.callback_query(F.data.startswith("pvp:"))
async def cb_pvp(cb: CallbackQuery):
    bet = float(cb.data.split(":")[1])
    u = get_user(cb.from_user.id)
    if u["balance"] < bet:
        await cb.answer("❌ Недостаточно средств", show_alert=True)
        return
    if random.random() < 0.5:
        update_user(cb.from_user.id, balance=u["balance"] + bet)
        await cb.message.answer(f"⚔️ Ты победил бота! <b>+{bet:.1f}⭐</b>")
    else:
        update_user(cb.from_user.id, balance=u["balance"] - bet)
        await cb.message.answer(f"⚔️ Бот оказался сильнее... <b>-{bet:.1f}⭐</b>")
    await cb.answer()

@router.message(Command("upgrade"))
async def cmd_upgrade(m: Message):
    args = m.text.split()
    if len(args) < 2:
        await m.answer("Использование: /upgrade &lt;ставка⭐&gt;\nПример: /upgrade 50")
        return
    try:
        bet = float(args[1].replace(",", "."))
    except ValueError:
        await m.answer("❌ Неверная ставка.")
        return
    u = get_user(m.from_user.id)
    if bet <= 0 or u["balance"] < bet:
        await m.answer("❌ Недостаточно средств.")
        return
    if random.random() < 0.6:
        update_user(m.from_user.id, balance=u["balance"] + bet)
        await m.answer(f"⬆️ Улучшение успешно! <b>+{bet:.1f}⭐</b> (шанс 60%)")
    else:
        update_user(m.from_user.id, balance=u["balance"] - bet)
        await m.answer(f"💥 Улучшение провалено... <b>-{bet:.1f}⭐</b>")

# ============================================================
#  РОЗЫГРЫШИ
# ============================================================
@router.message(Command("giveaways"))
async def cmd_giveaways(m: Message):
    active = {gid: g for gid, g in DATA["giveaways"].items() if not g.get("finished")}
    if not active:
        await m.answer("🎉 Активных розыгрышей нет.")
        return
    text = "🎉 <b>Активные розыгрыши:</b>\n\n"
    for gid, g in active.items():
        text += f"#{gid} {g['title']} — {g['prize']} (до {datetime.fromtimestamp(g['end_time']):%d.%m %H:%M})\n"
    await m.answer(text + "\nУчаствовать: /join &lt;id&gt;")

@router.message(Command("join"))
async def cmd_join(m: Message):
    args = m.text.split()
    if len(args) < 2:
        await m.answer("Использование: /join &lt;id&gt;")
        return
    gid = args[1]
    g = DATA["giveaways"].get(gid)
    if not g or g.get("finished"):
        await m.answer("❌ Розыгрыш не найден.")
        return
    if m.from_user.id in g["participants"]:
        await m.answer("Ты уже участвуешь.")
        return
    g["participants"].append(m.from_user.id)
    save_data(DATA)
    await m.answer(f"✅ Ты участвуешь в розыгрыше #{gid}")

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

@router.message(Command("market"))
async def cmd_market(m: Message):
    lots = [(nid, n) for nid, n in DATA["nfts"].items()
            if n.get("in_market") and n.get("stock_left", 0) > 0]
    if not lots:
        await m.answer("🛒 Маркет пуст. Выстави NFT из /inv.")
        return
    lots.sort(key=lambda x: x[1].get("price", 0))
    for nid, n in lots:
        tag = "🔨 АУКЦИОН" if n.get("is_auction") else "💰 Обычная продажа"
        link = n.get("link") or "—"
        text = (
            f"🏷 <b>{n['name']}</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"💰 Цена: <b>{n['price']:.1f}⭐</b>\n"
            f"📦 Осталось: <b>{n['stock_left']}</b> шт.\n"
            f"📌 Статус: {tag}\n"
            f"🔗 Ссылка: {link}\n"
            f"🆔 ID: <code>{nid}</code>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"🛒 Купить за {n['price']:.1f}⭐", callback_data=f"market_buy:{nid}", style="primary")]
        ])
        await m.answer(text, reply_markup=kb)

@router.callback_query(F.data.startswith("market_sell:"))
async def cb_market_sell(cb: CallbackQuery, state: FSMContext):
    nid = cb.data.split(":")[1]
    if nid not in DATA["inventory"].get(str(cb.from_user.id), []):
        await cb.answer("❌ Нет в инвентаре", show_alert=True)
        return
    await state.update_data(sell_nid=nid, seller_id=cb.from_user.id)
    await state.set_state(MarketStates.sell_price)
    await cb.message.answer(f"💬 Введи цену для <code>{nid}</code> в ⭐:")
    await cb.answer()

@router.message(MarketStates.sell_price)
async def mkt_price_set(m: Message, state: FSMContext):
    try:
        price = float(m.text.replace(",", "."))
        if price <= 0:
            raise ValueError
    except ValueError:
        await m.answer("❌ Введи число > 0.")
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
    save_data(DATA)
    await state.clear()
    await m.answer(f"✅ <b>{DATA['nfts'][nid]['name']}</b> выставлен за {price:.1f}⭐")

@router.callback_query(F.data.startswith("market_buy:"))
async def cb_market_buy(cb: CallbackQuery):
    nid = cb.data.split(":")[1]
    n = DATA["nfts"].get(nid)
    if not n or not n.get("in_market") or n.get("stock_left", 0) <= 0:
        await cb.answer("❌ Лот недоступен", show_alert=True)
        return
    if n.get("is_auction") and time.time() < n.get("auction_end", 0):
        await cb.answer("🔨 Аукцион ещё идёт.", show_alert=True)
        return
    buyer = get_user(cb.from_user.id)
    if buyer["balance"] < n["price"]:
        await cb.answer("❌ Недостаточно средств", show_alert=True)
        return
    update_user(cb.from_user.id, balance=buyer["balance"] - n["price"])
    DATA["inventory"].setdefault(str(cb.from_user.id), []).append(nid)
    n["stock_left"] -= 1
    if n["stock_left"] <= 0:
        n["in_market"] = False
    save_data(DATA)
    await cb.message.answer(f"✅ Куплено <b>{n['name']}</b> за {n['price']:.1f}⭐")
    await cb.answer()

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
    ])
    await cb.message.answer("🛠 <b>Админ-панель</b>\nВыбери действие:", reply_markup=kb)
    await cb.answer()

# ---- NFT ----
@router.callback_query(F.data == "admin_nft_add")
async def cb_admin_nft_add(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.nft_link)
    await cb.message.answer("🔗 Отправь ссылку на NFT-подарок (название возьмётся из ссылки):")
    await cb.answer()

@router.message(MarketStates.nft_link)
async def adm_nft_link(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    link = m.text.strip()
    name = nft_title_from_link(link)
    await state.update_data(link=link, name=name)
    await state.set_state(MarketStates.nft_price)
    await m.answer(f"💰 Цена (⭐) для <b>{name}</b>:")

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
        await m.answer("❌ Число > 0.")
        return
    await state.update_data(price=price)
    await state.set_state(MarketStates.nft_auction)
    await m.answer("🔨 Аукцион? (да/нет):")

@router.message(MarketStates.nft_auction)
async def adm_nft_auction(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    auc = m.text.strip().lower() in ("да", "yes", "1", "д")
    await state.update_data(is_auction=auc, auction_end=int(time.time()) + 3600 if auc else 0)
    await state.set_state(MarketStates.nft_stock)
    await m.answer("📦 Сколько штук всего можно купить?")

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
        await m.answer("❌ Целое > 0.")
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
    save_data(DATA)
    await state.clear()
    await m.answer(
        f"✅ NFT <b>{data['name']}</b> добавлен!\n"
        f"🆔 ID: <code>{nid}</code>\n"
        f"💰 Цена: {data['price']:.1f}⭐\n"
        f"📦 Всего: {stock} шт."
    )

@router.callback_query(F.data == "admin_nft_list")
async def cb_admin_nft_list(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    if not DATA["nfts"]:
        await cb.message.answer("Нет NFT.")
        await cb.answer()
        return
    for nid, n in DATA["nfts"].items():
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💲 Изменить цену", callback_data=f"admin_chprice:{nid}", style="primary")],
            [InlineKeyboardButton(text="🗑 Удалить", callback_data=f"admin_delnft:{nid}", style="primary")],
        ])
        await cb.message.answer(
            f"🏷 <b>{n['name']}</b>\n"
            f"━━━━━━━━━━━━━━\n"
            f"🆔 ID: <code>{nid}</code>\n"
            f"💰 Цена: {n['price']:.1f}⭐\n"
            f"📦 Осталось: {n['stock_left']}/{n['stock_total']}\n"
            f"📌 В маркете: {'да' if n.get('in_market') else 'нет'}",
            reply_markup=kb
        )
    await cb.answer()

@router.callback_query(F.data.startswith("admin_chprice:"))
async def cb_admin_chprice(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    nid = cb.data.split(":")[1]
    await state.update_data(chprice_nid=nid)
    await state.set_state(MarketStates.chprice)
    await cb.message.answer(f"Введи новую цену для <code>{nid}</code>:")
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
        await m.answer("❌ Число > 0.")
        return
    data = await state.get_data()
    nid = data["chprice_nid"]
    if nid in DATA["nfts"]:
        DATA["nfts"][nid]["price"] = price
        save_data(DATA)
        await m.answer(f"✅ Цена <code>{nid}</code> изменена на {price:.1f}⭐")
    else:
        await m.answer("❌ NFT не найден.")
    await state.clear()

@router.callback_query(F.data.startswith("admin_delnft:"))
async def cb_admin_delnft(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    nid = cb.data.split(":")[1]
    DATA["nfts"].pop(nid, None)
    save_data(DATA)
    await cb.message.answer(f"🗑 NFT <code>{nid}</code> удалён.")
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
    await cb.message.answer("📦 Название кейса:")
    await cb.answer()

@router.message(MarketStates.case_name)
async def adm_case_name(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    await state.update_data(case_name=m.text.strip(), case_items=[])
    await state.set_state(MarketStates.case_price)
    await m.answer("💰 Цена кейса (⭐):")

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
        await m.answer("❌ Число > 0.")
        return
    await state.update_data(case_price=price)
    await state.set_state(MarketStates.case_item_name)
    await m.answer("🎁 Название предмета (или 'готово' чтобы сохранить):")

@router.message(MarketStates.case_item_name)
async def adm_case_item_name(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    if m.text.strip().lower() in ("готово", "done"):
        data = await state.get_data()
        cid = "case_" + uuid.uuid4().hex[:8]
        DATA["cases"][cid] = {
            "name": data["case_name"],
            "price": data["case_price"],
            "items": data["case_items"]
        }
        save_data(DATA)
        await state.clear()
        await m.answer(f"✅ Кейс <b>{data['case_name']}</b> создан!\nID: <code>{cid}</code>")
        return
    await state.update_data(cur_item_name=m.text.strip())
    await state.set_state(MarketStates.case_item_chance)
    await m.answer("📊 Шанс (0–100):")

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
        await m.answer("❌ Число от 1 до 100.")
        return
    await state.update_data(cur_item_chance=ch)
    await state.set_state(MarketStates.case_item_type)
    await m.answer("🎯 Тип награды: balance / snowflakes / nft")

@router.message(MarketStates.case_item_type)
async def adm_case_item_type(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    t = m.text.strip().lower()
    if t not in ("balance", "snowflakes", "nft"):
        await m.answer("❌ Только balance / snowflakes / nft")
        return
    await state.update_data(cur_item_type=t)
    await state.set_state(MarketStates.case_item_value)
    if t == "balance":
        await m.answer("💰 Сколько ⭐?")
    elif t == "snowflakes":
        await m.answer("❄️ Сколько снежинок?")
    else:
        await m.answer("🎁 Введи ID NFT:")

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
    await m.answer("✅ Предмет добавлен. Следующий предмет или 'готово':")

@router.callback_query(F.data == "admin_case_list")
async def cb_admin_case_list(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    if not DATA["cases"]:
        await cb.message.answer("Кейсов нет.")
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
        await cb.message.answer(
            f"📦 <b>{c['name']}</b> — {c['price']:.1f}⭐\nID: <code>{cid}</code>\n{items_txt}",
            reply_markup=kb
        )
    await cb.answer()

@router.callback_query(F.data.startswith("admin_delcase:"))
async def cb_admin_delcase(cb: CallbackQuery):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    cid = cb.data.split(":")[1]
    DATA["cases"].pop(cid, None)
    save_data(DATA)
    await cb.message.answer(f"🗑 Кейс <code>{cid}</code> удалён.")
    await cb.answer()

# ---- Розыгрыш ----
@router.callback_query(F.data == "admin_giveaway_new")
async def cb_admin_giveaway_new(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.give_title)
    await cb.message.answer("🎉 Название розыгрыша:")
    await cb.answer()

@router.message(MarketStates.give_title)
async def adm_give_title(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    await state.update_data(give_title=m.text.strip())
    await state.set_state(MarketStates.give_prize)
    await m.answer("🏆 Приз (например 100⭐ или NFT ID):")

@router.message(MarketStates.give_prize)
async def adm_give_prize(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    await state.update_data(give_prize=m.text.strip())
    await state.set_state(MarketStates.give_time)
    await m.answer("⏰ Через сколько часов закончится? (число):")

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
        await m.answer("❌ Число > 0.")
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
    await m.answer(f"✅ Розыгрыш #{gid} создан на {hours} ч.\nПриз: {data['give_prize']}")

# ---- Выдача валюты ----
@router.callback_query(F.data == "admin_gift_currency")
async def cb_admin_gift_currency(cb: CallbackQuery, state: FSMContext):
    if not is_admin(cb.from_user.id):
        await cb.answer("❌", show_alert=True)
        return
    await state.set_state(MarketStates.admin_gift_target)
    await cb.message.answer("👤 Введи user_id получателя:")
    await cb.answer()

@router.message(MarketStates.admin_gift_target)
async def adm_gift_target(m: Message, state: FSMContext):
    if not is_admin(m.from_user.id):
        await state.clear()
        return
    try:
        target = int(m.text.strip())
    except ValueError:
        await m.answer("❌ Неверный user_id.")
        return
    await state.update_data(target=target)
    await state.set_state(MarketStates.admin_gift_amount)
    await m.answer("💰 Сколько ⭐ выдать?")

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
        await m.answer("❌ Число > 0.")
        return
    data = await state.get_data()
    target = data["target"]
    t = get_user(target)
    update_user(target, balance=t["balance"] + amount)
    await state.clear()
    await m.answer(f"✅ Выдано {amount:.1f}⭐ пользователю {target}")

# ============================================================
#  ЗАПУСК
# ============================================================
async def main():
    log.info("Бот запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
