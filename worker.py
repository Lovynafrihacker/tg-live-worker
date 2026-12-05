import os
import glob
import asyncio
import aiohttp
from aiohttp import web
from telethon import TelegramClient
from telethon.tl.functions.channels import JoinChannelRequest
from telethon.tl.functions.messages import ImportChatInviteRequest
from pytgcalls import PyTgCalls
from pytgcalls.types import MediaStream

# ================= CONFIG =================
API_ID = 33158351
API_HASH = "806b779947fe00bbfbd74ce26d7a7d03"
CPANEL_API = "https://telegrambot.us.cc/api.php"
WORKER_SECRET = "WORKER_SECRET_999"
HOLD_SECONDS = 1800
# ==========================================

workers = []

async def load_workers():
    session_files = glob.glob("sessions/*.session")
    print(f"[*] Found session files: {session_files}")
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
        await client(JoinChannelRequest(entity))
        return entity.id

async def single_bot_view(client, call_py, link, duration):
    try:
        chat_id = await join_target(client, link)
        await call_py.play(
            chat_id,
            MediaStream(
                "https://github.com/anars/blank-audio/blob/master/10-seconds-of-silence.mp3?raw=true",
                video_flags=MediaStream.Flags.IGNORE
            )
        )
        print(f"[+] Bot joined call in {chat_id}")
        await asyncio.sleep(duration)
        await call_py.leave_call(chat_id)
    except Exception as e:
        print(f"[!] View Error: {e}")

async def execute_order(session, order):
    oid = order["id"]
    link = order["meeting_link"]
    qty = int(order["quantity"])
    print(f"[*] Executing Order #{oid} -> {link} ({qty} views)")

    await session.post(CPANEL_API, data={
        "key": WORKER_SECRET, "action": "worker_update", "order_id": oid, "status": "In progress"
    }, ssl=False)

    selected = workers[:qty]
    tasks = []
    for client, call_py in selected:
        tasks.append(asyncio.create_task(single_bot_view(client, call_py, link, HOLD_SECONDS)))
        await asyncio.sleep(1.5)

    await asyncio.gather(*tasks)

    await session.post(CPANEL_API, data={
        "key": WORKER_SECRET, "action": "worker_update", "order_id": oid, "status": "Completed"
    }, ssl=False)
    print(f"[+] Order #{oid} Completed ({len(selected)} views)")

async def poll_cpanel():
    await load_workers()
    print(f"[*] Engine Running | Total Bots Ready: {len(workers)}")

    connector = aiohttp.TCPConnector(ssl=False)
    async with aiohttp.ClientSession(connector=connector) as session:
        while True:
            try:
                async with session.get(f"{CPANEL_API}?action=worker_fetch&key={WORKER_SECRET}") as r:
                    text = await r.text()
                    data = await r.json(content_type=None)
                    orders = data.get("orders", [])
                    if orders:
                        print(f"[*] Fetched {len(orders)} pending orders")
                    for order in orders:
                        asyncio.create_task(execute_order(session, order))
            except Exception as e:
                print(f"[!] Poll Error: {e}")
            await asyncio.sleep(5)

async def health_check(request):
    return web.Response(text=f"Lavi Live Worker Active | Bots: {len(workers)}")

async def main():
    app = web.Application()
    app.router.add_get('/', health_check)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, '0.0.0.0', port)
    await site.start()
    print(f"[*] Web Health Server listening on port {port}")
    await poll_cpanel()

if __name__ == "__main__":
    asyncio.run(main())
