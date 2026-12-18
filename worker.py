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
API_ID        = 33158351
API_HASH      = "806b779947fe00bbfbd74ce26d7a7d03"
CPANEL_API    = "https://telegrambot.us.cc/api.php"
WORKER_SECRET = "WORKER_SECRET_999"
SILENCE_FILE  = "/app/silence.mp3"
SESSIONS_DIR  = "sessions"
# ==========================================

os.makedirs(SESSIONS_DIR, exist_ok=True)

FIRST_NAMES = [
    "Aarav", "Rohan", "Vikram", "Kabir", "Aditya", "Siddharth", "Karan", "Arjun",
    "Priya", "Neha", "Ananya", "Simran", "Pooja", "Kavya", "Riya", "Sneha",
    "Manish", "Rahul", "Deepak", "Nikhil", "Varun", "Harsh", "Yash", "Sahil"
]
LAST_NAMES = [
    "Sharma", "Verma", "Singh", "Gupta", "Patel", "Kumar", "Gill", "Sandhu",
    "Yadav", "Chauhan", "Joshi", "Mehta", "Malhotra", "Kapoor", "Bansal", "Chopra"
]

workers         = []
loaded_sessions = set()
rr_index        = 0
used_names      = set()
last_status     = "Initializing..."

def get_unique_indian_name():
    global used_names
    if len(used_names) > 400:
        used_names.clear()
    for _ in range(40):
        fn, ln = random.choice(FIRST_NAMES), random.choice(LAST_NAMES)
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

async def load_single_session(path):
    global last_status
    if path in loaded_sessions:
        return
    try:
        client = TelegramClient(path.replace(".session", ""), API_ID, API_HASH)
        await client.connect()
        if not await client.is_user_authorized():
            return
        call_py = PyTgCalls(client)
        await call_py.start()
        workers.append((client, call_py))
        loaded_sessions.add(path)
        last_status = f"Ready | Active Bots: {len(workers)}"
    except Exception as e:
        last_status = f"Load Error ({os.path.basename(path)}): {e}"

async def load_local_sessions():
    ensure_silence_file()
    for path in sorted(glob.glob(f"{SESSIONS_DIR}/*.session")):
        await load_single_session(path)
    last_status = f"Ready | Active Bots: {len(workers)}"

async def sync_sessions_from_cpanel(session):
    """Download newly uploaded .session files from frontend cPanel and hot-load them."""
    try:
        async with session.get(f"{CPANEL_API}?action=worker_list_sessions&key={WORKER_SECRET}") as r:
            data = await r.json(content_type=None)
            if not isinstance(data, dict):
                return
            for fname in data.get("sessions", []):
                local_path = os.path.join(SESSIONS_DIR, fname)
                if not os.path.exists(local_path):
                    url = f"{CPANEL_API}?action=worker_download_session&key={WORKER_SECRET}&file={fname}"
                    async with session.get(url) as dr:
                        if dr.status == 200:
                            content = await dr.read()
                            with open(local_path, "wb") as f:
                                f.write(content)
                            await load_single_session(local_path)
    except Exception:
        pass

def get_cyclic_workers(qty):
    global rr_index
    if not workers:
        return []
    selected = [workers[(rr_index + i) % len(workers)] for i in range(qty)]
    rr_index += qty
    return selected

async def resolve_peer(client, link):
    clean = link.strip().split("?")[0].rstrip("/")
    if "/+" in clean or "/joinchat/" in clean:
        invite_hash = clean.split("/")[-1].replace("+", "")
        try:
            res = await client(ImportChatInviteRequest(invite_hash))
            entity = res.chats[0]
        except Exception:
            entity = await client.get_entity(clean)
    else:
        username = clean.split("/")[-1].lstrip("@")
        entity = await client.get_entity(username)
        try:
            await client(JoinChannelRequest(entity))
        except Exception:
            pass
    return await client.get_peer_id(entity)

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
        try:
            await call_py.leave_call(peer_id)
            await asyncio.sleep(0.4)
        except Exception:
            pass

        await call_py.play(
            peer_id,
            MediaStream(SILENCE_FILE, video_flags=MediaStream.Flags.IGNORE)
        )
        last_status = f"Order #{oid}: Joined {peer_id} as {fn} {ln}"
        return True
    except Exception as e:
        last_status = f"Order #{oid} Join Error: {type(e).__name__} -> {e}"
        return False

async def execute_order(session, order):
    global last_status
    oid  = order["id"]
    link = order["meeting_link"]
    qty  = int(order["quantity"])

    await session.post(CPANEL_API, data={
        "key": WORKER_SECRET, "action": "worker_update", "order_id": oid, "status": "In progress"
    }, ssl=False)

    remaining = qty
    ok_count  = 0
    batch     = max(1, len(workers))

    while remaining > 0:
        wave = min(remaining, batch)
        for client, call_py in get_cyclic_workers(wave):
            if await single_bot_join_stay(oid, client, call_py, link):
                ok_count += 1
            await asyncio.sleep(1.2)
        remaining -= wave
        if remaining > 0:
            await asyncio.sleep(2.5)

    final_st = "Completed" if ok_count > 0 else "Canceled"
    await session.post(CPANEL_API, data={
        "key": WORKER_SECRET, "action": "worker_update", "order_id": oid, "status": final_st
    }, ssl=False)
    if ok_count > 0:
        last_status = f"Order #{oid} Completed ({ok_count}/{qty} joined)"

async def poll_cpanel():
    global last_status
    await load_local_sessions()
    tick = 0
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=False)) as session:
        while True:
            # Every 30 seconds (6 ticks * 5s), sync newly uploaded .session files from frontend
            if tick % 6 == 0:
                await sync_sessions_from_cpanel(session)
            tick += 1

            try:
                async with session.get(f"{CPANEL_API}?action=worker_fetch&key={WORKER_SECRET}") as r:
                    raw = await r.text()
                    try:
                        data = await r.json(content_type=None)
                    except Exception:
                        data = None
                    if isinstance(data, dict):
                        for order in data.get("orders", []):
                            asyncio.create_task(execute_order(session, order))
                    else:
                        last_status = f"API Returned Non-JSON: {raw[:80]}"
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
    await web.TCPSite(runner, '0.0.0.0', int(os.environ.get("PORT", 10000))).start()
    await poll_cpanel()

if __name__ == "__main__":
    asyncio.run(main())
