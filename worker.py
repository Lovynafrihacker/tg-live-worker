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
    "Manish", "Rahul", "Deepak", "Nikhil", "Varun", "Harsh", "Yash", "Sahil"
]

LAST_NAMES = [
    "Sharma", "Verma", "Singh", "Gupta", "Patel", "Kumar", "Gill", "Sandhu",
    "Yadav", "Chauhan", "Joshi", "Mehta", "Malhotra", "Kapoor", "Bansal", "Chopra"
]

workers = []
rr_index = 0
used_names = set()
last_status = "Initializing..."

def get_unique_indian_name():
    global used_names
    if len(used_names) > 400:
        used_names.clear()
    for _ in range(40):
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
    global last_status
    ensure_silence_file()
    session_files = sorted(glob.glob("sessions/*.session"))
    for idx, path in enumerate(session_files):
        try:
            session_name = path.replace(".session", "")
            client = TelegramClient(session_name, API_ID, API_HASH)
            await client.connect()
            if not await client.is_user_authorized():
                last_status = f"Session Unauthorized: {path}"
                continue
            call_py = PyTgCalls(client)
            await call_py.start()
            workers.append((client, call_py))
        except Exception as e:
            last_status = f"Load Error ({path}): {e}"
    last_status = f"Ready | Active Bots: {len(workers)}"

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

async def resolve_peer(client, link):
    clean = link.split("?")[0].rstrip("/")
    if "/+" in clean or "/joinchat/" in clean:
        invite_hash = clean.split("/")[-1].replace("+", "")
        try:
            res = await client(ImportChatInviteRequest(invite_hash))
            entity = res.chats[0]
        except Exception:
            entity = await client.get_entity(clean)
    else:
        username = clean.split("/")[-1]
        entity = await client.get_entity(username)
        try:
            await client(JoinChannelRequest(entity))
        except Exception:
            pass
    # Get full Telethon peer ID (negative -100... for channels/supergroups)
    peer_id = await client.get_peer_id(entity)
    return peer_id

async def single_bot_join_stay(oid, client, call_py, link):
    global last_status
    try:
        fn, ln = get_unique_indian_name()
        try:
            await client(UpdateProfileRequest(first_name=fn, last_name=ln))
            await asyncio.sleep(0.4)
        except Exception:
            pass

        peer_id = await resolve_peer(client, link)

        # Leave if already in call to refresh entry
        try:
            await call_py.leave_call(peer_id)
            await asyncio.sleep(0.4)
        except Exception:
            pass

        # Join Livestream / Voice Chat
        await call_py.play(
            peer_id,
            MediaStream(
                SILENCE_FILE,
                video_flags=MediaStream.Flags.IGNORE
            )
        )
        last_status = f"Order #{oid}: Joined {peer_id} as {fn} {ln}"
        print(f"[+] {last_status}")
        return True
    except Exception as e:
        last_status = f"Order #{oid} Join Error: {type(e).__name__} -> {e}"
        print(f"[!] {last_status}")
        return False

async def execute_order(session, order):
    global last_status
    oid = order["id"]
    link = order["meeting_link"]
    qty = int(order["quantity"])

    await session.post(CPANEL_API, data={
        "key": WORKER_SECRET, "action": "worker_update", "order_id": oid, "status": "In progress"
    }, ssl=False)

    batch_size = max(1, len(workers))
    remaining = qty
    success_count = 0

    while remaining > 0:
        current_wave = min(remaining, batch_size)
        selected = get_cyclic_workers(current_wave)
        for client, call_py in selected:
            ok = await single_bot_join_stay(oid, client, call_py, link)
            if ok:
                success_count += 1
            await asyncio.sleep(1.2)
        remaining -= current_wave
        if remaining > 0:
            await asyncio.sleep(2.5)

    final_st = "Completed" if success_count > 0 else "Canceled"
    await session.post(CPANEL_API, data={
        "key": WORKER_SECRET, "action": "worker_update", "order_id": oid, "status": final_st
    }, ssl=False)

async def poll_cpanel():
    global last_status
    await load_workers()
    connector = aiohttp.TCPConnector(ssl=False)
    async with aiohttp.ClientSession(connector=connector) as session:
        while True:
            try:
                async with session.get(f"{CPANEL_API}?action=worker_fetch&key={WORKER_SECRET}") as r:
                    data = await r.json(content_type=None)
                    orders = data.get("orders", [])
                    for order in orders:
                        asyncio.create_task(execute_order(session, order))
            except Exception as e:
                last_status = f"Poll Error: {e}"
            await asyncio.sleep(5)

async def health_check(request):
    return web.Response(text=f"LaviLive Engine | Bots: {len(workers)} | Status: {last_status}")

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
