import os, re, time, tempfile, shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import requests
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "").strip()
AUDD  = os.getenv("AUDD_TOKEN", "").strip()
API   = f"https://api.telegram.org/bot{TOKEN}"
URL_RE = re.compile(r"https?://(?:www\.|vm\.|vt\.)?tiktok\.com/[^\s]+")

POOL = ThreadPoolExecutor(max_workers=4)


def get_updates(offset=None):
    try:
        r = requests.get(
            f"{API}/getUpdates",
            params={"timeout": 20, "offset": offset},
            timeout=25,
        )
        r.raise_for_status()
        return r.json().get("result", [])
    except Exception as e:
        print("getUpdates error:", e)
        time.sleep(3)
        return []


def send(chat_id, text):
    try:
        requests.post(
            f"{API}/sendMessage",
            json={"chat_id": chat_id, "text": text, "parse_mode": "HTML",
                  "disable_web_page_preview": True},
            timeout=20,
        )
    except Exception as e:
        print("send error:", e)


def send_audio(chat_id, path, title="TikTok audio", performer="unknown"):
    try:
        with open(path, "rb") as f:
            requests.post(
                f"{API}/sendAudio",
                data={"chat_id": chat_id, "title": title[:64], "performer": performer[:64]},
                files={"audio": (Path(path).name, f, "audio/mpeg")},
                timeout=120,
            )
    except Exception as e:
        print("sendAudio error:", e)


def tikwm_audio_url(url):
    try:
        r = requests.post(
            "https://www.tikwm.com/api/",
            data={"url": url, "hd": 1},
            timeout=25,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        j = r.json()
        if j.get("code") == 0 and j.get("data"):
            music = j["data"].get("music")
            if music:
                if music.startswith("/"):
                    music = "https://www.tikwm.com" + music
                return music
    except Exception as e:
        print("tikwm error:", e)
    return None


def recognize_url(audio_url):
    if not AUDD or not audio_url:
        return None
    for attempt in range(3):
        try:
            r = requests.post(
                "https://api.audd.io/",
                data={"api_token": AUDD, "url": audio_url, "return": "apple_music,spotify"},
                timeout=60,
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
            print(f"audd url error (try {attempt+1}):", e)
            time.sleep(2)
    return None


def download_to(url, dest):
    try:
        r = requests.get(url, timeout=60, headers={"User-Agent": "Mozilla/5.0"})
        if r.status_code == 200 and len(r.content) > 1000:
            Path(dest).write_bytes(r.content)
            return True
    except Exception as e:
        print("download error:", e)
    return False


def handle(message):
    chat_id = message["chat"]["id"]
    text = message.get("text", "") or ""

    if text.startswith("/start") or text.startswith("/help"):
        send(chat_id, "Пришли ссылку на видео TikTok — найду трек и пришлю mp3.")
        return

    m = URL_RE.search(text)
    if not m:
        send(chat_id, "Не вижу ссылку TikTok.")
        return

    send(chat_id, "⏳ Получаю аудио...")
    audio_url = tikwm_audio_url(m.group(0).strip())
    if not audio_url:
        send(chat_id, "❌ Не удалось получить аудио.")
        return

    send(chat_id, "🎧 Распознаю трек...")
    d = Path(tempfile.mkdtemp(prefix="tt_"))
    mp3_path = d / "audio.mp3"

    fut_track = POOL.submit(recognize_url, audio_url)
    fut_dl = POOL.submit(download_to, audio_url, mp3_path)

    track = fut_track.result()
    ok = fut_dl.result()

    if not ok:
        send(chat_id, "❌ Не удалось скачать mp3.")
        shutil.rmtree(d, ignore_errors=True)
        return

    title = track["title"] if track else "TikTok audio"
    artist = track["artist"] if track else "unknown"

    send(chat_id, "📤 Отправляю mp3...")
    send_audio(chat_id, mp3_path, title, artist)

    if track:
        msg = f"🎵 <b>{track['title']}</b>\nИсполнитель: {track['artist']}"
        if track.get("album"):
            msg += f"\nАльбом: {track['album']}"
        if track.get("url"):
            msg += f"\n<a href=\"{track['url']}\">Открыть в сервисе</a>"
        send(chat_id, msg)
    else:
        send(chat_id, "😔 Трек не распознан, но mp3 выше.")

    shutil.rmtree(d, ignore_errors=True)


def main():
    if not TOKEN:
        print("Нет BOT_TOKEN в .env"); return
    offset = None
    print("Бот запущен")
    while True:
        try:
            updates = get_updates(offset)
            for u in updates:
                offset = u["update_id"] + 1
                if "message" in u:
                    POOL.submit(handle, u["message"])
        except Exception as e:
            print("loop error:", e)
            time.sleep(3)


if __name__ == "__main__":
    main()
