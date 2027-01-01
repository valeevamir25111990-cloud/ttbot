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


def send_audio(chat_id, path, caption="", title="Audio", performer="unknown"):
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
                return files[0]
        except Exception as e:
            print("yt-dlp error:", e, flush=True)
            time.sleep(2)
    shutil.rmtree(d, ignore_errors=True)
    return None


def download_tg_file(file_id):
    try:
        r = requests.get(
            f"{API}/getFile",
            params={"file_id": file_id},
            timeout=20,
        ).json()
        if not r.get("ok"):
            print("getFile error:", r, flush=True)
            return None

        file_path = r["result"]["file_path"]
        url = f"{FILE_API}/{file_path}"
        d = Path(tempfile.mkdtemp(prefix="tg_"))
        out = d / Path(file_path).name

        resp = requests.get(url, timeout=120, stream=True)
        if resp.status_code != 200:
            shutil.rmtree(d, ignore_errors=True)
            return None

        with open(out, "wb") as f:
            for chunk in resp.iter_content(8192):
                f.write(chunk)
        return out
    except Exception as e:
        print("download_tg_file error:", e, flush=True)
        return None


def get_ffmpeg_bin():
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as e:
        print("imageio_ffmpeg error:", e, flush=True)
        return None


def extract_audio(src: Path):
    ffmpeg_bin = get_ffmpeg_bin()
    if not ffmpeg_bin:
        print("ffmpeg not found", flush=True)
        return None

    out = src.parent / "audio.mp3"
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(src),
        "-vn",
        "-acodec",
        "libmp3lame",
        "-ab",
        "128k",
        "-ar",
        "44100",
        str(out),
    ]
    try:
        subprocess.run(cmd, timeout=120, capture_output=True)
    except Exception as e:
        print("extract_audio error:", e, flush=True)
        return None

    if out.exists() and out.stat().st_size > 1000:
        return out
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


def process_audio(chat_id, audio_path):
    send(chat_id, "🎧 Распознаю трек...")
    track = recognize(audio_path)

    title = track["title"] if track else "Аудио"
    artist = track["artist"] if track else "unknown"
    caption = f"🎵 <b>{title}</b>\nИсполнитель: {artist}"
    if track and track.get("album"):
        caption += f"\nАльбом: {track['album']}"
    if track and track.get("url"):
        caption += f"\n<a href=\"{track['url']}\">Открыть</a>"

    send(chat_id, "📤 Отправляю mp3...")
    send_audio(chat_id, audio_path, caption, title, artist)
    shutil.rmtree(audio_path.parent, ignore_errors=True)


def handle(message):
    chat_id = message["chat"]["id"]
    text = message.get("text", "") or ""

    if text.startswith("/start") or text.startswith("/help") or text == "▶️ Старт":
        send(
            chat_id,
            "Привет! Пришли ссылку TikTok или видео/аудио-файл — найду трек на фоне.",
            reply_markup=MENU,
        )
        return

    m = URL_RE.search(text)
    if m:
        send(chat_id, "⏳ Скачиваю аудио...")
        mp3 = download_audio(m.group(0).strip())
        if not mp3:
            send(chat_id, "❌ Не удалось получить аудио.")
            return
        process_audio(chat_id, mp3)
        return

    media = None
    if "video" in message:
        media = message["video"]
    elif "document" in message:
        media = message["document"]
    elif "audio" in message:
        media = message["audio"]

    if media:
        send(chat_id, "⏳ Скачиваю файл...")
        f = download_tg_file(media["file_id"])
        if not f:
            send(chat_id, "❌ Не удалось скачать файл.")
            return

        if f.suffix.lower() in (".mp3", ".ogg", ".m4a", ".wav"):
            process_audio(chat_id, f)
            return

        send(chat_id, "🎬 Вытаскиваю звук...")
        audio = extract_audio(f)
        if not audio:
            shutil.rmtree(f.parent, ignore_errors=True)
            send(chat_id, "❌ Не удалось вытащить звук из видео.")
            return
        shutil.rmtree(f.parent, ignore_errors=True)
        process_audio(chat_id, audio)
        return

    send(chat_id, "Пришли ссылку TikTok или видео/аудио-файл — найду трек.")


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
