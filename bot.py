import os, re, time, tempfile, shutil, threading, subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import requests

TOKEN = "9220793080:AAFLIvia8GrnKz1h7-D_TMUx9M6X5zL-AGg"
AUDD  = "9113fb93c4a0dde66f47aac8ff5b8400"
API   = f"https://api.telegram.org/bot{TOKEN}"
URL_RE = re.compile(r"https?://(?:www\.|vm\.|vt\.)?tiktok\.com/[^\s]+")

MENU = {
    "keyboard": [
        [{"text": "▶️ Старт"}],
    ],
    "resize_keyboard": True,
    "is_persistent": True,
}


def get_updates(offset=None):
    try:
        r = requests.get(
            f"{API}/getUpdates",
            params={"timeout": 25, "offset": offset},
            timeout=35,
        )
        r.raise_for_status()
        return r.json().get("result", [])
    except Exception as e:
        print("getUpdates error:", e, flush=True)
        time.sleep(2)
        return []


def send(chat_id, text, reply_markup=None):
    try:
        payload = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        requests.post(f"{API}/sendMessage", json=payload, timeout=20)
    except Exception as e:
        print("send error:", e, flush=True)


def send_audio(chat_id, path, caption="", title="TikTok audio", performer="unknown"):
    try:
        with open(path, "rb") as f:
            requests.post(
                f"{API}/sendAudio",
                data={
                    "chat_id": chat_id,
                    "title": title[:64],
                    "performer": performer[:64],
                    "caption": caption[:1024],
                    "parse_mode": "HTML",
                },
                files={"audio": (Path(path).name, f, "audio/mpeg")},
                timeout=120,
            )
    except Exception as e:
        print("sendAudio error:", e, flush=True)


def download_audio(url):
    d = Path(tempfile.mkdtemp(prefix="tt_"))
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "--no-warnings",
        "-x",
        "--audio-format",
        "mp3",
        "-o",
        str(d / "audio.%(ext)s"),
        url,
    ]
    for attempt in range(2):
        try:
            subprocess.run(cmd, timeout=90, capture_output=True)
            files = list(d.glob("audio.*"))
            if files and files[0].stat().st_size > 1000:
                print("downloaded:", files[0].name, files[0].stat().st_size, flush=True)
                return files[0]
        except Exception as e:
            print("yt-dlp error:", e, flush=True)
            time.sleep(2)
    shutil.rmtree(d, ignore_errors=True)
    return None


def recognize(audio_path):
    if not AUDD:
        return None
    for attempt in range(3):
        try:
            with open(audio_path, "rb") as f:
                r = requests.post(
                    "https://api.audd.io/",
                    data={"api_token": AUDD, "return": "apple_music,spotify"},
                    files={"file": f},
                    timeout=90,
                )
            j = r.json()
            if j.get("status") == "success" and j.get("result"):
                res = j["result"]
                return {
                    "title": res.get("title", "—"),
                    "artist": res.get("artist", "—"),
                    "album": res.get("album", ""),
                    "url": res.get("song_link") or "",
                }
            return None
        except Exception as e:
            print(f"audd error ({attempt+1}):", e, flush=True)
            time.sleep(3)
    return None


def handle(message):
    chat_id = message["chat"]["id"]
    text = message.get("text", "") or ""

    if text.startswith("/start") or text.startswith("/help") or text == "▶️ Старт":
        send(
            chat_id,
            "Привет! Пришли ссылку на видео TikTok — найду трек и пришлю mp3.",
            reply_markup=MENU,
        )
        return

    m = URL_RE.search(text)
    if not m:
        send(chat_id, "Не вижу ссылку TikTok. Пришли ссылку или нажми кнопку «▶️ Старт».")
        return

    send(chat_id, "⏳ Скачиваю аудио...")
    mp3 = download_audio(m.group(0).strip())
    if not mp3:
        send(chat_id, "❌ Не удалось получить аудио.")
        return

    send(chat_id, "🎧 Распознаю трек...")
    track = recognize(mp3)

    title = track["title"] if track else "TikTok audio"
    artist = track["artist"] if track else "unknown"
    caption = f"🎵 <b>{title}</b>\nИсполнитель: {artist}"
    if track and track.get("album"):
        caption += f"\nАльбом: {track['album']}"
    if track and track.get("url"):
        caption += f"\n<a href=\"{track['url']}\">Открыть</a>"

    send(chat_id, "📤 Отправляю mp3...")
    send_audio(chat_id, mp3, caption, title, artist)
    shutil.rmtree(mp3.parent, ignore_errors=True)


def bot_loop():
    offset = None
    print("Бот запущен", flush=True)
    while True:
        try:
            for u in get_updates(offset):
                offset = u["update_id"] + 1
                if "message" in u:
                    handle(u["message"])
        except Exception as e:
            print("loop error:", e, flush=True)
            time.sleep(2)


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        pass


def main():
    if not TOKEN:
        print("Нет BOT_TOKEN")
        return
    threading.Thread(target=bot_loop, daemon=True).start()
    port = int(os.environ.get("PORT", "10000"))
    HTTPServer(("0.0.0.0", port), Health).serve_forever()


if __name__ == "__main__":
    main()
