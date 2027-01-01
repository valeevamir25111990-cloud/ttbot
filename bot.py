import os, re, time, tempfile, shutil, threading, subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import requests

TOKEN = "9220793080:AAFLIvia8GrnKz1h7-D_TMUx9M6X5zL-AGg"
AUDD  = "9113fb93c4a0dde66f47aac8ff5b8400"
API   = f"https://api.telegram.org/bot{TOKEN}"
FILE_API = f"https://api.telegram.org/file/bot{TOKEN}"
URL_RE = re.compile(r"https?://(?:www\.|vm\.|vt\.)?tiktok\.com/[^\s]+")

MENU = {
    "keyboard": [[{"text": "▶️ Старт"}]],
    "resize_keyboard": True,
    "is_persistent": True,
}

START_INLINE = {
    "inline_keyboard": [
        [{"text": "❓ Помощь", "callback_data": "help"},
         {"text": "ℹ️ О боте", "callback_data": "about"}],
        [{"text": "🎵 Пример", "callback_data": "example"}],
    ]
}


def get_updates(offset=None):
    try:
        r = requests.get(f"{API}/getUpdates", params={"timeout": 25, "offset": offset}, timeout=35)
        r.raise_for_status()
        return r.json().get("result", [])
    except Exception as e:
        print("getUpdates error:", e, flush=True); time.sleep(2); return []


def send(chat_id, text, reply_markup=None):
    try:
        payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                   "disable_web_page_preview": True}
        if reply_markup: payload["reply_markup"] = reply_markup
        requests.post(f"{API}/sendMessage", json=payload, timeout=20)
    except Exception as e:
        print("send error:", e, flush=True)


def answer_callback(cb_id, text=None, show_alert=False):
    try:
        payload = {"callback_query_id": cb_id, "show_alert": show_alert}
        if text: payload["text"] = text
        requests.post(f"{API}/answerCallbackQuery", json=payload, timeout=15)
    except Exception as e:
        print("callback error:", e, flush=True)


def send_audio(chat_id, path, caption="", title="Audio", performer="unknown", thumb_url=None):
    try:
        files = {"audio": (Path(path).name, open(path, "rb"), "audio/mpeg")}
        data = {"chat_id": chat_id, "title": title[:64],
                "performer": performer[:64], "caption": caption[:1024], "parse_mode": "HTML"}
        thumb = None
        if thumb_url:
            try:
                r = requests.get(thumb_url, timeout=20)
                if r.status_code == 200 and len(r.content) > 1000:
                    thumb = ("thumb.jpg", r.content, "image/jpeg")
                    files["thumbnail"] = thumb
            except Exception:
                pass
        requests.post(f"{API}/sendAudio", data=data, files=files, timeout=120)
        files["audio"][1].close()
    except Exception as e:
        print("sendAudio error:", e, flush=True)


def download_audio(url):
    d = Path(tempfile.mkdtemp(prefix="tt_"))
    cmd = ["yt-dlp", "--no-playlist", "--no-warnings", "-x", "--audio-format", "mp3",
           "-o", str(d / "audio.%(ext)s"), url]
    for attempt in range(2):
        try:
            subprocess.run(cmd, timeout=90, capture_output=True)
            files = list(d.glob("audio.*"))
            if files and files[0].stat().st_size > 1000:
                return files[0]
        except Exception as e:
            print("yt-dlp error:", e, flush=True); time.sleep(2)
    shutil.rmtree(d, ignore_errors=True)
    return None


def download_tg_file(file_id):
    try:
        r = requests.get(f"{API}/getFile", params={"file_id": file_id}, timeout=20).json()
        if not r.get("ok"): return None
        file_path = r["result"]["file_path"]
        d = Path(tempfile.mkdtemp(prefix="tg_"))
        out = d / Path(file_path).name
        resp = requests.get(f"{FILE_API}/{file_path}", timeout=120, stream=True)
        if resp.status_code != 200:
            shutil.rmtree(d, ignore_errors=True); return None
        with open(out, "wb") as f:
            for chunk in resp.iter_content(8192): f.write(chunk)
        return out
    except Exception as e:
        print("download_tg_file error:", e, flush=True); return None


def get_ffmpeg_bin():
    ff = shutil.which("ffmpeg")
    if ff: return ff
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as e:
        print("imageio_ffmpeg error:", e, flush=True); return None


def extract_audio(src: Path):
    ffmpeg_bin = get_ffmpeg_bin()
    if not ffmpeg_bin: return None
    out = src.parent / "audio.mp3"
    cmd = [ffmpeg_bin, "-y", "-i", str(src), "-vn", "-acodec", "libmp3lame",
           "-ab", "128k", "-ar", "44100", str(out)]
    try:
        subprocess.run(cmd, timeout=120, capture_output=True)
    except Exception as e:
        print("extract_audio error:", e, flush=True); return None
    return out if out.exists() and out.stat().st_size > 1000 else None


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
                        "album": res.get("album", ""), "url": res.get("song_link") or "",
                        "thumb": (res.get("spotify") or {}).get("album", {}).get("images", [{}])[0].get("url") if res.get("spotify") else None}
            return None
        except Exception as e:
            print(f"audd error ({attempt+1}):", e, flush=True); time.sleep(3)
    return None


def build_caption(track):
    if not track:
        return "🎵 <b>Аудио из видео</b>\n<i>трек не распознан</i>"
    lines = [
        "🎵 <b>" + track["title"] + "</b>",
        "👤 " + track["artist"],
    ]
    if track.get("album"):
        lines.append("💿 " + track["album"])
    lines.append("──────────────")
    if track.get("url"):
        lines.append(f"🔗 <a href=\"{track['url']}\">Открыть в сервисе</a>")
    return "\n".join(lines)


def process_audio(chat_id, audio_path):
    send(chat_id, "🎧 <i>Слушаю...</i>")
    track = recognize(audio_path)
    title = track["title"] if track else "Аудио"
    artist = track["artist"] if track else "unknown"
    caption = build_caption(track)
    thumb = track.get("thumb") if track else None
    send(chat_id, "📤 <i>Отправляю mp3...</i>")
    send_audio(chat_id, audio_path, caption, title, artist, thumb_url=thumb)
    shutil.rmtree(audio_path.parent, ignore_errors=True)


def handle(message):
    chat_id = message["chat"]["id"]
    text = message.get("text", "") or ""

    if text.startswith("/start") or text.startswith("/help") or text == "▶️ Старт":
        send(
            chat_id,
            "👋 <b>Привет!</b>\n\n"
            "🎵 Пришли <b>ссылку на TikTok</b>\n"
            "📹 или <b>видео/аудио-файл</b>\n\n"
            "<i>Найду трек, который звучит на фоне, и пришлю mp3.</i>",
            reply_markup=MENU,
        )
        send(chat_id, "Выбери действие 👇", reply_markup=START_INLINE)
        return

    m = URL_RE.search(text)
    if m:
        send(chat_id, "⏳ <i>Скачиваю аудио...</i>")
        mp3 = download_audio(m.group(0).strip())
        if not mp3:
            send(chat_id, "❌ <b>Не удалось получить аудио</b>\nПопробуй другую ссылку.")
            return
        process_audio(chat_id, mp3)
        return

    media = None
    if "video" in message: media = message["video"]
    elif "document" in message: media = message["document"]
    elif "audio" in message: media = message["audio"]

    if media:
        send(chat_id, "⏳ <i>Скачиваю файл...</i>")
        f = download_tg_file(media["file_id"])
        if not f:
            send(chat_id, "❌ <b>Не удалось скачать файл</b>")
            return
        if f.suffix.lower() in (".mp3", ".ogg", ".m4a", ".wav"):
            process_audio(chat_id, f); return
        send(chat_id, "🎬 <i>Вытаскиваю звук...</i>")
        audio = extract_audio(f)
        if not audio:
            shutil.rmtree(f.parent, ignore_errors=True)
            send(chat_id, "❌ <b>Не удалось вытащить звук</b>")
            return
        process_audio(chat_id, audio); return

    send(chat_id, "Пришли <b>ссылку TikTok</b> или <b>видео/аудио-файл</b>.")


def handle_callback(cq):
    data = cq.get("data")
    chat_id = cq["message"]["chat"]["id"]
    answer_callback(cq["id"])
    if data == "help":
        send(chat_id, "❓ <b>Помощь</b>\n\n"
             "1. Скопируй ссылку на видео TikTok\n"
             "2. Пришли её сюда\n"
             "3. Дождись mp3 и названия трека\n\n"
             "Можно также кидать <b>видео/аудио-файл</b>.")
    elif data == "about":
        send(chat_id, "ℹ️ <b>О боте</b>\n\n"
             "Бот распознаёт музыку из TikTok и видеофайлов.\n"
             "Работает 24/7 на облаке.\n\n"
             "<i>spectral · TRIUMPH</i>")
    elif data == "example":
        send(chat_id, "🎵 <b>Пример</b>\n\n"
             "Кинь любую ссылку вида:\n"
             "<code>https://www.tiktok.com/@user/video/1234567890</code>\n\n"
             "или видеофайл — я пришлю трек.")


def bot_loop():
    offset = None
    print("Бот запущен", flush=True)
    while True:
        try:
            for u in get_updates(offset):
                offset = u["update_id"] + 1
                if "message" in u: handle(u["message"])
                elif "callback_query" in u: handle_callback(u["callback_query"])
        except Exception as e:
            print("loop error:", e, flush=True); time.sleep(2)


class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass


def main():
    if not TOKEN:
        print("Нет BOT_TOKEN"); return
    threading.Thread(target=bot_loop, daemon=True).start()
    port = int(os.environ.get("PORT", "10000"))
    HTTPServer(("0.0.0.0", port), Health).serve_forever()


if __name__ == "__main__":
    main()
