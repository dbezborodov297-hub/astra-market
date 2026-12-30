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
BOT_TOKEN = "9170337350:AAH8zHqJZFmhOxMDr_s9r39__uebtfDrWjA"
# ⬆⬆⬆ ВСТАВЬ СВОЙ ТОКЕН ⬆⬆⬆

ADMIN_IDS = {8907438590}

WEBAPP_URL = "https://dbezborodov297-hub.github.io/astra-market/"

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

DATA_FILE = "data.json"
LEADERBOARD_FILE = "leaderboard.json"

BONUS_MIN_SEC = 2 * 60
BONUS_MAX_SEC = 2 * 60
BONUS_MIN_AMOUNT = 5
BONUS_MAX_AMOUNT = 15
START_IRISKI_MIN = 30
START_IRISKI_MAX = 60

_data_lock = asyncio.Lock()
_dirty = False

_duels = {}
_invites = {}
_fights = {}
_fight_locks = {}

# ─── АКТИВНОСТИ ────────────────────────────────────────────
DAILY_BONUS_MIN = 10
DAILY_BONUS_MAX = 25
DAILY_BONUS_COOLDOWN = 24 * 60 * 60

WHEEL_COOLDOWN = 6 * 60 * 60
WHEEL_PRIZES = [0, 5, 10, 15, 20, 25, 30, 40, 50]

GUESS_MIN_STAKE = 5
GUESS_MAX_STAKE = 50

ROULETTE_COOLDOWN = 60
ROULETTE_MIN_STAKE = 5
ROULETTE_MAX_STAKE = 200

DICE_MIN_STAKE = 5
DICE_MAX_STAKE = 200

COIN_MIN_STAKE = 5
COIN_MAX_STAKE = 200

SLOTS_MIN_STAKE = 5
SLOTS_MAX_STAKE = 200

MINES_MIN_STAKE = 5
MINES_MAX_STAKE = 200
MINES_MINES = 2
MINES_SIZE = 3

BASKET_MIN_STAKE = 5
BASKET_MAX_STAKE = 200

DUEL_MIN_STAKE = 5
DUEL_MAX_STAKE = 1000
DUEL_TIMEOUT = 15 * 60
DUEL_GAMES = {"dice": "Кубик", "battle": "Битва", "checkers": "Шашки"}

_guess_state = {}
_star_duels = {}
_star_invites = {}
_roulette_last = {}
_mines_state = {}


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
    users = data.get("_users") or {}
    rows = []
    for k, v in data.items():
        if isinstance(v, dict) and not k.startswith("_") and "irises" in v:
            try:
                uid_int = int(k)
            except Exception:
                uid_int = None
            u = users.get(k) or {}
            rows.append({
                "id": uid_int,
                "name": v.get("name", "Игрок"),
                "username": u.get("username") or "",
                "irises": int(v.get("irises", 0)),
                "turnover": round(float(v.get("turnover", 0)), 2),
                "wins": int(v.get("wins", 0)),
                "losses": int(v.get("losses", 0)),
                "atk": int(v.get("atk", 0)),
                "def": int(v.get("def", 0)),
                "hp": int(v.get("hp", 0)),
                "crit": int(v.get("crit", 0)),
                "dodge": int(v.get("dodge", 0)),
                "level": level_from_turnover(float(v.get("turnover", 0))),
                "deco": v.get("deco", "none"),
                "frame": v.get("frame", "none"),
            })
    rows.sort(key=lambda x: x["irises"], reverse=True)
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


async def sync_now():
    try:
        await git_commit_data(force=False)
    except Exception as e:
        print("sync_now error:", e)


async def periodic_git_sync():
    while True:
        await asyncio.sleep(15)
        try:
            await git_pull_data()
            await git_commit_data(force=False)
        except Exception as e:
            print("periodic_git_sync error:", e)


# ─── ПРОФИЛЬ ────────────────────────────────────────────────
def _default_profile(name: str = "Игрок") -> dict:
    return {
        "name": name,
        "irises": random.randint(START_IRISKI_MIN, START_IRISKI_MAX),
        "bonus_last": 0,
        "bonus_next": 0,
        "turnover": 0.0,
        "hp": 0,
        "atk": 0,
        "def": 0,
        "crit": 0,
        "dodge": 0,
        "wins": 0,
        "losses": 0,
        "deco": "none",
        "frame": "none",
    }


def _clean_profile(rec: dict) -> dict:
    if not isinstance(rec, dict):
        rec = _default_profile()
    rec.setdefault("name", "Игрок")
    if "irises" not in rec:
        rec["irises"] = random.randint(START_IRISKI_MIN, START_IRISKI_MAX)
    rec.setdefault("bonus_last", 0)
    rec.setdefault("bonus_next", 0)
    rec.setdefault("turnover", 0.0)
    rec.setdefault("hp", 0)
    rec.setdefault("atk", 0)
    rec.setdefault("def", 0)
    rec.setdefault("crit", 0)
    rec.setdefault("dodge", 0)
    rec.setdefault("wins", 0)
    rec.setdefault("losses", 0)
    rec.setdefault("deco", "none")
    rec.setdefault("frame", "none")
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


async def register_user(user_id: int, name: str, username: str = None):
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
        prev = users.get(key) if isinstance(users.get(key), dict) else {}
        users[key] = {
            "name": name or p.get("name", "Игрок"),
            "username": (username if username is not None else prev.get("username", "")) or "",
        }
        data["_users"] = users
        _save_raw(data)


# ─── УРОВНИ / ФОРМАТ ───────────────────────────────────────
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


def fmt_int(n) -> str:
    return f"{int(n):,}".replace(",", " ")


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


# ─── БОЕВЫЕ ХАРАКТЕРИСТИКИ ─────────────────────────────────
def calc_hp(p: dict) -> int:
    return 100 + int(p.get("hp", 0)) * 10


def calc_atk(p: dict) -> int:
    return 10 + int(p.get("atk", 0)) * 3


def calc_def(p: dict) -> int:
    return int(p.get("def", 0)) * 2


def calc_crit(p: dict) -> float:
    return min(0.75, 0.05 + int(p.get("crit", 0)) * 0.02)


def calc_dodge(p: dict) -> float:
    return min(0.60, 0.03 + int(p.get("dodge", 0)) * 0.015)


# ─── МАГАЗИН ───────────────────────────────────────────────
SHOP_MAX_LEVEL = 70
SHOP_PRICE_CAP = 500_000_000

SHOP_ITEMS = {
    "hp":    {"name": "Здоровье",   "base": 50,  "max": SHOP_MAX_LEVEL},
    "atk":   {"name": "Атака",      "base": 60,  "max": SHOP_MAX_LEVEL},
    "def":   {"name": "Защита",     "base": 55,  "max": SHOP_MAX_LEVEL},
    "crit":  {"name": "Крит",       "base": 80,  "max": SHOP_MAX_LEVEL},
    "dodge": {"name": "Уклонение",  "base": 90,  "max": SHOP_MAX_LEVEL},
}


def shop_price(skill: str, current_level: int) -> int:
    base = SHOP_ITEMS[skill]["base"]
    price = int(base * (1.35 ** current_level))
    return min(price, SHOP_PRICE_CAP)


def shop_kb(profile: dict):
    kb = InlineKeyboardBuilder()
    for skill, meta in SHOP_ITEMS.items():
        lvl = int(profile.get(skill, 0))
        if lvl >= meta["max"]:
            kb.button(text=f"{meta['name']} · MAX", callback_data="shop_noop")
        else:
            price = shop_price(skill, lvl)
            kb.button(
                text=f"{meta['name']} ({lvl}/{meta['max']}) — {fmt_int(price)}",
                callback_data=f"shop_buy:{skill}",
            )
    kb.adjust(1)
    return kb.as_markup()


def shop_text(profile: dict) -> str:
    lines = [
        "<b>Магазин прокачки</b>\n",
        f"Баланс: <b>{fmt_int(profile.get('irises', 0))}</b>\n",
        f"HP: <b>{calc_hp(profile)}</b>  (ур. {profile.get('hp', 0)}/{SHOP_ITEMS['hp']['max']})",
        f"Атака: <b>{calc_atk(profile)}</b>  (ур. {profile.get('atk', 0)}/{SHOP_ITEMS['atk']['max']})",
        f"Защита: <b>{calc_def(profile)}</b>  (ур. {profile.get('def', 0)}/{SHOP_ITEMS['def']['max']})",
        f"Крит: <b>{int(calc_crit(profile)*100)}%</b>  (ур. {profile.get('crit', 0)}/{SHOP_ITEMS['crit']['max']})",
        f"Уклонение: <b>{int(calc_dodge(profile)*100)}%</b>  (ур. {profile.get('dodge', 0)}/{SHOP_ITEMS['dodge']['max']})",
        "",
        "Выбери навык для прокачки:",
    ]
    return "\n".join(lines)


@dp.message(Command("shop"))
async def cmd_shop(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    p = await get_profile(uid)
    await message.answer(shop_text(p), reply_markup=shop_kb(p))


@dp.callback_query(F.data.startswith("shop_buy:"))
async def cb_shop_buy(call: CallbackQuery):
    uid = call.from_user.id
    skill = call.data.split(":")[1]
    if skill not in SHOP_ITEMS:
        await call.answer("Нет такого навыка", show_alert=True)
        return
    meta = SHOP_ITEMS[skill]

    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        lvl = int(p.get(skill, 0))
        if lvl >= meta["max"]:
            await call.answer("Уже максимум", show_alert=True)
            return
        price = shop_price(skill, lvl)
        if int(p.get("irises", 0)) < price:
            await call.answer(f"Недостаточно. Нужно {fmt_int(price)}", show_alert=True)
            return
        p["irises"] = int(p.get("irises", 0)) - price
        p[skill] = lvl + 1
        data[str(uid)] = p
        _save_raw(data)

    await call.answer(f"{meta['name']} → ур. {lvl + 1}")
    try:
        await call.message.edit_text(shop_text(p), reply_markup=shop_kb(p))
    except Exception:
        pass
    await sync_now()


@dp.callback_query(F.data == "shop_noop")
async def cb_shop_noop(call: CallbackQuery):
    await call.answer("Максимальный уровень")


# ─── ДУЭЛИ ────────────────────────────────────────────────
def _duel_id() -> str:
    return f"d{int(time.time())}_{random.randint(1000, 9999)}"


def duel_stake(p1: dict, p2: dict) -> int:
    m = min(int(p1.get("irises", 0)), int(p2.get("irises", 0)))
    stake = int(m * 0.1)
    return max(5, min(100, stake))


def duel_intro_kb(duel_id: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="Принять", callback_data=f"duel_accept:{duel_id}")
    kb.button(text="Отказаться", callback_data=f"duel_decline:{duel_id}")
    kb.adjust(2)
    return kb.as_markup()


def fight_kb(duel_id: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="Атака", callback_data=f"fight_atk:{duel_id}")
    kb.button(text="Защита", callback_data=f"fight_def:{duel_id}")
    kb.adjust(2)
    return kb.as_markup()


def fight_text(d: dict, last_text: str = "") -> str:
    n1 = d.get("n1", "Игрок")
    n2 = d.get("n2", "Игрок")
    lines = [f"<b>Дуэль</b> (ставка {fmt_int(d['stake'])})"]
    if last_text:
        lines.append("")
        lines.append(last_text)
    lines.append("")
    lines.append(f"{n1}: <b>{d['hp1']}</b>")
    lines.append(f"{n2}: <b>{d['hp2']}</b>")
    lines.append("")
    turn_name = n1 if d["turn"] == d["p1"] else n2
    lines.append(f"Ход: <b>{turn_name}</b>")
    return "\n".join(lines)


async def _safe_clear_kb(msg: Message):
    try:
        await msg.edit_reply_markup(reply_markup=None)
    except Exception:
        pass


@dp.message(Command("duel"))
async def cmd_duel(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    args = message.text.split()
    target_id = None
    if message.reply_to_message and message.reply_to_message.from_user:
        target_id = message.reply_to_message.from_user.id
    elif len(args) >= 2:
        try:
            target_id = int(args[1])
        except Exception:
            await message.answer("Неверный ID.")
            return
    else:
        await message.answer(
            "<b>Дуэль</b>\n\n"
            "Использование: <code>/duel &lt;id игрока&gt;</code>\n"
            "Или ответь на его сообщение: <code>/duel</code>\n\n"
            f"Твой ID: <code>{uid}</code>"
        )
        return

    if target_id == uid:
        await message.answer("Нельзя вызвать самого себя.")
        return
    if target_id in _invites:
        await message.answer("У этого игрока уже есть активное приглашение.")
        return

    target_p = await get_profile(target_id)
    if not target_p.get("name"):
        await message.answer("Игрок не найден (он ещё не запускал бота).")
        return

    p = await get_profile(uid)
    stake = duel_stake(p, target_p)
    if int(p.get("irises", 0)) < stake:
        await message.answer(f"Нужно минимум {fmt_int(stake)} для ставки.")
        return
    if int(target_p.get("irises", 0)) < stake:
        await message.answer(f"У соперника меньше {fmt_int(stake)} — ставка невозможна.")
        return

    duel_id = _duel_id()
    _duels[duel_id] = {
        "id": duel_id,
        "p1": uid, "p2": target_id,
        "n1": p.get("name", "Игрок"),
        "n2": target_p.get("name", "Игрок"),
        "stake": stake,
        "created": time.time(),
        "status": "pending",
        "hp1": calc_hp(p), "hp2": calc_hp(target_p),
        "turn": uid,
        "p1_msg": None,
        "p2_msg": None,
        "stake_locked": False,
    }
    _invites[target_id] = (uid, duel_id, stake)

    await message.answer(
        "<b>Вызов отправлен</b>\n\n"
        f"Соперник: <b>{target_p.get('name')}</b> (ID <code>{target_id}</code>)\n"
        f"Ставка: <b>{fmt_int(stake)}</b>\n"
        f"Твой HP: <b>{calc_hp(p)}</b>\n"
        f"Его HP: <b>{calc_hp(target_p)}</b>\n\n"
        "Ждём ответа…"
    )

    try:
        await bot.send_message(
            target_id,
            "<b>Вас вызывают на дуэль</b>\n\n"
            f"Соперник: <b>{p.get('name')}</b> (ID <code>{uid}</code>)\n"
            f"Ставка: <b>{fmt_int(stake)}</b>\n"
            f"Твой HP: <b>{calc_hp(target_p)}</b>\n"
            f"Его HP: <b>{calc_hp(p)}</b>\n\n"
            "Принять вызов?",
            reply_markup=duel_intro_kb(duel_id),
        )
    except Exception:
        await message.answer("Не удалось отправить вызов.")
        _duels.pop(duel_id, None)
        _invites.pop(target_id, None)


@dp.callback_query(F.data.startswith("duel_decline:"))
async def cb_duel_decline(call: CallbackQuery):
    duel_id = call.data.split(":")[1]
    d = _duels.pop(duel_id, None)
    if d:
        _invites.pop(d["p2"], None)
    await _safe_clear_kb(call.message)
    await call.message.edit_text("Вызов отклонён.")
    await call.answer("Отклонено")


@dp.callback_query(F.data.startswith("duel_accept:"))
async def cb_duel_accept(call: CallbackQuery):
    duel_id = call.data.split(":")[1]
    d = _duels.get(duel_id)
    if not d or d["status"] != "pending":
        await call.answer("Дуэль уже недоступна", show_alert=True)
        return
    if call.from_user.id != d["p2"]:
        await call.answer("Это не твой вызов", show_alert=True)
        return

    p1 = await get_profile(d["p1"])
    p2 = await get_profile(d["p2"])
    stake = int(d["stake"])
    if int(p1.get("irises", 0)) < stake or int(p2.get("irises", 0)) < stake:
        _duels.pop(duel_id, None)
        _invites.pop(d["p2"], None)
        await _safe_clear_kb(call.message)
        await call.message.edit_text("Дуэль отменена: у кого-то не хватило ирисок.")
        await call.answer("Отменено", show_alert=True)
        return

    # замораживаем ставку у обоих
    async with _data_lock:
        data = _load_raw()
        p1d = _clean_profile(data.get(str(d["p1"])))
        p2d = _clean_profile(data.get(str(d["p2"])))
        p1d["irises"] = max(0, int(p1d.get("irises", 0)) - stake)
        p2d["irises"] = max(0, int(p2d.get("irises", 0)) - stake)
        data[str(d["p1"])] = p1d
        data[str(d["p2"])] = p2d
        _save_raw(data)

    d["status"] = "fight"
    d["stake_locked"] = True
    _invites.pop(d["p2"], None)
    _fights[duel_id] = d
    _fight_locks[duel_id] = asyncio.Lock()
    d["turn"] = d["p1"]

    await _safe_clear_kb(call.message)
    await call.message.edit_text(fight_text(d) + "\n\nДуэль началась!")
    await call.answer("Дуэль началась!")

    try:
        d["p1_msg"] = await bot.send_message(
            d["p1"],
            fight_text(d),
            reply_markup=fight_kb(duel_id),
        )
    except Exception:
        pass
    try:
        d["p2_msg"] = await bot.send_message(
            d["p2"],
            fight_text(d),
        )
    except Exception:
        pass


@dp.callback_query(F.data.startswith("fight_atk:"))
async def cb_fight_atk(call: CallbackQuery):
    await _handle_fight_action(call, "atk")


@dp.callback_query(F.data.startswith("fight_def:"))
async def cb_fight_def(call: CallbackQuery):
    await _handle_fight_action(call, "def")


async def _handle_fight_action(call: CallbackQuery, action: str):
    duel_id = call.data.split(":")[1]
    d = _fights.get(duel_id)
    if not d:
        await call.answer("Бой уже завершён", show_alert=True)
        await _safe_clear_kb(call.message)
        return
    if call.from_user.id != d["turn"]:
        await call.answer("Сейчас не твой ход", show_alert=True)
        return

    lock = _fight_locks.get(duel_id)
    if lock is None:
        lock = asyncio.Lock()
        _fight_locks[duel_id] = lock

    if lock.locked():
        await call.answer("Ход уже обрабатывается…", show_alert=False)
        return

    async with lock:
        d = _fights.get(duel_id)
        if not d or call.from_user.id != d["turn"]:
            await call.answer("Сейчас не твой ход", show_alert=False)
            return

        attacker_id = d["turn"]
        defender_id = d["p2"] if attacker_id == d["p1"] else d["p1"]
        attacker = await get_profile(attacker_id)
        defender = await get_profile(defender_id)

        atk_key = "hp1" if attacker_id == d["p1"] else "hp2"
        def_key = "hp1" if defender_id == d["p1"] else "hp2"

        if random.random() < calc_dodge(defender):
            text = f"{defender.get('name')} уклонился!"
        else:
            base = calc_atk(attacker)
            dmg = base - calc_def(defender)
            dmg = max(1, dmg)
            if action == "def":
                dmg = max(1, dmg // 2)
            crit = random.random() < calc_crit(attacker)
            if crit:
                dmg *= 2
            d[def_key] = max(0, d[def_key] - dmg)
            text = f"{attacker.get('name')} наносит {dmg} урона"
            if crit:
                text += " (крит!)"

        await _safe_clear_kb(call.message)

        if d[def_key] <= 0:
            final = fight_text(d, text)
            await _edit_fight_msgs(d, final)
            await call.answer()
            await _finish_duel(d, winner=attacker_id)
            return

        d["turn"] = defender_id
        new_text = fight_text(d, text)
        await _edit_fight_msgs(d, new_text)
        await call.answer()


async def _edit_fight_msgs(d: dict, text: str):
    turn = d["turn"]
    p1_msg = d.get("p1_msg")
    p2_msg = d.get("p2_msg")

    if p1_msg:
        try:
            kb = fight_kb(d["id"]) if turn == d["p1"] else None
            await p1_msg.edit_text(text, reply_markup=kb)
        except Exception:
            pass
    if p2_msg:
        try:
            kb = fight_kb(d["id"]) if turn == d["p2"] else None
            await p2_msg.edit_text(text, reply_markup=kb)
        except Exception:
            pass


async def _finish_duel(d: dict, winner: int):
    _fights.pop(d["id"], None)
    _duels.pop(d["id"], None)
    _fight_locks.pop(d["id"], None)

    loser = d["p2"] if winner == d["p1"] else d["p1"]
    stake = int(d["stake"])

    # ставка уже списана у обоих при старте
    # победитель получает +2×ставку (свою обратно + ставку соперника)
    async with _data_lock:
        data = _load_raw()
        wp = _clean_profile(data.get(str(winner)))
        lp = _clean_profile(data.get(str(loser)))
        wp["irises"] = int(wp.get("irises", 0)) + stake * 2
        wp["wins"] = int(wp.get("wins", 0)) + 1
        lp["losses"] = int(lp.get("losses", 0)) + 1
        wp["turnover"] = round(float(wp.get("turnover", 0)) + stake * 0.5, 2)
        data[str(winner)] = wp
        data[str(loser)] = lp
        _save_raw(data)

    w_name = wp.get("name", "Игрок")
    l_name = lp.get("name", "Игрок")

    for key, msg_key in (("p1", "p1_msg"), ("p2", "p2_msg")):
        msg = d.get(msg_key)
        if not msg:
            continue
        uid = d[key]
        if uid == winner:
            final = (
                f"<b>Победа!</b>\n\n"
                f"Ты победил {l_name} и забрал {fmt_int(stake)}.\n"
                f"Баланс: <b>{fmt_int(wp.get('irises', 0))}</b>"
            )
        else:
            final = (
                f"<b>Поражение…</b>\n\n"
                f"Ты проиграл {w_name} и потерял {fmt_int(stake)}.\n"
                f"Баланс: <b>{fmt_int(lp.get('irises', 0))}</b>"
            )
        try:
            await msg.edit_text(final, reply_markup=None)
        except Exception:
            pass

    await sync_now()


# ─── СТАРЫЕ КОМАНДЫ ────────────────────────────────────────
@dp.message(CommandStart())
async def cmd_start(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    p = await get_profile(uid)

    parts = message.text.split(maxsplit=1)
    payload = parts[1].strip() if len(parts) > 1 else ""
    if payload == "shop":
        await message.answer(shop_text(p), reply_markup=shop_kb(p))
        return
    if payload == "duel":
        await message.answer(
            "<b>Дуэль</b>\n\n"
            "Чтобы вызвать игрока:\n"
            "• <code>/duel &lt;ID&gt;</code> — по ID\n"
            "• или ответь на его сообщение: <code>/duel</code>\n\n"
            f"Свой ID: <code>{uid}</code>"
        )
        return

    lines = [
        "<b>Iriski</b>",
        "━━━━━━━━━━━━━━",
        f"<b>{p.get('name')}</b>  ·  ID <code>{uid}</code>",
        f"Баланс: <b>{fmt_int(p.get('irises', 0))}</b>",
        f"HP: <b>{calc_hp(p)}</b>  ·  Атака: <b>{calc_atk(p)}</b>  ·  Защита: <b>{calc_def(p)}</b>",
        f"Побед: <b>{p.get('wins', 0)}</b>  ·  Поражений: <b>{p.get('losses', 0)}</b>",
    ]
    if bonus_available(p):
        lines.append("Бонус доступен — /bonus")
    else:
        lines.append(f"Бонус через {fmt_time(bonus_left(p))}")
    lines.append("")
    lines.append("/bonus — забрать ириски")
    lines.append("/shop — магазин прокачки")
    lines.append("/duel — вызвать на дуэль")
    lines.append("/top — таблица лидеров")
    lines.append("/help — помощь")
    await message.answer("\n".join(lines))


@dp.message(Command("bonus"))
async def cmd_bonus(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        if time.time() < int(p.get("bonus_next", 0)):
            left = int(int(p.get("bonus_next", 0)) - time.time())
            await message.answer(
                f"Фарм ещё не готов.\nОсталось: <b>{fmt_time(left)}</b>\n"
                f"Баланс: <b>{fmt_int(p.get('irises', 0))}</b>"
            )
            return
        amount = random.randint(BONUS_MIN_AMOUNT, BONUS_MAX_AMOUNT)
        next_delay = random.randint(BONUS_MIN_SEC, BONUS_MAX_SEC)
        p["bonus_last"] = time.time()
        p["bonus_next"] = time.time() + next_delay
        p["irises"] = int(p.get("irises", 0)) + amount
        data[str(uid)] = p
        _save_raw(data)
    await message.answer(
        f"<b>Ириски собраны!</b>\n\n"
        f"+{amount}\n"
        f"Баланс: <b>{fmt_int(p['irises'])}</b>\n"
        f"Следующий фарм через <b>{fmt_time(next_delay)}</b>"
    )
    await sync_now()


@dp.message(Command("daily"))
async def cmd_daily(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        now = time.time()
        last = float(p.get("daily_last", 0))
        if now < last + DAILY_BONUS_COOLDOWN:
            left = int(last + DAILY_BONUS_COOLDOWN - now)
            await message.answer(
                f"Ежедневный бонус уже получен.\nСледующий через <b>{fmt_time(left)}</b>.\n"
                f"Баланс: <b>{fmt_int(p.get('irises', 0))}</b>"
            )
            return
        amount = random.randint(DAILY_BONUS_MIN, DAILY_BONUS_MAX)
        p["daily_last"] = now
        p["irises"] = int(p.get("irises", 0)) + amount
        data[str(uid)] = p
        _save_raw(data)
    await message.answer(
        f"<b>Ежедневный бонус!</b>\n\n+{amount} ирисок\n"
        f"Баланс: <b>{fmt_int(p['irises'])}</b>\nСледующий через <b>24 часа</b>"
    )
    await sync_now()


@dp.message(Command("wheel"))
async def cmd_wheel(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    data = _load_raw()
    p = _clean_profile(data.get(str(uid)))
    now = time.time()
    last = float(p.get("wheel_last", 0))
    if now < last + WHEEL_COOLDOWN:
        left = int(last + WHEEL_COOLDOWN - now)
        await message.answer(f"Колесо уже крутилось.\nСледующее через <b>{fmt_time(left)}</b>.")
        return
    prize = random.choice(WHEEL_PRIZES)
    async with _data_lock:
        data = _load_raw()
        p = _clean_profile(data.get(str(uid)))
        p["wheel_last"] = now
        p["irises"] = int(p.get("irises", 0)) + prize
        data[str(uid)] = p
        _save_raw(data)
    if prize > 0:
        text = (f"<b>Колесо фортуны</b>\n\n+{prize} ирисок\n"
                f"Баланс: <b>{fmt_int(p['irises'])}</b>\nСледующее через <b>6 часов</b>")
    else:
        text = (f"<b>Колесо фортуны</b>\n\nПусто.\n"
                f"Баланс: <b>{fmt_int(p['irises'])}</b>\nСледующее через <b>6 часов</b>")
    await message.answer(text)
    await sync_now()


@dp.message(Command("guess"))
async def cmd_guess(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(
            "<b>Угадай число</b>\n\n"
            "Использование: <code>/guess &lt;ставка&gt;</code>\n"
            f"Ставка от {GUESS_MIN_STAKE} до {GUESS_MAX_STAKE}\n"
            "Число от 1 до 10. Угадал — ×2."
        )
        return
    try:
        stake = int(args[1].strip())
    except Exception:
        await message.answer("Ставка должна быть числом.")
        return
    if stake < GUESS_MIN_STAKE or stake > GUESS_MAX_STAKE:
        await message.answer(f"Ставка от {GUESS_MIN_STAKE} до {GUESS_MAX_STAKE}.")
        return
    p = await get_profile(uid)
    if int(p.get("irises", 0)) < stake:
        await message.answer(f"Недостаточно ирисок. Баланс: <b>{fmt_int(p.get('irises', 0))}</b>")
        return
    number = random.randint(1, 10)
    _guess_state[uid] = {"number": number, "stake": stake}
    kb = InlineKeyboardBuilder()
    for n in range(1, 11):
        kb.button(text=str(n), callback_data=f"guess_pick:{uid}:{n}")
    kb.adjust(5)
    await message.answer(
        f"<b>Угадай число</b>\n\nСтавка: <b>{fmt_int(stake)}</b> ирисок\nВыбирай:",
        reply_markup=kb.as_markup(),
    )


@dp.callback_query(F.data.startswith("guess_pick:"))
async def cb_guess_pick(call: CallbackQuery):
    parts = call.data.split(":")
    owner_uid = int(parts[1])
    pick = int(parts[2])
    uid = call.from_user.id
    if uid != owner_uid:
        await call.answer("Это чужая игра", show_alert=True)
        return
    state = _guess_state.get(uid)
    if not state:
        await call.answer("Игра уже завершена", show_alert=True)
        return
    number = state["number"]
    stake = state["stake"]
    _guess_state.pop(uid, None)
    if pick == number:
        await change_irises(uid, stake)
        await call.message.edit_text(
            f"<b>Угадал!</b>\n\nЧисло: <b>{number}</b>\nВыигрыш: <b>+{fmt_int(stake)}</b> ирисок"
        )
    else:
        await change_irises(uid, -stake)
        await call.message.edit_text(
            f"<b>Не угадал</b>\n\nЧисло: <b>{number}</b>\nПроигрыш: <b>−{fmt_int(stake)}</b> ирисок"
        )
    await call.answer()
    await sync_now()


@dp.message(Command("roulette"))
async def cmd_roulette(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(
            "<b>Рулетка</b>\n\n"
            "Использование: <code>/roulette &lt;ставка&gt;</code>\n"
            f"Ставка от {ROULETTE_MIN_STAKE} до {ROULETTE_MAX_STAKE}\n"
            "Красное/чёрное — ×2, зелёное — ×14."
        )
        return
    try:
        stake = int(args[1].strip())
    except Exception:
        await message.answer("Ставка должна быть числом.")
        return
    if stake < ROULETTE_MIN_STAKE or stake > ROULETTE_MAX_STAKE:
        await message.answer(f"Ставка от {ROULETTE_MIN_STAKE} до {ROULETTE_MAX_STAKE}.")
        return
    now = time.time()
    last = _roulette_last.get(uid, 0)
    if now < last + ROULETTE_COOLDOWN:
        left = int(last + ROULETTE_COOLDOWN - now)
        await message.answer(f"Рулетка остывает. Через <b>{left} с</b>.")
        return
    p = await get_profile(uid)
    if int(p.get("irises", 0)) < stake:
        await message.answer(f"Недостаточно ирисок. Баланс: <b>{fmt_int(p.get('irises', 0))}</b>")
        return
    _roulette_last[uid] = now
    kb = InlineKeyboardBuilder()
    kb.button(text="Красное", callback_data=f"roul:{uid}:red:{stake}")
    kb.button(text="Чёрное", callback_data=f"roul:{uid}:black:{stake}")
    kb.button(text="Зелёное", callback_data=f"roul:{uid}:green:{stake}")
    kb.adjust(3)
    await message.answer(
        f"<b>Рулетка</b>\n\nСтавка: <b>{fmt_int(stake)}</b> ирисок\nВыбирай цвет:",
        reply_markup=kb.as_markup(),
    )


@dp.callback_query(F.data.startswith("roul:"))
async def cb_roulette(call: CallbackQuery):
    parts = call.data.split(":")
    owner_uid = int(parts[1])
    color = parts[2]
    stake = int(parts[3])
    uid = call.from_user.id
    if uid != owner_uid:
        await call.answer("Это чужая игра", show_alert=True)
        return
    roll = random.randint(0, 37)
    if roll == 0:
        result = "green"
    elif roll % 2 == 0:
        result = "black"
    else:
        result = "red"
    if color == "green":
        win = result == "green"
        mult = 14
    else:
        win = result == color
        mult = 2
    if win:
        await change_irises(uid, stake * (mult - 1))
        text = (f"<b>Рулетка</b>\n\nВыпало: <b>{result}</b>\n"
                f"Ты выиграл: <b>+{fmt_int(stake * (mult - 1))}</b> ирисок")
    else:
        await change_irises(uid, -stake)
        text = (f"<b>Рулетка</b>\n\nВыпало: <b>{result}</b>\n"
                f"Ты проиграл: <b>−{fmt_int(stake)}</b> ирисок")
    await call.message.edit_text(text)
    await call.answer()
    await sync_now()


@dp.message(Command("dice"))
async def cmd_dice(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(
            "<b>Кубик</b>\n\n"
            "Использование: <code>/dice &lt;ставка&gt;</code>\n"
            f"Ставка от {DICE_MIN_STAKE} до {DICE_MAX_STAKE}\n"
            "Чёт/нечет — ×2, число — ×5."
        )
        return
    try:
        stake = int(args[1].strip())
    except Exception:
        await message.answer("Ставка должна быть числом.")
        return
    if stake < DICE_MIN_STAKE or stake > DICE_MAX_STAKE:
        await message.answer(f"Ставка от {DICE_MIN_STAKE} до {DICE_MAX_STAKE}.")
        return
    p = await get_profile(uid)
    if int(p.get("irises", 0)) < stake:
        await message.answer(f"Недостаточно ирисок. Баланс: <b>{fmt_int(p.get('irises', 0))}</b>")
        return
    kb = InlineKeyboardBuilder()
    kb.button(text="Чёт", callback_data=f"dice:{uid}:even:{stake}")
    kb.button(text="Нечет", callback_data=f"dice:{uid}:odd:{stake}")
    for n in range(1, 7):
        kb.button(text=str(n), callback_data=f"dice:{uid}:num:{n}:{stake}")
    kb.adjust(2, 6)
    await message.answer(
        f"<b>Кубик</b>\n\nСтавка: <b>{fmt_int(stake)}</b> ирисок\nВыбирай:",
        reply_markup=kb.as_markup(),
    )


@dp.callback_query(F.data.startswith("dice:"))
async def cb_dice(call: CallbackQuery):
    parts = call.data.split(":")
    owner_uid = int(parts[1])
    kind = parts[2]
    uid = call.from_user.id
    if uid != owner_uid:
        await call.answer("Это чужая игра", show_alert=True)
        return
    roll = random.randint(1, 6)
    if kind == "num":
        pick = int(parts[3])
        stake = int(parts[4])
        win = (roll == pick)
        mult = 5
    else:
        stake = int(parts[3])
        win = (roll % 2 == 0) if kind == "even" else (roll % 2 == 1)
        mult = 2
    if win:
        await change_irises(uid, stake * (mult - 1))
        text = f"<b>Кубик</b>\n\nВыпало: <b>{roll}</b>\nТы выиграл: <b>+{fmt_int(stake * (mult - 1))}</b> ирисок"
    else:
        await change_irises(uid, -stake)
        text = f"<b>Кубик</b>\n\nВыпало: <b>{roll}</b>\nТы проиграл: <b>−{fmt_int(stake)}</b> ирисок"
    await call.message.edit_text(text)
    await call.answer()
    await sync_now()


# ─── НОВЫЕ ИГРЫ ───────────────────────────────────────────
@dp.message(Command("coin"))
async def cmd_coin(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(
            "<b>Орёл/Решка</b>\n\n"
            "Использование: <code>/coin &lt;ставка&gt;</code>\n"
            f"Ставка от {COIN_MIN_STAKE} до {COIN_MAX_STAKE}\n"
            "Угадал — ×2."
        )
        return
    try:
        stake = int(args[1].strip())
    except Exception:
        await message.answer("Ставка должна быть числом.")
        return
    if stake < COIN_MIN_STAKE or stake > COIN_MAX_STAKE:
        await message.answer(f"Ставка от {COIN_MIN_STAKE} до {COIN_MAX_STAKE}.")
        return
    p = await get_profile(uid)
    if int(p.get("irises", 0)) < stake:
        await message.answer(f"Недостаточно ирисок. Баланс: <b>{fmt_int(p.get('irises', 0))}</b>")
        return
    kb = InlineKeyboardBuilder()
    kb.button(text="Орёл", callback_data=f"coin:{uid}:heads:{stake}")
    kb.button(text="Решка", callback_data=f"coin:{uid}:tails:{stake}")
    kb.adjust(2)
    await message.answer(
        f"<b>Орёл/Решка</b>\n\nСтавка: <b>{fmt_int(stake)}</b> ирисок\nВыбирай:",
        reply_markup=kb.as_markup(),
    )


@dp.callback_query(F.data.startswith("coin:"))
async def cb_coin(call: CallbackQuery):
    parts = call.data.split(":")
    owner_uid = int(parts[1])
    pick = parts[2]
    stake = int(parts[3])
    uid = call.from_user.id
    if uid != owner_uid:
        await call.answer("Это чужая игра", show_alert=True)
        return
    result = random.choice(["heads", "tails"])
    win = (result == pick)
    if win:
        await change_irises(uid, stake)
        text = f"<b>Орёл/Решка</b>\n\nВыпало: <b>{'Орёл' if result=='heads' else 'Решка'}</b>\nТы выиграл: <b>+{fmt_int(stake)}</b> ирисок"
    else:
        await change_irises(uid, -stake)
        text = f"<b>Орёл/Решка</b>\n\nВыпало: <b>{'Орёл' if result=='heads' else 'Решка'}</b>\nТы проиграл: <b>−{fmt_int(stake)}</b> ирисок"
    await call.message.edit_text(text)
    await call.answer()
    await sync_now()


@dp.message(Command("slots"))
async def cmd_slots(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(
            "<b>Слоты</b>\n\n"
            "Использование: <code>/slots &lt;ставка&gt;</code>\n"
            f"Ставка от {SLOTS_MIN_STAKE} до {SLOTS_MAX_STAKE}\n"
            "Три одинаковых — ×5, два одинаковых — ×2."
        )
        return
    try:
        stake = int(args[1].strip())
    except Exception:
        await message.answer("Ставка должна быть числом.")
        return
    if stake < SLOTS_MIN_STAKE or stake > SLOTS_MAX_STAKE:
        await message.answer(f"Ставка от {SLOTS_MIN_STAKE} до {SLOTS_MAX_STAKE}.")
        return
    p = await get_profile(uid)
    if int(p.get("irises", 0)) < stake:
        await message.answer(f"Недостаточно ирисок. Баланс: <b>{fmt_int(p.get('irises', 0))}</b>")
        return
    kb = InlineKeyboardBuilder()
    kb.button(text="Крутить", callback_data=f"slots:{uid}:{stake}")
    kb.adjust(1)
    await message.answer(
        f"<b>Слоты</b>\n\nСтавка: <b>{fmt_int(stake)}</b> ирисок\nНажми «Крутить»:",
        reply_markup=kb.as_markup(),
    )


@dp.callback_query(F.data.startswith("slots:"))
async def cb_slots(call: CallbackQuery):
    parts = call.data.split(":")
    owner_uid = int(parts[1])
    stake = int(parts[2])
    uid = call.from_user.id
    if uid != owner_uid:
        await call.answer("Это чужая игра", show_alert=True)
        return
    symbols = ["🍒", "🍋", "🍊", "🍇", "⭐", "💎"]
    a = random.choice(symbols)
    b = random.choice(symbols)
    c = random.choice(symbols)
    if a == b == c:
        mult = 5
        win = True
    elif a == b or b == c or a == c:
        mult = 2
        win = True
    else:
        mult = 0
        win = False
    if win:
        await change_irises(uid, stake * (mult - 1))
        text = (f"<b>Слоты</b>\n\n{a} {b} {c}\n"
                f"Ты выиграл: <b>+{fmt_int(stake * (mult - 1))}</b> ирисок (×{mult})")
    else:
        await change_irises(uid, -stake)
        text = (f"<b>Слоты</b>\n\n{a} {b} {c}\n"
                f"Ты проиграл: <b>−{fmt_int(stake)}</b> ирисок")
    await call.message.edit_text(text)
    await call.answer()
    await sync_now()


@dp.message(Command("basket"))
async def cmd_basket(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(
            "<b>Баскетбол</b>\n\n"
            "Использование: <code>/basket &lt;ставка&gt;</code>\n"
            f"Ставка от {BASKET_MIN_STAKE} до {BASKET_MAX_STAKE}\n"
            "Попадание — ×2."
        )
        return
    try:
        stake = int(args[1].strip())
    except Exception:
        await message.answer("Ставка должна быть числом.")
        return
    if stake < BASKET_MIN_STAKE or stake > BASKET_MAX_STAKE:
        await message.answer(f"Ставка от {BASKET_MIN_STAKE} до {BASKET_MAX_STAKE}.")
        return
    p = await get_profile(uid)
    if int(p.get("irises", 0)) < stake:
        await message.answer(f"Недостаточно ирисок. Баланс: <b>{fmt_int(p.get('irises', 0))}</b>")
        return
    kb = InlineKeyboardBuilder()
    kb.button(text="Бросок", callback_data=f"basket:{uid}:{stake}")
    kb.adjust(1)
    await message.answer(
        f"<b>Баскетбол</b>\n\nСтавка: <b>{fmt_int(stake)}</b> ирисок\nБросай:",
        reply_markup=kb.as_markup(),
    )


@dp.callback_query(F.data.startswith("basket:"))
async def cb_basket(call: CallbackQuery):
    parts = call.data.split(":")
    owner_uid = int(parts[1])
    stake = int(parts[2])
    uid = call.from_user.id
    if uid != owner_uid:
        await call.answer("Это чужая игра", show_alert=True)
        return
    chance = random.random()
    if chance < 0.5:
        await change_irises(uid, stake)
        text = f"<b>Баскетбол</b>\n\nПопадание!\nТы выиграл: <b>+{fmt_int(stake)}</b> ирисок"
    else:
        await change_irises(uid, -stake)
        text = f"<b>Баскетбол</b>\n\nПромах.\nТы проиграл: <b>−{fmt_int(stake)}</b> ирисок"
    await call.message.edit_text(text)
    await call.answer()
    await sync_now()


@dp.message(Command("mines"))
async def cmd_mines(message: Message):
    uid = message.from_user.id
    await register_user(uid, message.from_user.first_name or "Игрок", message.from_user.username)
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        await message.answer(
            "<b>Минное поле</b>\n\n"
            "Использование: <code>/mines &lt;ставка&gt;</code>\n"
            f"Ставка от {MINES_MIN_STAKE} до {MINES_MAX_STAKE}\n"
            "Поле 3×3, 2 мины. Открывай клетки, множитель растёт."
        )
        return
    try:
        stake = int(args[1].strip())
    except Exception:
        await message.answer("Ставка должна быть числом.")
        return
    if stake < MINES_MIN_STAKE or stake > MINES_MAX_STAKE:
        await message.answer(f"Ставка от {MINES_MIN_STAKE} до {MINES_MAX_STAKE}.")
        return
    p = await get_profile(uid)
    if int(p.get("irises", 0)) < stake:
        await message.answer(f"Недостаточно ирисок. Баланс: <b>{fmt_int(p.get('irises', 0))}</b>")
        return
    if uid in _mines_state:
        await message.answer("У тебя уже есть активная игра в минное поле. Заверши её или забери выигрыш.")
        return

    cells = list(range(MINES_SIZE * MINES_SIZE))
    mines = set(random.sample(cells, MINES_MINES))
    _mines_state[uid] = {
        "stake": stake,
        "mines": mines,
        "opened": set(),
        "mult": 1.0,
        "alive": True,
    }
    kb = InlineKeyboardBuilder()
    for i in cells:
        kb.button(text="⬛", callback_data=f"mines:{uid}:open:{i}")
    kb.button(text="Забрать", callback_data=f"mines:{uid}:cash")
    kb.adjust(3, 3, 3, 1)
    await message.answer(
        f"<b>Минное поле</b>\n\nСтавка: <b>{fmt_int(stake)}</b> ирисок\n"
        f"Мин: {MINES_MINES}. Открывай клетки:",
        reply_markup=kb.as_markup(),
    )


@dp.callback_query(F.data.startswith("mines:"))
async def cb_mines(call: CallbackQuery):
    parts = call.data.split(":")
    owner_uid = int(parts[1])
    action = parts[2]
    uid = call.from_user.id
    if uid != owner_uid:
        await call.answer("Это чужая игра", show_alert=True)
        return
    st = _mines_state.get(uid)
    if not st or not st["alive"]:
        await call.answer("Игра уже завершена", show_alert=True)
        return

    if action == "cash":
        opened = len(st["opened"])
        if opened == 0:
            await call.answer("Сначала открой хотя бы одну клетку", show_alert=True)
            return
        payout = int(st["stake"] * st["mult"])
        await change_irises(uid, payout)
        _mines_state.pop(uid, None)
        await call.message.edit_text(
            f"<b>Минное поле</b>\n\nТы забрал: <b>+{fmt_int(payout)}</b> ирисок (×{st['mult']:.2f})"
        )
        await call.answer("Забрано")
        await sync_now()
        return

    idx = int(parts[3])
    if idx in st["opened"]:
        await call.answer("Уже открыто", show_alert=False)
        return

    if idx in st["mines"]:
        st["alive"] = False
        await change_irises(uid, -st["stake"])
        _mines_state.pop(uid, None)
        await call.message.edit_text(
            f"<b>Минное поле</b>\n\n💥 Мина! Ты проиграл: <b>−{fmt_int(st['stake'])}</b> ирисок"
        )
        await call.answer("Мина!")
        await sync_now()
        return

    st["opened"].add(idx)
    # множитель: 1.2 за каждую открытую клетку
    st["mult"] = round(1 + len(st["opened"]) * 0.35, 2)

    kb = InlineKeyboardBuilder()
    for i in range(MINES_SIZE * MINES_SIZE):
        if i in st["opened"]:
            kb.button(text="✅", callback_data=f"mines:{uid}:noop")
        else:
            kb.button(text="⬛", callback_data=f"mines:{uid}:open:{i}")
    kb.button(text=f"Забрать ×{st['mult']:.2f}", callback_data=f"mines:{uid}:cash")
    kb.adjust(3, 3, 3, 1)
    await call.message.edit_reply_markup(reply_markup=kb.as_markup())
    await call.answer(f"Безопасно. Множитель ×{st['mult']:.2f}")


@dp.callback_query(F.data.startswith("mines:") & F.data.endswith(":noop"))
async def cb_mines_noop(call: CallbackQuery):
    await call.answer("Уже открыто")


# ─── ТОП / ПОМОЩЬ / СТАРТ ─────────────────────────────────
@dp.message(Command("top"))
async def cmd_top(message: Message):
    await register_user(
        message.from_user.id,
        message.from_user.first_name or "Игрок",
        message.from_user.username,
    )
    data = _load_raw()
    players = []
    for k, v in data.items():
        if isinstance(v, dict) and not k.startswith("_") and "irises" in v:
            players.append({
                "name": v.get("name", "Игрок"),
                "irises": int(v.get("irises", 0)),
                "wins": int(v.get("wins", 0)),
                "losses": int(v.get("losses", 0)),
            })
    if not players:
        await message.answer("Пока пусто")
        return
    players.sort(key=lambda x: x["irises"], reverse=True)
    lines = []
    for i, pl in enumerate(players[:10], start=1):
        lines.append(
            f"{i}. <b>{pl['name'][:16]}</b> — <b>{fmt_int(pl['irises'])}</b>  "
            f"({pl['wins']}W/{pl['losses']}L)"
        )
    await message.answer(
        "<b>Таблица лидеров</b>\n\n"
        + "<blockquote>" + "\n".join(lines) + "</blockquote>"
    )


@dp.message(Command("help"))
async def cmd_help(message: Message):
    text = (
        "<b>Команды:</b>\n"
        "/start — профиль\n"
        "/bonus — быстрый фарм (каждые 2 мин)\n"
        "/daily — ежедневный бонус (10–25)\n"
        "/wheel — колесо фортуны (раз в 6 ч)\n"
        "/guess &lt;ставка&gt; — угадай число\n"
        "/roulette &lt;ставка&gt; — рулетка\n"
        "/dice &lt;ставка&gt; — кубик\n"
        "/coin &lt;ставка&gt; — орёл/решка\n"
        "/slots &lt;ставка&gt; — слоты\n"
        "/basket &lt;ставка&gt; — баскетбол\n"
        "/mines &lt;ставка&gt; — минное поле\n"
        "/duel &lt;id&gt; — вызвать на дуэль\n"
        "/shop — магазин прокачки\n"
        "/top — таблица лидеров\n"
        "/help — помощь"
    )
    await message.answer(text)


# ─── СТАРТ / ЗАПУСК ────────────────────────────────────────
async def on_startup():
    await bot.set_chat_menu_button(
        menu_button=MenuButtonWebApp(text="Играть", web_app=WebAppInfo(url=WEBAPP_URL))
    )
    await bot.set_my_commands([
        BotCommand(command="start", description="Профиль"),
        BotCommand(command="bonus", description="Быстрый фарм"),
        BotCommand(command="daily", description="Ежедневный бонус"),
        BotCommand(command="wheel", description="Колесо фортуны"),
        BotCommand(command="guess", description="Угадай число"),
        BotCommand(command="roulette", description="Рулетка"),
        BotCommand(command="dice", description="Кубик"),
        BotCommand(command="coin", description="Орёл/решка"),
        BotCommand(command="slots", description="Слоты"),
        BotCommand(command="basket", description="Баскетбол"),
        BotCommand(command="mines", description="Минное поле"),
        BotCommand(command="duel", description="Дуэль"),
        BotCommand(command="shop", description="Магазин"),
        BotCommand(command="top", description="Таблица лидеров"),
        BotCommand(command="help", description="Помощь"),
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
        await git_commit_data(force=False)


if __name__ == "__main__":
    asyncio.run(main())
