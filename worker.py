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
active_orders   = set()
last_status     = "Initializing..."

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
        # Ek baar startup par Indian naam set kar do (order ke waqt delay nahi hoga)
        try:
            await client(UpdateProfileRequest(
                first_name=random.choice(FIRST_NAMES),
                last_name=random.choice(LAST_NAMES)
            ))
        except Exception:
            pass
        call_py = PyTgCalls(client)
        await call_py.start()
        workers.append((client, call_py, os.path.basename(path)))
        loaded_sessions.add(path)
        last_status = f"Ready | Active Bots: {len(workers)}"
    except Exception as e:
        last_status = f"Load Error ({os.path.basename(path)}): {e}"

async def load_local_sessions():
    ensure_silence_file()
    tasks = [load_single_session(p) for p in sorted(glob.glob(f"{SESSIONS_DIR}/*.session"))]
    if tasks:
        await asyncio.gather(*tasks)
    last_status = f"Ready | Active Bots: {len(workers)}"

async def sync_sessions_from_cpanel(session):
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

async def fast_join(client, call_py, sname, link):
    try:
        peer_id = await resolve_peer(client, link)
        await call_py.play(
            peer_id,
            MediaStream(SILENCE_FILE, video_flags=MediaStream.Flags.IGNORE)
        )
        return True, None
    except Exception as e:
        return False, f"{sname}: {type(e).__name__} -> {e}"

async def execute_order(session, order):
    global last_status
    oid  = order["id"]
    if oid in active_orders:
        return
    active_orders.add(oid)

    link = order["meeting_link"]
    qty  = int(order["quantity"])

    try:
        await session.post(CPANEL_API, data={
            "key": WORKER_SECRET, "action": "worker_update", "order_id": oid, "status": "In progress"
        }, ssl=False)

        # Sirf unique active bots hi join honge (ek account = 1 real view)
        selected = workers[:min(qty, len(workers))]
        if not selected:
            last_status = f"Order #{oid}: No active sessions loaded!"
            await session.post(CPANEL_API, data={
                "key": WORKER_SECRET, "action": "worker_update", "order_id": oid, "status": "Canceled"
            }, ssl=False)
            return

        # Sabhi bots ko ek saath PARALLEL fire karo
        results = await asyncio.gather(*[fast_join(c, p, s, link) for c, p, s in selected])
        ok_count = sum(1 for ok, _ in results if ok)
        errors   = [err for ok, err in results if not ok and err]

        if ok_count > 0:
            final_st = "Completed"
            last_status = f"Order #{oid}: Joined {ok_count}/{len(selected)} (Req: {qty}, Available: {len(workers)})"
        else:
            final_st = "Canceled"
            last_status = f"Order #{oid} Failed: {errors[0] if errors else 'Unknown error'}"

        await session.post(CPANEL_API, data={
            "key": WORKER_SECRET, "action": "worker_update", "order_id": oid, "status": final_st
        }, ssl=False)
    finally:
        active_orders.discard(oid)

async def poll_cpanel():
    global last_status
    await load_local_sessions()
    tick = 0
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=False)) as session:
        while True:
            if tick % 15 == 0:  # Har 30 second mein nayi .session files sync
                await sync_sessions_from_cpanel(session)
            tick += 1

            try:
                async with session.get(f"{CPANEL_API}?action=worker_fetch&key={WORKER_SECRET}") as r:
                    data = await r.json(content_type=None)
                    if isinstance(data, dict):
                        for order in data.get("orders", []):
                            asyncio.create_task(execute_order(session, order))
            except Exception as e:
                last_status = f"Poll Error: {e}"
            await asyncio.sleep(2)  # Fast 2-second polling

async def health_check(request):
    return web.Response(text=f"LaviLive Turbo | Bots: {len(workers)} | Status: {last_status}")

async def main():
    app = web.Application()
    app.router.add_get('/', health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, '0.0.0.0', int(os.environ.get("PORT", 10000))).start()
    await poll_cpanel()

if __name__ == "__main__":
    asyncio.run(main())
