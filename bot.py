import os, re, time, tempfile, shutil, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import requests

TOKEN = "9220793080:AAFLIvia8GrnKz1h7-D_TMUx9M6X5zL-AGg"
AUDD  = "9113fb93c4a0dde66f47aac8ff5b8400"
API   = f"https://api.telegram.org/bot{TOKEN}"
URL_RE = re.compile(r"https?://(?:www\.|vm\.|vt\.)?tiktok\.com/[^\s]+")

def get_updates(offset=None):
    try:
        r = requests.get(f"{API}/getUpdates", params={"timeout": 25, "offset": offset}, timeout=35)
        r.raise_for_status()
        return r.json().get("result", [])
    except Exception as e:
        print("getUpdates error:", e); time.sleep(2); return []

def send(chat_id, text):
    try:
        requests.post(f"{API}/sendMessage", json={"chat_id": chat_id, "text": text,
            "parse_mode": "HTML", "disable_web_page_preview": True}, timeout=20)
    except Exception as e:
        print("send error:", e)

def send_audio(chat_id, path, caption="", title="TikTok audio", performer="unknown"):
    try:
        with open(path, "rb") as f:
            requests.post(f"{API}/sendAudio", data={"chat_id": chat_id, "title": title[:64],
                "performer": performer[:64], "caption": caption[:1024], "parse_mode": "HTML"},
                files={"audio": (Path(path).name, f, "audio/mpeg")}, timeout=120)
    except Exception as e:
        print("sendAudio error:", e)

def tikwm_audio_url(url):
    try:
        r = requests.post("https://www.tikwm.com/api/", data={"url": url, "hd": 1},
                          timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        j = r.json()
        if j.get("code") == 0 and j.get("data"):
            m = j["data"].get("music")
            if m:
                return "https://www.tikwm.com" + m if m.startswith("/") else m
    except Exception as e:
        print("tikwm error:", e)
    return None

def recognize(audio_path):
    if not AUDD: return None
    for attempt in range(3):
        try:
            with open(audio_path, "rb") as f:
                r = requests.post("https://api.audd.io/",
                    data={"api_token": AUDD, "return": "apple_music,spotify"},
                    files={"file": f}, timeout=90)
            j = r.json()
            if j.get("status") == "success" and j.get("result"):
                res = j["result"]
                return {"title": res.get("title", "—"), "artist": res.get("artist", "—"),
                        "album": res.get("album", ""), "url": res.get("song_link") or ""}
            return None
        except Exception as e:
            print(f"audd error ({attempt+1}):", e); time.sleep(3)
    return None

def download(url, dest):
    for attempt in range(3):
        try:
            r = requests.get(url, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code == 200 and len(r.content) > 1000:
                Path(dest).write_bytes(r.content); return True
        except Exception as e:
            print(f"download error ({attempt+1}):", e); time.sleep(2)
    return False

def handle(message):
    chat_id = message["chat"]["id"]
    text = message.get("text", "") or ""
    if text.startswith("/start") or text.startswith("/help"):
        send(chat_id, "Пришли ссылку на видео TikTok — найду трек и пришлю mp3."); return
    m = URL_RE.search(text)
    if not m:
        send(chat_id, "Не вижу ссылку TikTok."); return

    send(chat_id, "⏳ Получаю аудио...")
    audio_url = tikwm_audio_url(m.group(0).strip())
    if not audio_url:
        send(chat_id, "❌ Не удалось получить аудио."); return

    d = Path(tempfile.mkdtemp(prefix="tt_"))
    mp3 = d / "audio.mp3"
    send(chat_id, "🎧 Скачиваю и распознаю...")
    if not download(audio_url, mp3):
        send(chat_id, "❌ Не удалось скачать mp3."); shutil.rmtree(d, ignore_errors=True); return

    track = recognize(mp3)
    title = track["title"] if track else "TikTok audio"
    artist = track["artist"] if track else "unknown"
    caption = f"🎵 <b>{title}</b>\nИсполнитель: {artist}"
    if track and track.get("album"): caption += f"\nАльбом: {track['album']}"
    if track and track.get("url"): caption += f"\n<a href=\"{track['url']}\">Открыть</a>"

    send(chat_id, "📤 Отправляю mp3...")
    send_audio(chat_id, mp3, caption, title, artist)
    shutil.rmtree(d, ignore_errors=True)

def bot_loop():
    offset = None
    print("Бот запущен")
    while True:
        try:
            for u in get_updates(offset):
                offset = u["update_id"] + 1
                if "message" in u: handle(u["message"])
        except Exception as e:
            print("loop error:", e); time.sleep(2)

class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")
    def log_message(self, *a):
        pass

def main():
    if not TOKEN:
        print("Нет BOT_TOKEN"); return
    threading.Thread(target=bot_loop, daemon=True).start()
    port = int(os.environ.get("PORT", "10000"))
    HTTPServer(("0.0.0.0", port), Health).serve_forever()

if __name__ == "__main__":
    main()
