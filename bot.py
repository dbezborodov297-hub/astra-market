import asyncio
import os
import json
import random
import time
import re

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

# ⬇⬇⬇ ВСТАВЬ СВОЙ ТОКЕН ⬇⬇⬇
BOT_TOKEN = "9170337350:AAGrnh9sVDJKR-5_M-2uBvqEB4EE47BopkY"
# ⬆⬆⬆ ВСТАВЬ СВОЙ ТОКЕН ⬆⬆⬆

# ⬇⬇⬇ ВПИШИ СВОЙ TELEGRAM ID ⬇⬇⬇
ADMIN_IDS = {8907438590}
# ⬆⬆⬆ ВПИШИ СВОЙ TELEGRAM ID ⬆⬆⬆

WEBAPP_URL = "https://dbezborodov297-hub.github.io/astra-market/"

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

DATA_FILE = "data.json"
LEADERBOARD_FILE = "leaderboard.json"

# ─── ФАРМ: каждые 2 минуты ────────────────────────────────
BONUS_MIN_SEC = 2 * 60
BONUS_MAX_SEC = 2 * 60
BONUS_MIN_AMOUNT = 5
BONUS_MAX_AMOUNT = 15
START_IRISKI_MIN = 30
START_IRISKI_MAX = 60

_data_lock = asyncio.Lock()
_dirty = False
market_drafts = {}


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
        await _run_git("pull", "--rebase", "origin", "main")
    except Exception as e:
        print("git_pull_data error:", e)


async def export_leaderboard():
    data = _load_raw()
    rows = []
    for k, v in data.items():
        if isinstance(v, dict) and not k.startswith("_") and "irises" in v:
            try:
                uid_int = int(k)
            except Exception:
                uid_int = None
            rows.append({
                "id": uid_int,
                "name": v.get("name", "Игрок"),
                "irises": int(v.get("irises", 0)),
                "turnover": round(float(v.get("turnover", 0)), 2),
                "nft_count": len(v.get("inventory", [])) if isinstance(v.get("inventory"), list) else 0,
                "level": level_from_turnover(float(v.get("turnover", 0))),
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


async def periodic_git_sync():
    while True:
        await asyncio.sleep(180)
        try:
            await git_pull_data()
            await git_commit_data(force=True)
        except Exception as e:
            print("periodic_git_sync error:", e)


# ─── ПРОФИЛЬ ────────────────────────────────────────────────
def _default_profile(name: str = "Игрок") -> dict:
    return {
        "name": name,
        "irises": random.randint(START_IRISKI_MIN, START_IRISKI_MAX),
        "bonus_last": 0,
        "bonus_next": 0,
        "inventory": [],
        "turnover": 0.0,
    }


def _clean_profile(rec: dict) -> dict:
    if not isinstance(rec, dict):
        rec = _default_profile()
    rec.setdefault("name", "Игрок")
    if "irises" not in rec:
        rec["irises"] = random.randint(START_IRISKI_MIN, START_IRISKI_MAX)
    rec.setdefault("bonus_last", 0)
    rec.setdefault("bonus_next", 0)
    if not isinstance(rec.get("inventory"), list):
        rec["inventory"] = []
    rec.setdefault("turnover", 0.0)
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


async def get_irises(uid: int) -> int:
    return int(get_profile_sync(uid).get("irises", 0))


async def change_irises(uid: int, delta: int, name: str = None) -> int:
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        new_val = int(p.get("irises", 0)) + int(delta)
        if new_val < 0:
            new_val = 0
        p["irises"] = new_val
        if name:
            p["name"] = name
        data[str(uid)] = p
        _save_raw(data)
        return new_val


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


# ─── УРОВНИ ─────────────────────────────────────────────────
def level_requirement(level: int) -> float:
    if level <= 0:
        return 0.0
    if level == 1:
        return 100.0
    req = 100.0
    for i in range(2, level + 1):
        req *= 1.12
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


# ─── ФОРМАТ ─────────────────────────────────────────────────
def fmt_int(n: int) -> str:
    return f"{int(n):,}".replace(",", " ")


def fmt_f(n: float) -> str:
    return str(round(n * 100) / 100).replace(".", ",")


def fmt_time(sec: int) -> str:
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def bonus_available(profile: dict) -> bool:
    return time.time() >= int(profile.get("bonus_next", 0))


def bonus_left(profile: dict) -> int:
    return max(0, int(int(profile.get("bonus_next", 0)) - time.time()))


def nft_image_url(slug: str) -> str:
    return f"https://nft.fragment.com/gift/{slug.lower()}.medium.jpg"


def nft_link(slug: str) -> str:
    return f"https://t.me/nft/{slug}"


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


# ─── МАРКЕТ ─────────────────────────────────────────────────
def _get_market() -> list:
    data = _load_raw()
    m = data.get("_market")
    return m if isinstance(m, list) else []


def _save_market(items: list):
    data = _load_raw()
    data["_market"] = items
    _save_raw(data)


def _market_add(item: dict):
    items = _get_market()
    items.append(item)
    _save_market(items)


def _market_remove_by_id(item_id: str) -> dict:
    items = _get_market()
    found = None
    new_items = []
    for it in items:
        if it.get("id") == item_id:
            found = it
        else:
            new_items.append(it)
    if found is not None:
        _save_market(new_items)
    return found


def _market_find_by_id(item_id: str):
    for it in _get_market():
        if it.get("id") == item_id:
            return it
    return None


def _market_next_id() -> str:
    return f"m{int(time.time())}_{random.randint(1000, 9999)}"


def market_text(items: list) -> str:
    if not items:
        return "🛍 <b>NFT-маркет</b>\n\nПока пусто."
    lines = ["🛍 <b>NFT-маркет</b>\n"]
    for it in items[:15]:
        lines.append(
            f"• <b>{it['name']}</b> — <b>{fmt_int(it['price'])}🍬</b>\n"
            f"  🔗 {it.get('link') or nft_link(it['slug'])}\n"
            f"  🆔 <code>{it['id']}</code>"
        )
    lines.append("\nКупить: <code>/buy &lt;id&gt;</code>")
    return "\n".join(lines)


@dp.message(Command("market"))
async def cmd_market(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    await message.answer(market_text(_get_market()))


@dp.message(Command("buy"))
async def cmd_buy(message: Message):
    args = message.text.split()
    if len(args) < 2:
        await message.answer("Использование: <code>/buy &lt;id&gt;</code>")
        return
    item_id = args[1].strip()
    it = _market_find_by_id(item_id)
    if not it:
        await message.answer("Лот не найден.")
        return
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    price = int(it.get("price", 0))
    bal = await get_irises(uid)
    if bal < price:
        await message.answer(f"Недостаточно 🍬. Нужно {fmt_int(price)}")
        return
    await change_irises(uid, -price, message.from_user.first_name)
    await add_turnover(uid, price)
    await add_nft_to_inventory(uid, {
        "name": it["name"],
        "slug": it["slug"],
        "sell": int(it.get("value", price)),
    })
    seller_id = it.get("seller_id")
    if seller_id and int(seller_id) > 0:
        await change_irises(int(seller_id), price)
    _market_remove_by_id(item_id)
    await message.answer(
        f"✅ Куплено!\n"
        f"🎁 <b>{it['name']}</b>\n"
        f"🔗 {it.get('link') or nft_link(it['slug'])}\n"
        f"💰 Цена: <b>{fmt_int(price)}🍬</b>\n"
        f"В инвентаре: /inv"
    )


@dp.message(Command("sellnft"))
async def cmd_sellnft(message: Message):
    args = message.text.split()
    if len(args) < 3:
        await message.answer("Использование: <code>/sellnft &lt;номер&gt; &lt;цена&gt;</code>")
        return
    try:
        idx = int(args[1]) - 1
        price = int(args[2])
    except Exception:
        await message.answer("Пример: <code>/sellnft 1 100</code>")
        return
    if price < 1:
        await message.answer("Цена должна быть больше 0")
        return
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    p = await get_profile(uid)
    inv = p.get("inventory", [])
    if idx < 0 or idx >= len(inv):
        await message.answer("Нет такого NFT. Проверь /inv")
        return
    item = inv[idx]
    await remove_nft_from_inventory(uid, idx)
    m_item = {
        "id": _market_next_id(),
        "name": item["name"],
        "slug": item["slug"],
        "image": nft_image_url(item["slug"]),
        "link": nft_link(item["slug"]),
        "price": price,
        "value": int(item.get("sell", price)),
        "seller_id": uid,
        "seller_name": message.from_user.first_name or "Игрок",
        "created_at": int(time.time()),
    }
    _market_add(m_item)
    await message.answer(
        f"🛍 <b>Лот выставлен!</b>\n\n"
        f"🎁 <b>{item['name']}</b>\n"
        f"🔗 {m_item['link']}\n"
        f"💰 Цена: <b>{fmt_int(price)}🍬</b>\n"
        f"🆔 <code>{m_item['id']}</code>"
    )


# ─── АДМИН-МАРКЕТ ──────────────────────────────────────────
def admin_market_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ Добавить NFT", callback_data="am_add")
    kb.button(text="📋 Список лотов", callback_data="am_list")
    kb.button(text="🧹 Очистить маркет", callback_data="am_clear")
    kb.adjust(1)
    return kb.as_markup()


def admin_market_text() -> str:
    items = _get_market()
    return (
        "🛍 <b>NFT-маркет — админ</b>\n\n"
        f"Лотов: <b>{len(items)}</b>\n\n"
        "Добавляй подарки, меняй цены, удаляй лоты."
    )


@dp.message(Command("marketadmin"))
async def cmd_marketadmin(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    await message.answer(admin_market_text(), reply_markup=admin_market_kb())


@dp.callback_query(F.data == "am_add")
async def cb_am_add(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    market_drafts[call.from_user.id] = {"mode": "wait_nft"}
    kb = InlineKeyboardBuilder()
    kb.button(text="❌ Отмена", callback_data="am_cancel")
    await call.message.edit_text(
        "🛍 <b>Добавление NFT в маркет</b>\n\n"
        "Отправь ссылку на NFT (например <code>https://t.me/nft/WitchHat-23079</code>):",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@dp.callback_query(F.data == "am_cancel")
async def cb_am_cancel(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    market_drafts.pop(call.from_user.id, None)
    await call.answer("Отменено")


@dp.callback_query(F.data == "am_list")
async def cb_am_list(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    items = _get_market()
    if not items:
        await call.answer("Маркет пуст", show_alert=True)
        return
    lines = ["📋 <b>Лоты маркета</b>\n"]
    kb = InlineKeyboardBuilder()
    for it in items[:20]:
        lines.append(
            f"• <b>{it['name']}</b> — <b>{fmt_int(it['price'])}🍬</b>\n"
            f"  🔗 {it.get('link') or nft_link(it['slug'])}\n"
            f"  🆔 <code>{it['id']}</code>"
        )
        kb.button(text=f"⚙️ {it['name']}", callback_data=f"am_edit:{it['id']}")
    kb.adjust(1)
    await call.message.edit_text("\n".join(lines), reply_markup=kb.as_markup())
    await call.answer()


@dp.callback_query(F.data.startswith("am_edit:"))
async def cb_am_edit(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    item_id = call.data.split(":")[1]
    it = _market_find_by_id(item_id)
    if not it:
        await call.answer("Лот не найден", show_alert=True)
        return
    kb = InlineKeyboardBuilder()
    kb.button(text="➕ +10%", callback_data=f"am_pct:{item_id}:10")
    kb.button(text="➖ -10%", callback_data=f"am_pct:{item_id}:-10")
    kb.button(text="✏️ Установить цену", callback_data=f"am_set:{item_id}")
    kb.button(text="✏️ ± 🍬", callback_data=f"am_delta:{item_id}")
    kb.button(text="🗑 Удалить", callback_data=f"am_del:{item_id}")
    kb.adjust(2, 1, 1, 1)
    await call.message.edit_text(
        f"⚙️ <b>{it['name']}</b>\n"
        f"🔗 {it.get('link') or nft_link(it['slug'])}\n"
        f"💰 Цена: <b>{fmt_int(it['price'])}🍬</b>\n"
        f"🆔 <code>{item_id}</code>",
        reply_markup=kb.as_markup(),
    )
    await call.answer()


@dp.callback_query(F.data.startswith("am_pct:"))
async def cb_am_pct(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    parts = call.data.split(":")
    item_id = parts[1]
    pct = int(parts[2])
    items = _get_market()
    for it in items:
        if it.get("id") == item_id:
            old = int(it.get("price", 0))
            it["price"] = max(1, int(round(old * (1 + pct / 100.0))))
            break
    _save_market(items)
    await call.answer("Цена обновлена")
    await cb_am_edit(call)


@dp.callback_query(F.data.startswith("am_set:"))
async def cb_am_set(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    item_id = call.data.split(":")[1]
    market_drafts[call.from_user.id] = {"mode": "wait_price", "edit_id": item_id}
    await call.answer()
    await call.message.answer("✏️ Введи новую цену (целое число):")


@dp.callback_query(F.data.startswith("am_delta:"))
async def cb_am_delta(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    item_id = call.data.split(":")[1]
    market_drafts[call.from_user.id] = {"mode": "wait_delta", "edit_id": item_id}
    await call.answer()
    await call.message.answer("✏️ Введи изменение: <code>+50</code> или <code>-30</code>")


@dp.callback_query(F.data.startswith("am_del:"))
async def cb_am_del(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    item_id = call.data.split(":")[1]
    it = _market_remove_by_id(item_id)
    if not it:
        await call.answer("Лот не найден", show_alert=True)
        return
    await call.answer("Удалено")


@dp.callback_query(F.data == "am_clear")
async def cb_am_clear(call: CallbackQuery):
    if call.from_user.id not in ADMIN_IDS:
        await call.answer("Только для админа", show_alert=True)
        return
    _save_market([])
    await call.answer("Маркет очищен")


@dp.message(F.text.regexp(r".*t\.me/nft/.*"))
async def msg_mkt_nft_link(message: Message):
    uid = message.from_user.id
    d = market_drafts.get(uid)
    if not d or d.get("mode") != "wait_nft":
        return
    slug, name = parse_nft_slug(message.text)
    if not slug:
        await message.answer("Неверная ссылка.")
        return
    d["slug"] = slug
    d["name"] = name
    d["link"] = nft_link(slug)
    d["mode"] = "wait_price"
    await message.answer(
        f"✅ NFT: <b>{name}</b>\n"
        f"🔗 {d['link']}\n"
        f"💰 Введи цену в 🍬:"
    )


@dp.message(F.text.regexp(r"^[+-]?\d+$"))
async def msg_market_numbers(message: Message):
    uid = message.from_user.id
    if uid not in ADMIN_IDS:
        return
    d = market_drafts.get(uid)
    if not d:
        return
    mode = d.get("mode")
    try:
        val = int(message.text)
    except Exception:
        return

    if mode == "wait_price" and "slug" in d:
        price = max(1, val)
        item = {
            "id": _market_next_id(),
            "name": d.get("name") or "NFT",
            "slug": d["slug"],
            "image": nft_image_url(d["slug"]),
            "link": d.get("link") or nft_link(d["slug"]),
            "price": price,
            "value": price,
            "seller_id": None,
            "seller_name": "Магазин",
            "created_at": int(time.time()),
        }
        _market_add(item)
        market_drafts.pop(uid, None)
        await message.answer(
            f"✅ Лот добавлен!\n"
            f"🎁 <b>{item['name']}</b>\n"
            f"🔗 {item['link']}\n"
            f"💰 {fmt_int(price)}🍬"
        )
        return

    if mode == "wait_price" and "edit_id" in d:
        item_id = d["edit_id"]
        items = _get_market()
        for it in items:
            if it.get("id") == item_id:
                it["price"] = max(1, val)
                break
        _save_market(items)
        market_drafts.pop(uid, None)
        await message.answer(f"✅ Цена обновлена: {fmt_int(max(1, val))}🍬")
        return

    if mode == "wait_delta" and "edit_id" in d:
        item_id = d["edit_id"]
        items = _get_market()
        for it in items:
            if it.get("id") == item_id:
                it["price"] = max(1, int(it.get("price", 0)) + val)
                break
        _save_market(items)
        market_drafts.pop(uid, None)
        await message.answer("✅ Цена обновлена")
        return


@dp.message(F.text.regexp(r"^[+-]?\d+$"))
async def msg_sell_price(message: Message):
    uid = message.from_user.id
    d = market_drafts.get(uid)
    if not d or d.get("mode") != "sell_price":
        return
    try:
        price = int(message.text)
    except Exception:
        return
    if price < 1:
        await message.answer("Минимум 1🍬")
        return
    idx = int(d.get("idx", -1))
    p = await get_profile(uid)
    inv = p.get("inventory", [])
    if idx < 0 or idx >= len(inv):
        market_drafts.pop(uid, None)
        await message.answer("NFT не найден.")
        return
    item = inv[idx]
    await remove_nft_from_inventory(uid, idx)
    m_item = {
        "id": _market_next_id(),
        "name": item["name"],
        "slug": item["slug"],
        "image": nft_image_url(item["slug"]),
        "link": nft_link(item["slug"]),
        "price": price,
        "value": int(item.get("sell", price)),
        "seller_id": uid,
        "seller_name": message.from_user.first_name or "Игрок",
        "created_at": int(time.time()),
    }
    _market_add(m_item)
    market_drafts.pop(uid, None)
    await message.answer(
        f"🛍 <b>Лот выставлен!</b>\n"
        f"🎁 <b>{item['name']}</b>\n"
        f"🔗 {m_item['link']}\n"
        f"💰 {fmt_int(price)}🍬"
    )


# ─── ИНВЕНТАРЬ ──────────────────────────────────────────────
@dp.message(Command("inv"))
async def cmd_inv(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    p = await get_profile(uid)
    inv = p.get("inventory", [])
    if not inv:
        await message.answer("🎒 Инвентарь пуст.")
        return
    lines = ["🎒 <b>Инвентарь</b>\n"]
    for i, item in enumerate(inv[:15]):
        lines.append(
            f"{i+1}. <b>{item['name']}</b> — {fmt_int(item['sell'])}🍬\n"
            f"   🔗 {nft_link(item['slug'])}"
        )
    lines.append("\nВыставить: <code>/sellnft &lt;номер&gt; &lt;цена&gt;</code>")
    await message.answer("\n".join(lines))


# ─── КОМАНДЫ ────────────────────────────────────────────────
@dp.message(CommandStart())
async def cmd_start(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    p = await get_profile(uid)
    lines = [
        "🍬 <b>Iriski</b>",
        "━━━━━━━━━━━━━━",
        f"👤 <b>{p.get('name')}</b>",
        f"🍬 Баланс: <b>{fmt_int(p.get('irises', 0))}</b>",
        f"📈 Оборот: <b>{fmt_f(p.get('turnover', 0))}🍬</b>",
        f"🎒 NFT: <b>{len(p.get('inventory', []))}</b>",
    ]
    if bonus_available(p):
        lines.append("🎁 Бонус доступен — /bonus")
    else:
        lines.append(f"⏳ Бонус через {fmt_time(bonus_left(p))}")
    lines.append("")
    lines.append("/bonus — забрать ириски (каждые 2 мин)")
    lines.append("/market — NFT-маркет")
    lines.append("/inv — инвентарь")
    lines.append("/top — таблица лидеров")
    lines.append("/help — помощь")
    await message.answer("\n".join(lines))


@dp.message(Command("bonus"))
async def cmd_bonus(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок")
    p = await get_profile(uid)
    if not bonus_available(p):
        await message.answer(
            f"🍬 Фарм ещё не готов.\nОсталось: <b>{fmt_time(bonus_left(p))}</b>\n"
            f"🍬 Баланс: <b>{fmt_int(p.get('irises', 0))}</b>"
        )
        return
    amount = random.randint(BONUS_MIN_AMOUNT, BONUS_MAX_AMOUNT)
    next_delay = random.randint(BONUS_MIN_SEC, BONUS_MAX_SEC)
    p["bonus_last"] = time.time()
    p["bonus_next"] = time.time() + next_delay
    p["irises"] = int(p.get("irises", 0)) + amount
    await set_profile(uid, p)
    await message.answer(
        f"🍬 <b>Ириски собраны!</b>\n\n"
        f"+{amount}🍬\n"
        f"🍬 Баланс: <b>{fmt_int(p['irises'])}</b>\n"
        f"Следующий фарм через <b>{fmt_time(next_delay)}</b>"
    )


@dp.message(Command("top"))
async def cmd_top(message: Message):
    await register_user(message.from_user.id, message.from_user.first_name or "Игрок")
    data = _load_raw()
    irises = []
    turnovers = []
    for k, v in data.items():
        if isinstance(v, dict) and not k.startswith("_") and "irises" in v:
            name = v.get("name", "Игрок")
            irises.append((name, int(v.get("irises", 0))))
            turnovers.append((name, float(v.get("turnover", 0.0))))
    if not irises:
        await message.answer("🏆 Пока пусто")
        return
    irises.sort(key=lambda x: x[1], reverse=True)
    turnovers.sort(key=lambda x: x[1], reverse=True)

    def render(raw, mode):
        medals = ["🥇", "🥈", "🥉"]
        lines = []
        for i, (name, val) in enumerate(raw[:10], start=1):
            place = medals[i - 1] if i <= 3 else f"{i}."
            short = (name or "Игрок")[:16]
            if mode == "irises":
                lines.append(f"{place} <b>{short}</b> — <b>{fmt_int(val)}🍬</b>")
            else:
                lines.append(f"{place} <b>{short}</b> — <b>{fmt_f(val)}🍬</b>")
        return "<blockquote>" + "\n".join(lines) + "</blockquote>"

    await message.answer(
        f"🏆 <b>Таблица лидеров</b>\n\n"
        f"🍬 <b>По ирискам</b>\n{render(irises, 'irises')}\n\n"
        f"📈 <b>По обороту</b>\n{render(turnovers, 'turnover')}"
    )


@dp.message(Command("help"))
async def cmd_help(message: Message):
    text = (
        "<b>Команды:</b>\n"
        "/start — профиль\n"
        "/bonus — собрать ириски (каждые 2 мин)\n"
        "/market — NFT-маркет\n"
        "/buy &lt;id&gt; — купить лот\n"
        "/sellnft &lt;номер&gt; &lt;цена&gt; — выставить NFT\n"
        "/inv — инвентарь\n"
        "/top — таблица лидеров\n"
        "/help — помощь"
    )
    if message.from_user.id in ADMIN_IDS:
        text += "\n\n<b>Админ:</b>\n/marketadmin — управление NFT-маркетом"
    await message.answer(text)


# ─── СТАРТ / ЗАПУСК ────────────────────────────────────────
async def on_startup():
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="Играть", web_app=WebAppInfo(url=WEBAPP_URL))
    )
    await bot.set_my_commands([
        BotCommand(command="start", description="Профиль"),
        BotCommand(command="bonus", description="Собрать ириски"),
        BotCommand(command="market", description="NFT-маркет"),
        BotCommand(command="sellnft", description="Выставить NFT"),
        BotCommand(command="inv", description="Инвентарь"),
        BotCommand(command="top", description="Таблица лидеров"),
        BotCommand(command="help", description="Помощь"),
        BotCommand(command="marketadmin", description="NFT-маркет (админ)"),
    ])


async def main():
    await git_pull_data()
    await on_startup()
    sync_task = asyncio.create_task(periodic_git_sync())
    print("Бот запущен")
    try:
        await asyncio.wait_for(dp.start_polling(bot), timeout=340 * 60)
    except asyncio.TimeoutError:
        print("Завершаем по таймеру")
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
