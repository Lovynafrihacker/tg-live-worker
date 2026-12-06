import os
import glob
import random
import asyncio
import subprocess
import aiohttp
from aiohttp import web
from telethon import TelegramClient
from telethon.tl.functions.account import UpdateProfileRequest
from telethon.tl.functions.channels import JoinChannelRequest
from telethon.tl.functions.messages import ImportChatInviteRequest
from pytgcalls import PyTgCalls
from pytgcalls.types import MediaStream

# ================= CONFIG =================
API_ID = 33158351
API_HASH = "806b779947fe00bbfbd74ce26d7a7d03"
CPANEL_API = "https://telegrambot.us.cc/api.php"
WORKER_SECRET = "WORKER_SECRET_999"
SILENCE_FILE = "/app/silence.mp3"
# ==========================================

FIRST_NAMES = [
    "Aarav", "Rohan", "Vikram", "Kabir", "Aditya", "Siddharth", "Karan", "Arjun",
    "Priya", "Neha", "Ananya", "Simran", "Pooja", "Kavya", "Riya", "Sneha",
    "Manish", "Rahul", "Deepak", "Nikhil", "Varun", "Harsh", "Yash", "Sahil",
    "Divya", "Komal", "Megha", "Shreya", "Nidhi", "Tanya", "Swati", "Muskan"
]

LAST_NAMES = [
    "Sharma", "Verma", "Singh", "Gupta", "Patel", "Kumar", "Gill", "Sandhu",
    "Yadav", "Chauhan", "Joshi", "Mehta", "Malhotra", "Kapoor", "Bansal", "Chopra",
    "Thakur", "Nair", "Reddy", "Das", "Mishra", "Tiwari", "Rana", "Saini"
]

workers = []
rr_index = 0
used_names = set()

def get_unique_indian_name():
    global used_names
    if len(used_names) > 500:
        used_names.clear()
    for _ in range(50):
        fn = random.choice(FIRST_NAMES)
        ln = random.choice(LAST_NAMES)
        full = f"{fn} {ln}"
        if full not in used_names:
            used_names.add(full)
            return fn, ln
    return random.choice(FIRST_NAMES), random.choice(LAST_NAMES)

def ensure_silence_file():
    if not os.path.exists(SILENCE_FILE):
        subprocess.run([
            "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
            "-t", "10", "-q:a", "9", "-acodec", "libmp3lame", SILENCE_FILE
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

async def load_workers():
    ensure_silence_file()
    session_files = sorted(glob.glob("sessions/*.session"))
    print(f"[*] Found {len(session_files)} session files")
    for idx, path in enumerate(session_files):
        try:
            session_name = path.replace(".session", "")
            client = TelegramClient(session_name, API_ID, API_HASH)
            await client.connect()
            if not await client.is_user_authorized():
                print(f"[-] Worker #{idx+1} ({path}) Unauthorized/Banned")
                continue
            call_py = PyTgCalls(client)
            await call_py.start()
            workers.append((client, call_py))
            print(f"[+] Worker #{idx+1} ({path}) Active")
        except Exception as e:
            print(f"[-] Worker #{idx+1} Error: {e}")

def get_cyclic_workers(qty):
    global rr_index
    total = len(workers)
    if total == 0:
        return []
    selected = []
    for _ in range(qty):
        selected.append(workers[rr_index % total])
        rr_index += 1
    return selected

async def join_target(client, link):
    clean = link.split("?")[0].rstrip("/")
    if "/+" in clean or "/joinchat/" in clean:
        invite_hash = clean.split("/")[-1].replace("+", "")
        try:
            res = await client(ImportChatInviteRequest(invite_hash))
            return res.chats[0].id
        except Exception:
            entity = await client.get_entity(clean)
            return entity.id
    else:
        username = clean.split("/")[-1]
        entity = await client.get_entity(username)
        try:
            await client(JoinChannelRequest(entity))
        except Exception:
            pass
        return entity.id

async def single_bot_join_stay(oid, client, call_py, link):
    try:
        # 1. Change Profile Name to a fresh unique Indian name
        fn, ln = get_unique_indian_name()
        try:
            await client(UpdateProfileRequest(first_name=fn, last_name=ln))
            await asyncio.sleep(0.5)
        except Exception as name_err:
            print(f"[!] Name update skipped: {name_err}")

        # 2. Resolve Target Chat ID
        chat_id = await join_target(client, link)
        peer_id = int(f"-100{chat_id}") if chat_id > 0 else chat_id

        # 3. Quick reset if already inside call so PyTgCalls doesn't throw AlreadyJoined error
        for pid in (peer_id, chat_id):
            try:
                await call_py.leave_call(pid)
                await asyncio.sleep(0.4)
            except Exception:
                pass

        # 4. Join Live Stream & Stay inside
        try:
            await call_py.play(peer_id, MediaStream(SILENCE_FILE, video_flags=MediaStream.Flags.IGNORE))
            joined_id = peer_id
        except Exception:
            await call_py.play(chat_id, MediaStream(SILENCE_FILE, video_flags=MediaStream.Flags.IGNORE))
            joined_id = chat_id

        print(f"[+] SUCCESS Order #{oid}: Joined & Staying as '{fn} {ln}' in {joined_id}")
    except Exception as e:
        print(f"[!] Live Join Error Order #{oid}: {type(e).__name__} -> {e}")

async def monitor_manual_stop(session, oid, link):
    while True:
        await asyncio.sleep(10)
        try:
            async with session.get(f"{CPANEL_API}?action=worker_check_cancel&key={WORKER_SECRET}&order_id={oid}") as r:
                chk = await r.json(content_type=None)
                if chk.get("canceled"):
                    print(f"[!] Order #{oid}: Manual Stop triggered, leaving calls...")
                    for client, call_py in workers:
                        try:
                            chat_id = await join_target(client, link)
                            peer_id = int(f"-100{chat_id}") if chat_id > 0 else chat_id
                            await call_py.leave_call(peer_id)
                        except Exception:
                            pass
                    break
        except Exception:
            pass

async def execute_order(session, order):
    oid = order["id"]
    link = order["meeting_link"]
    qty = int(order["quantity"])

    print(f"[*] Executing Order #{oid} -> {link} | {qty} views")

    await session.post(CPANEL_API, data={
        "key": WORKER_SECRET, "action": "worker_update", "order_id": oid, "status": "In progress"
    }, ssl=False)

    batch_size = max(1, len(workers))
    remaining = qty

    while remaining > 0:
        current_wave = min(remaining, batch_size)
        selected = get_cyclic_workers(current_wave)
        for client, call_py in selected:
            await single_bot_join_stay(oid, client, call_py, link)
            await asyncio.sleep(1.2)
        remaining -= current_wave
        if remaining > 0:
            await asyncio.sleep(2.5)

    await session.post(CPANEL_API, data={
        "key": WORKER_SECRET, "action": "worker_update", "order_id": oid, "status": "Completed"
    }, ssl=False)
    print(f"[+] Order #{oid} Completed — Bots active in meeting!")

    asyncio.create_task(monitor_manual_stop(session, oid, link))

async def poll_cpanel():
    await load_workers()
    print(f"[*] Engine Running | Total Bots Ready: {len(workers)}")

    connector = aiohttp.TCPConnector(ssl=False)
    async with aiohttp.ClientSession(connector=connector) as session:
        while True:
            try:
                async with session.get(f"{CPANEL_API}?action=worker_fetch&key={WORKER_SECRET}") as r:
                    data = await r.json(content_type=None)
                    for order in data.get("orders", []):
                        asyncio.create_task(execute_order(session, order))
            except Exception as e:
                print(f"[!] Poll Error: {e}")
            await asyncio.sleep(5)

async def health_check(request):
    return web.Response(text=f"LaviLive Engine Active | Bots: {len(workers)}")

async def main():
    app = web.Application()
    app.router.add_get('/', health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    await poll_cpanel()

if __name__ == "__main__":
    asyncio.run(main())
