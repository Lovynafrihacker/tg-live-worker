from flask import Flask, request, render_template_string
from telethon import TelegramClient
from telethon.sessions import StringSession
import asyncio

app = Flask(__name__)
API_ID = 33158351
API_HASH = "806b779947fe00bbfbd74ce26d7a7d03"

pending = {}

HTML = """
<!DOCTYPE html>
<html>
<head><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lavi Session Generator</title>
<style>
  body { background:#0b0f19; color:#fff; font-family:sans-serif; padding:20px; }
  .box { max-width:450px; margin:auto; background:#131b2e; padding:20px; border-radius:10px; border:1px solid #1e293b; }
  input, button { width:100%; padding:12px; margin:8px 0; border-radius:6px; border:none; box-sizing:border-box; }
  input { background:#0f172a; color:#fff; border:1px solid #334155; }
  button { background:#0284c7; color:#fff; font-weight:bold; cursor:pointer; }
  textarea { width:100%; height:130px; background:#0f172a; color:#4ade80; padding:10px; border-radius:6px; border:1px solid #334155; }
</style>
</head>
<body>
<div class="box">
  <h3>🔑 Lavi Telegram Session Generator</h3>
  {% if step == 'phone' %}
  <form method="POST">
    <input type="hidden" name="step" value="send_otp">
    <input type="text" name="phone" placeholder="+919876543210" required>
    <button type="submit">Send OTP</button>
  </form>
  {% elif step == 'otp' %}
  <form method="POST">
    <input type="hidden" name="step" value="verify_otp">
    <input type="hidden" name="phone" value="{{ phone }}">
    <input type="text" name="code" placeholder="Enter Telegram OTP" required>
    <input type="password" name="pwd" placeholder="2FA Password (if enabled)">
    <button type="submit">Generate Session String</button>
  </form>
  {% elif step == 'done' %}
  <p style="color:#38bdf8;">Copy & save this Session String:</p>
  <textarea readonly>{{ session_str }}</textarea>
  <br><br>
  <a href="/" style="color:#4ade80; text-decoration:none; font-weight:bold;">+ Generate Another Account</a>
  {% endif %}
  {% if error %}<p style="color:#f87171;">{{ error }}</p>{% endif %}
</div>
</body>
</html>
"""

@app.route("/", methods=["GET", "POST"])
def index():
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    
    if request.method == "POST":
        step = request.form.get("step")
        phone = request.form.get("phone").strip()
        try:
            if step == "send_otp":
                client = TelegramClient(StringSession(), API_ID, API_HASH)
                loop.run_until_complete(client.connect())
                sent = loop.run_until_complete(client.send_code_request(phone))
                pending[phone] = (client, sent.phone_code_hash)
                return render_template_string(HTML, step="otp", phone=phone)
            elif step == "verify_otp":
                code = request.form.get("code").strip()
                pwd = request.form.get("pwd", "").strip()
                client, code_hash = pending[phone]
                try:
                    loop.run_until_complete(client.sign_in(phone, code, phone_code_hash=code_hash))
                except Exception:
                    if pwd:
                        loop.run_until_complete(client.sign_in(password=pwd))
                    else:
                        raise
                s_str = client.session.save()
                loop.run_until_complete(client.disconnect())
                del pending[phone]
                return render_template_string(HTML, step="done", session_str=s_str)
        except Exception as e:
            return render_template_string(HTML, step="phone", error=str(e))
    return render_template_string(HTML, step="phone")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
