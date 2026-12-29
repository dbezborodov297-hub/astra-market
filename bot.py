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
BOT_TOKEN = "9170337350:AAH7dUIb_fikKXdl2gPKBRodwp38zTnVi7c"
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


async def periodic_git_sync():
    while True:
        await asyncio.sleep(30)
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


def fmt_f(n) -> str:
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


# ─── МАГАЗИН ────────────────────────────────────────────────
SHOP_ITEMS = {
    "hp":    {"name": "❤️ Здоровье",   "desc": "+10 HP",           "base": 50,  "max": 20},
    "atk":   {"name": "👊 Атака",      "desc": "+3 к урону",        "base": 60,  "max": 20},
    "def":   {"name": "🛡 Защита",     "desc": "+2 к защите",       "base": 55,  "max": 20},
    "crit":  {"name": "💥 Крит",       "desc": "+2% шанс крита",    "base": 80,  "max": 15},
    "dodge": {"name": "💨 Уклонение",  "desc": "+1.5% шанс уклона", "base": 90,  "max": 15},
}


def shop_price(skill: str, current_level: int) -> int:
    base = SHOP_ITEMS[skill]["base"]
    return int(base * (1.35 ** current_level))


def shop_kb(profile: dict):
    kb = InlineKeyboardBuilder()
    for skill, meta in SHOP_ITEMS.items():
        lvl = int(profile.get(skill, 0))
        if lvl >= meta["max"]:
            kb.button(text=f"{meta['name']} · MAX", callback_data="shop_noop")
        else:
            price = shop_price(skill, lvl)
            kb.button(
                text=f"{meta['name']} ({lvl}/{meta['max']}) — {fmt_int(price)}🍬",
                callback_data=f"shop_buy:{skill}",
            )
    kb.adjust(1)
    return kb.as_markup()


def shop_text(profile: dict) -> str:
    lines = [
        "🛒 <b>Магазин прокачки</b>\n",
        f"🍬 Баланс: <b>{fmt_int(profile.get('irises', 0))}</b>\n",
        f"❤️ HP: <b>{calc_hp(profile)}</b>  (ур. {profile.get('hp', 0)}/{SHOP_ITEMS['hp']['max']})",
        f"👊 Атака: <b>{calc_atk(profile)}</b>  (ур. {profile.get('atk', 0)}/{SHOP_ITEMS['atk']['max']})",
        f"🛡 Защита: <b>{calc_def(profile)}</b>  (ур. {profile.get('def', 0)}/{SHOP_ITEMS['def']['max']})",
        f"💥 Крит: <b>{int(calc_crit(profile)*100)}%</b>  (ур. {profile.get('crit', 0)}/{SHOP_ITEMS['crit']['max']})",
        f"💨 Уклонение: <b>{int(calc_dodge(profile)*100)}%</b>  (ур. {profile.get('dodge', 0)}/{SHOP_ITEMS['dodge']['max']})",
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
            await call.answer(f"Недостаточно 🍬. Нужно {fmt_int(price)}", show_alert=True)
            return
        p["irises"] = int(p.get("irises", 0)) - price
        p[skill] = lvl + 1
        data[str(uid)] = p
        _save_raw(data)

    await call.answer(f"✅ {meta['name']} → ур. {lvl + 1}")
    try:
        await call.message.edit_text(shop_text(p), reply_markup=shop_kb(p))
    except Exception:
        pass


@dp.callback_query(F.data == "shop_noop")
async def cb_shop_noop(call: CallbackQuery):
    await call.answer("Максимальный уровень")


# ─── ДУЭЛИ ──────────────────────────────────────────────────
def _duel_id() -> str:
    return f"d{int(time.time())}_{random.randint(1000, 9999)}"


def duel_stake(p1: dict, p2: dict) -> int:
    m = min(int(p1.get("irises", 0)), int(p2.get("irises", 0)))
    stake = int(m * 0.1)
    return max(5, min(100, stake))


def duel_intro_kb(duel_id: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="⚔️ Принять", callback_data=f"duel_accept:{duel_id}")
    kb.button(text="❌ Отказаться", callback_data=f"duel_decline:{duel_id}")
    kb.adjust(2)
    return kb.as_markup()


def fight_kb(duel_id: str):
    kb = InlineKeyboardBuilder()
    kb.button(text="👊 Атака", callback_data=f"fight_atk:{duel_id}")
    kb.button(text="🛡 Защита", callback_data=f"fight_def:{duel_id}")
    kb.adjust(2)
    return kb.as_markup()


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
            "⚔️ <b>Дуэль</b>\n\n"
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
        await message.answer(f"Нужно минимум {fmt_int(stake)}🍬 для ставки.")
        return
    if int(target_p.get("irises", 0)) < stake:
        await message.answer(f"У соперника меньше {fmt_int(stake)}🍬 — ставка невозможна.")
        return

    duel_id = _duel_id()
    _duels[duel_id] = {
        "id": duel_id,
        "p1": uid, "p2": target_id,
        "stake": stake,
        "created": time.time(),
        "status": "pending",
        "hp1": calc_hp(p), "hp2": calc_hp(target_p),
        "turn": uid,
        "log": [],
    }
    _invites[target_id] = (uid, duel_id, stake)

    await message.answer(
        f"⚔️ <b>Вызов отправлен!</b>\n\n"
        f"👤 Соперник: <b>{target_p.get('name')}</b> (ID <code>{target_id}</code>)\n"
        f"💰 Ставка: <b>{fmt_int(stake)}🍬</b>\n"
        f"❤️ Твой HP: <b>{calc_hp(p)}</b>\n"
        f"❤️ Его HP: <b>{calc_hp(target_p)}</b>\n\n"
        f"Ждём ответа…"
    )

    try:
        await bot.send_message(
            target_id,
            f"⚔️ <b>Вас вызывают на дуэль!</b>\n\n"
            f"👤 Соперник: <b>{p.get('name')}</b> (ID <code>{uid}</code>)\n"
            f"💰 Ставка: <b>{fmt_int(stake)}🍬</b>\n"
            f"❤️ Твой HP: <b>{calc_hp(target_p)}</b>\n"
            f"❤️ Его HP: <b>{calc_hp(p)}</b>\n\n"
            f"Принять вызов?",
            reply_markup=duel_intro_kb(duel_id),
        )
    except Exception:
        await message.answer("Не удалось отправить вызов (соперник не запускал бота или заблокировал).")
        _duels.pop(duel_id, None)
        _invites.pop(target_id, None)


@dp.callback_query(F.data.startswith("duel_decline:"))
async def cb_duel_decline(call: CallbackQuery):
    duel_id = call.data.split(":")[1]
    d = _duels.pop(duel_id, None)
    if d:
        _invites.pop(d["p2"], None)
    await call.message.edit_text("❌ Вызов отклонён.")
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

    d["status"] = "fight"
    _invites.pop(d["p2"], None)
    _fights[duel_id] = d
    d["turn"] = d["p1"]
    d["log"] = []

    await call.message.edit_text(
        f"⚔️ <b>Дуэль началась!</b>\n\n"
        f"💰 Ставка: <b>{fmt_int(d['stake'])}🍬</b>\n"
        f"❤️ {await _name(d['p1'])}: <b>{d['hp1']}</b>\n"
        f"❤️ {await _name(d['p2'])}: <b>{d['hp2']}</b>\n\n"
        f"Ход: <b>{await _name(d['turn'])}</b>"
    )
    await call.answer("Дуэль началась!")
    await _send_turn(d)


async def _name(uid: int) -> str:
    p = await get_profile(uid)
    return p.get("name", "Игрок")


async def _send_turn(d: dict):
    uid = d["turn"]
    await bot.send_message(
        uid,
        f"⚔️ <b>Твой ход!</b>\n\n"
        f"❤️ Твой HP: <b>{d['hp1'] if uid == d['p1'] else d['hp2']}</b>\n"
        f"❤️ HP соперника: <b>{d['hp2'] if uid == d['p1'] else d['hp1']}</b>\n\n"
        f"Выбери действие:",
        reply_markup=fight_kb(d["id"]),
    )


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
        return
    if call.from_user.id != d["turn"]:
        await call.answer("Сейчас не твой ход", show_alert=True)
        return

    attacker_id = d["turn"]
    defender_id = d["p2"] if attacker_id == d["p1"] else d["p1"]
    attacker = await get_profile(attacker_id)
    defender = await get_profile(defender_id)

    atk_key = "hp1" if attacker_id == d["p1"] else "hp2"
    def_key = "hp1" if defender_id == d["p1"] else "hp2"

    if random.random() < calc_dodge(defender):
        text = f"💨 <b>{defender.get('name')}</b> уклонился!"
    else:
        base = calc_atk(attacker)
        dmg = base - calc_def(defender)
        dmg = max(1, dmg)
        if action == "def":
            dmg = max(1, dmg // 2)
        crit = random.random() < calc_crit(attacker)
        if crit:
            dmg *= 2
        hp_def = max(0, d[def_key] - dmg)
        d[def_key] = hp_def
        text = f"👊 <b>{attacker.get('name')}</b> наносит <b>{dmg}</b> урона"
        if crit:
            text += " 💥 <b>КРИТ!</b>"

    await call.message.edit_text(
        f"⚔️ <b>Дуэль</b> (ставка {fmt_int(d['stake'])}🍬)\n\n"
        f"{text}\n\n"
        f"❤️ {attacker.get('name')}: <b>{d[atk_key]}</b>\n"
        f"❤️ {defender.get('name')}: <b>{d[def_key]}</b>"
    )
    await call.answer()

    if d[def_key] <= 0:
        await _finish_duel(d, winner=attacker_id)
        return

    d["turn"] = defender_id
    await _send_turn(d)


async def _finish_duel(d: dict, winner: int):
    _fights.pop(d["id"], None)
    _duels.pop(d["id"], None)

    loser = d["p2"] if winner == d["p1"] else d["p1"]
    stake = int(d["stake"])

    async with _data_lock:
        data = _load_raw()
        wp = _clean_profile(data.get(str(winner)))
        lp = _clean_profile(data.get(str(loser)))
        wp["irises"] = int(wp.get("irises", 0)) + stake
        lp["irises"] = max(0, int(lp.get("irises", 0)) - stake)
        wp["wins"] = int(wp.get("wins", 0)) + 1
        lp["losses"] = int(lp.get("losses", 0)) + 1
        wp["turnover"] = round(float(wp.get("turnover", 0)) + stake * 0.5, 2)
        data[str(winner)] = wp
        data[str(loser)] = lp
        _save_raw(data)

    w_name = wp.get("name", "Игрок")
    l_name = lp.get("name", "Игрок")
    for uid in (winner, loser):
        try:
            if uid == winner:
                await bot.send_message(
                    uid,
                    f"🏆 <b>ПОБЕДА!</b>\n\n"
                    f"Ты победил <b>{l_name}</b> и забрал <b>{fmt_int(stake)}🍬</b>.\n"
                    f"🍬 Баланс: <b>{fmt_int(wp.get('irises', 0))}</b>"
                )
            else:
                await bot.send_message(
                    uid,
                    f"💀 <b>Поражение…</b>\n\n"
                    f"Ты проиграл <b>{w_name}</b> и потерял <b>{fmt_int(stake)}🍬</b>.\n"
                    f"🍬 Баланс: <b>{fmt_int(lp.get('irises', 0))}</b>"
                )
        except Exception:
            pass


# ─── КОМАНДЫ ────────────────────────────────────────────────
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
            "⚔️ <b>Дуэль</b>\n\n"
            "Чтобы вызвать игрока:\n"
            "• <code>/duel &lt;ID&gt;</code> — по ID\n"
            "• или ответь на его сообщение: <code>/duel</code>\n\n"
            f"Свой ID: <code>{uid}</code>"
        )
        return

    lines = [
        "🍬 <b>Iriski</b>",
        "━━━━━━━━━━━━━━",
        f"👤 <b>{p.get('name')}</b>  ·  ID <code>{uid}</code>",
        f"🍬 Баланс: <b>{fmt_int(p.get('irises', 0))}</b>",
        f"❤️ HP: <b>{calc_hp(p)}</b>  ·  👊 Атака: <b>{calc_atk(p)}</b>  ·  🛡 Защита: <b>{calc_def(p)}</b>",
        f"🏆 Побед: <b>{p.get('wins', 0)}</b>  ·  💀 Поражений: <b>{p.get('losses', 0)}</b>",
    ]
    if bonus_available(p):
        lines.append("🎁 Бонус доступен — /bonus")
    else:
        lines.append(f"⏳ Бонус через {fmt_time(bonus_left(p))}")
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
                f"🍬 Фарм ещё не готов.\nОсталось: <b>{fmt_time(left)}</b>\n"
                f"🍬 Баланс: <b>{fmt_int(p.get('irises', 0))}</b>"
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
        f"🍬 <b>Ириски собраны!</b>\n\n"
        f"+{amount}🍬\n"
        f"🍬 Баланс: <b>{fmt_int(p['irises'])}</b>\n"
        f"Следующий фарм через <b>{fmt_time(next_delay)}</b>"
    )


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
        await message.answer("🏆 Пока пусто")
        return
    players.sort(key=lambda x: x["irises"], reverse=True)
    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for i, pl in enumerate(players[:10], start=1):
        place = medals[i - 1] if i <= 3 else f"{i}."
        lines.append(
            f"{place} <b>{pl['name'][:16]}</b> — <b>{fmt_int(pl['irises'])}🍬</b>  "
            f"({pl['wins']}W/{pl['losses']}L)"
        )
    await message.answer(
        "🏆 <b>Таблица лидеров</b>\n\n"
        + "<blockquote>" + "\n".join(lines) + "</blockquote>"
    )


@dp.message(Command("help"))
async def cmd_help(message: Message):
    text = (
        "<b>Команды:</b>\n"
        "/start — профиль\n"
        "/bonus — собрать ириски (каждые 2 мин)\n"
        "/shop — магазин прокачки навыков\n"
        "/duel &lt;id&gt; — вызвать на дуэль (или reply)\n"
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
        BotCommand(command="bonus", description="Собрать ириски"),
        BotCommand(command="shop", description="Магазин прокачки"),
        BotCommand(command="duel", description="Вызвать на дуэль"),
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
