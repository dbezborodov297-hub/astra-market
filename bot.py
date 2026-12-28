import asyncio, json, base64, random, time, os
import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import Message, WebAppInfo, KeyboardButton, ReplyKeyboardMarkup
from aiogram.filters import CommandStart

BOT_TOKEN = os.environ.get("BOT_TOKEN", "ВСТАВЬ_ТОКЕН_БОТА")
GITHUB_TOKEN = os.environ.get("GH_TOKEN", "ВСТАВЬ_ТОКЕН_ГИТХАБА")

WEBAPP_URL = "https://dbezborodov297-hub.github.io/astra-market/?v=2"
GITHUB_USER = "dbezborodov297-hub"
GITHUB_REPO = "astra-market"
GITHUB_BRANCH = "main"

API_URL = f"https://api.github.com/repos/{GITHUB_USER}/{GITHUB_REPO}/contents/data.json"
RAW_URL = f"https://raw.githubusercontent.com/{GITHUB_USER}/{GITHUB_REPO}/{GITHUB_BRANCH}/data.json"

bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

async def load_data():
    async with aiohttp.ClientSession() as s:
        async with s.get(RAW_URL + f"?t={time.time()}") as r:
            if r.status == 200:
                return await r.json()
    return {"users": {}, "phones": {}, "phone_inventory": {}, "phone_cooldown": {}, "cases": {}}

async def save_data(data):
    async with aiohttp.ClientSession() as s:
        async with s.get(API_URL, headers={"Authorization": f"token {GITHUB_TOKEN}"}) as r:
            info = await r.json()
        content = base64.b64encode(json.dumps(data, ensure_ascii=False, indent=2).encode()).decode()
        body = {"message": "update data.json", "content": content, "sha": info["sha"], "branch": GITHUB_BRANCH}
        async with s.put(API_URL, headers={"Authorization": f"token {GITHUB_TOKEN}"}, json=body) as r:
            return r.status == 200

async def get_avatar_url(user_id: int):
    try:
        photos = await bot.get_user_profile_photos(user_id, limit=1)
        if photos.total_count > 0:
            file_id = photos.photos[0][0].file_id
            file = await bot.get_file(file_id)
            return f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file.file_path}"
    except Exception:
        pass
    return None

def gen_phone_random():
    rarities = [
        {"name": "обычный", "chance": 0.55, "min": 1, "max": 20},
        {"name": "красивый", "chance": 0.25, "min": 20, "max": 100},
        {"name": "VIP", "chance": 0.12, "min": 100, "max": 400},
        {"name": "золотой", "chance": 0.06, "min": 400, "max": 1200},
        {"name": "элитный", "chance": 0.02, "min": 1200, "max": 5000},
    ]
    r = random.random(); acc = 0; rarity = rarities[0]
    for x in rarities:
        acc += x["chance"]
        if r <= acc: rarity = x; break
    prefix = random.choice(["+7", "+1", "+44", "+49", "+33"])
    digits = "".join(str(random.randint(0, 9)) for _ in range(10))
    number = f"{prefix} {digits[:3]}-{digits[3:6]}-{digits[6:]}"
    price = round(random.uniform(rarity["min"], rarity["max"]), 2)
    pid = "ph_" + "".join(random.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=8))
    return {"pid": pid, "number": number, "rarity": rarity["name"], "price": price}

@dp.message(CommandStart())
async def start(m: Message):
    data = await load_data()
    uid = str(m.from_user.id)
    if uid not in data["users"]:
        avatar = await get_avatar_url(m.from_user.id)
        data["users"][uid] = {
            "user_id": uid,
            "username": m.from_user.username or m.from_user.first_name or "user",
            "balance": 0, "turnover": 0, "level": 1,
            "avatar": avatar or ""
        }
        await save_data(data)
    else:
        if not data["users"][uid].get("avatar"):
            avatar = await get_avatar_url(m.from_user.id)
            if avatar:
                data["users"][uid]["avatar"] = avatar
                await save_data(data)
    kb = ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="Открыть игру", web_app=WebAppInfo(url=WEBAPP_URL))]], resize_keyboard=True)
    await m.answer("Нажми кнопку ниже:", reply_markup=kb)

@dp.message(lambda m: m.web_app_data is not None)
async def webapp_handler(m: Message):
    try: payload = json.loads(m.web_app_data.data)
    except Exception:
        await m.answer("Ошибка данных"); return

    action = payload.get("action"); p = payload.get("payload") or {}; uid = str(m.from_user.id)
    data = await load_data()
    users = data.setdefault("users", {}); phones = data.setdefault("phones", {})
    inv = data.setdefault("phone_inventory", {}); cd = data.setdefault("phone_cooldown", {})
    u = users.setdefault(uid, {"user_id": uid, "username": m.from_user.username or "user", "balance": 0, "turnover": 0, "level": 1, "avatar": ""})

    if action == "generate_phone":
        now = int(time.time())
        if now - cd.get(uid, 0) < 300: await m.answer("Подожди 5 минут"); return
        ph = gen_phone_random()
        phones[ph["pid"]] = {"pid": ph["pid"], "number": ph["number"], "owner": uid, "rarity": ph["rarity"], "price": ph["price"], "in_market": False, "initial_price": ph["price"]}
        inv.setdefault(uid, []).append(ph["pid"]); cd[uid] = now
        await save_data(data); await m.answer(f"Номер: {ph['number']} ({ph['rarity']})")

    elif action == "open_case":
        cid = p.get("case_id"); c = data.get("cases", {}).get(cid)
        if not c: await m.answer("Кейс не найден"); return
        if u["balance"] < c["price"]: await m.answer("Недостаточно кредитов"); return
        total = sum(i["chance"] for i in c["items"]); r = random.random() * total; acc = 0; picked = c["items"][0]
        for it in c["items"]:
            acc += it["chance"]
            if r <= acc: picked = it; break
        u["balance"] = round(u["balance"] - c["price"], 2)
        u["turnover"] = round(u.get("turnover", 0) + c["price"], 2)
        if picked["type"] == "balance":
            u["balance"] = round(u["balance"] + picked["value"], 2)
            await m.answer(f"Выпало: +{picked['value']} ©")
        else:
            ph = gen_phone_random(); ph["rarity"] = picked["rarity"]
            phones[ph["pid"]] = {"pid": ph["pid"], "number": ph["number"], "owner": uid, "rarity": picked["rarity"], "price": ph["price"], "in_market": False, "initial_price": ph["price"]}
            inv.setdefault(uid, []).append(ph["pid"])
            await m.answer(f"Выпал номер: {ph['number']} ({picked['rarity']})")
        await save_data(data)

    elif action == "sell_phone":
        pid = p.get("pid"); price = float(p.get("price", 0)); ph = phones.get(pid)
        if not ph or ph["owner"] != uid: await m.answer("Номер не твой"); return
        ph["in_market"] = True; ph["price"] = price; ph["initial_price"] = price
        await save_data(data); await m.answer("Выставлен в маркет")

    elif action == "cancel_sell":
        pid = p.get("pid"); ph = phones.get(pid)
        if ph and ph["owner"] == uid:
            ph["in_market"] = False; await save_data(data); await m.answer("Снят с продажи")

    elif action == "buy_phone":
        pid = p.get("pid"); ph = phones.get(pid)
        if not ph or not ph.get("in_market"): await m.answer("Не продаётся"); return
        if ph["owner"] == uid: await m.answer("Это твой номер"); return
        if u["balance"] < ph["price"]: await m.answer("Недостаточно кредитов"); return
        u["balance"] = round(u["balance"] - ph["price"], 2)
        seller = users.setdefault(ph["owner"], {"user_id": ph["owner"], "username": "user", "balance": 0, "turnover": 0, "level": 1, "avatar": ""})
        seller["balance"] = round(seller.get("balance", 0) + ph["price"], 2)
        inv.setdefault(ph["owner"], []).remove(pid); inv.setdefault(uid, []).append(pid)
        ph["owner"] = uid; ph["in_market"] = False
        await save_data(data); await m.answer("Куплено!")

async def main():
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
