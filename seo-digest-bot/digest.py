"""
Щотижневий SEO-дайджест у Telegram-канал.

Що робить:
  1. Збирає статті за останні 7 днів з RSS провідних SEO-видань.
  2. Відбирає 10 найважливіших новин (через Claude API, а якщо ключа немає —
     за простою оцінкою за ключовими словами та джерелом).
  3. Пише до кожної новини 1–2 речення українською.
  4. Публікує дайджест у канал через Telegram Bot API.

Змінні оточення:
  TELEGRAM_BOT_TOKEN   — токен бота від @BotFather (обов'язково)
  TELEGRAM_CHAT_ID     — id каналу, напр. -1001234567890 (обов'язково)
  ANTHROPIC_API_KEY    — ключ Claude API (необов'язково; без нього —
                         відбір за ключовими словами + переклад Google Translate)
  NO_TRANSLATE=1       — вимкнути автопереклад
  CLAUDE_MODEL         — модель, за замовчуванням claude-sonnet-5-5
  FORCE_RUN=1          — опублікувати зараз, без перевірки «понеділок 08:00»
  DRY_RUN=1            — лише вивести повідомлення в консоль, не надсилати
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import feedparser
import requests

from cover import make_banner

KYIV = ZoneInfo("Europe/Kyiv")
DAYS_BACK = 7
TOP_N = 10
TG_LIMIT = 4096

# Джерело: (назва, URL RSS, вага джерела)
FEEDS = [
    ("Google Search Central", "https://developers.google.com/search/blog/feed.xml", 3.0),
    ("Search Engine Land", "https://searchengineland.com/feed", 2.0),
    ("Search Engine Journal", "https://www.searchenginejournal.com/feed/", 2.0),
    ("Search Engine Roundtable", "https://www.seroundtable.com/index.xml", 2.0),
    ("Google The Keyword (Search)", "https://blog.google/products/search/rss/", 2.5),
    ("Bing Webmaster Blog", "https://blogs.bing.com/webmaster/feed", 1.5),
    ("Ahrefs Blog", "https://ahrefs.com/blog/feed/", 1.0),
    ("Moz Blog", "https://moz.com/posts/rss/blog", 1.0),
]

# Слова, що зазвичай позначають справді важливі новини
KEYWORDS = {
    "core update": 5, "algorithm": 3, "update": 1.5, "ranking": 2, "spam": 2,
    "ai overview": 4, "ai mode": 4, "gemini": 2, "chatgpt": 2, "llm": 1.5,
    "search console": 3, "google": 1, "bing": 1, "indexing": 2, "crawl": 1.5,
    "structured data": 2, "schema": 1.5, "rich result": 2, "serp": 1.5,
    "e-e-a-t": 2, "helpful content": 3, "core web vitals": 2, "deprecat": 2,
    "lawsuit": 2, "antitrust": 2, "local": 1, "discover": 1.5, "news": 0.5,
}

UA = "Mozilla/5.0 (SEO digest bot; +https://t.me)"


# ---------- збір ----------

def fetch_entries() -> list[dict]:
    since = datetime.now(timezone.utc) - timedelta(days=DAYS_BACK)
    items, seen = [], set()
    for source, url, weight in FEEDS:
        try:
            resp = requests.get(url, headers={"User-Agent": UA}, timeout=25)
            resp.raise_for_status()
            feed = feedparser.parse(resp.content)
        except Exception as exc:  # одне недоступне джерело не зупиняє дайджест
            print(f"[warn] {source}: {exc}", file=sys.stderr)
            continue
        for e in feed.entries:
            t = e.get("published_parsed") or e.get("updated_parsed")
            if not t:
                continue
            published = datetime.fromtimestamp(time.mktime(t), tz=timezone.utc)
            if published < since:
                continue
            title = html.unescape(e.get("title", "")).strip()
            key = re.sub(r"\W+", " ", title.lower()).strip()
            if not title or key in seen:
                continue
            seen.add(key)
            summary = re.sub(r"<[^>]+>", " ", e.get("summary", ""))
            summary = re.sub(r"\s+", " ", html.unescape(summary)).strip()[:500]
            items.append({
                "source": source, "weight": weight, "title": title,
                "link": e.get("link", ""), "summary": summary,
                "published": published.isoformat(),
            })
    print(f"[info] зібрано {len(items)} статей", file=sys.stderr)
    return items


def heuristic_score(item: dict) -> float:
    text = f"{item['title']} {item['summary']}".lower()
    score = item["weight"]
    for kw, w in KEYWORDS.items():
        if kw in text:
            score += w
    return score


# ---------- відбір і опис ----------

def pick_with_claude(items: list[dict]) -> list[dict] | None:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    try:
        import anthropic
    except ImportError:
        return None

    # Обмежуємо кандидатів, щоб запит був компактним
    candidates = sorted(items, key=heuristic_score, reverse=True)[:80]
    listing = "\n".join(
        f"{i}. [{c['source']}] {c['title']} — {c['summary'][:300]}"
        for i, c in enumerate(candidates)
    )
    prompt = (
        "Ти — редактор SEO-дайджесту агенції Inweb для українських SEO-фахівців "
        "і маркетологів. Нижче статті за останні "
        f"{DAYS_BACK} днів. Обери {TOP_N} найважливіших новин тижня: оновлення "
        "алгоритмів, зміни в Google/Bing та AI-пошуку, нові функції Search "
        "Console, важливі дослідження з цифрами. Одна подія — одна новина "
        "(бери найкраще джерело). Без рекламних матеріалів і базових гайдів.\n\n"
        "Голос Inweb (архетип — Мудрець, досвідчений партнер, «дорослий — "
        "дорослий»): спокійно, чесно, по суті. Пояснюй складне просто. Цифри "
        "й факти замість оцінок. Без капслоку, знаків оклику, емодзі, кліше, "
        "залякування і рекламного пафосу («шок», «терміново», «must-have»). "
        "Не перебільшуй: якщо вплив ще неясний — так і скажи.\n\n"
        "Для кожної новини: заголовок українською (до 90 символів, без "
        "клікбейту) і 1–2 речення українською — що сталося і що це означає "
        "для SEO на практиці.\n\n"
        "Відповідь — лише JSON-масив, від найважливішої до менш важливої:\n"
        '[{"id": <номер>, "title_uk": "...", "summary_uk": "..."}]\n\n'
        f"Статті:\n{listing}"
    )
    try:
        client = anthropic.Anthropic(api_key=api_key)
        msg = client.messages.create(
            model=os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5"),
            max_tokens=3000,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(b.text for b in msg.content if b.type == "text")
        data = json.loads(text[text.find("["): text.rfind("]") + 1])
    except Exception as exc:
        print(f"[warn] Claude API: {exc} — використовую резервний відбір", file=sys.stderr)
        return None

    picked = []
    for d in data[:TOP_N]:
        idx = d.get("id")
        if isinstance(idx, int) and 0 <= idx < len(candidates):
            c = dict(candidates[idx])
            c["title_out"] = d.get("title_uk") or c["title"]
            c["summary_out"] = d.get("summary_uk", "")
            picked.append(c)
    return picked or None


def _chunks(texts: list[str], limit: int = 4000) -> list[list[str]]:
    chunks, cur, size = [], [], 0
    for t in texts:
        if cur and size + len(t) + 1 > limit:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(t)
        size += len(t) + 1
    if cur:
        chunks.append(cur)
    return chunks


def _google_gtx(chunk: list[str]) -> list[str] | None:
    """Публічний ендпоінт Google Translate (той, що в браузерних розширеннях)."""
    r = requests.post(
        "https://translate.googleapis.com/translate_a/single",
        params={"client": "gtx", "sl": "auto", "tl": "uk", "dt": "t"},
        data={"q": "\n".join(chunk)},
        headers={"User-Agent": UA}, timeout=30,
    )
    r.raise_for_status()
    text = "".join(seg[0] for seg in r.json()[0] if seg and seg[0])
    lines = [l.strip() for l in text.split("\n") if l.strip()]
    return lines if len(lines) == len(chunk) else None


def _google_lib(chunk: list[str]) -> list[str] | None:
    from deep_translator import GoogleTranslator
    res = GoogleTranslator(source="auto", target="uk").translate("\n".join(chunk)) or ""
    lines = [l.strip() for l in res.split("\n") if l.strip()]
    return lines if len(lines) == len(chunk) else None


def _mymemory(chunk: list[str]) -> list[str] | None:
    """MyMemory: безкоштовно, без ключа; по одному рядку (до 500 символів)."""
    out = []
    for t in chunk:
        r = requests.get(
            "https://api.mymemory.translated.net/get",
            params={"q": t[:480], "langpair": "en|uk"},
            headers={"User-Agent": UA}, timeout=30,
        )
        r.raise_for_status()
        data = r.json()
        tr = (data.get("responseData") or {}).get("translatedText") or ""
        if data.get("responseStatus") != 200 or not tr or "MYMEMORY WARNING" in tr:
            return None
        out.append(html.unescape(tr).strip())
        time.sleep(0.7)
    return out


def translate_many(texts: list[str]) -> list[str]:
    """Перекладає українською, пробуючи кілька безкоштовних сервісів по черзі.
    Якщо всі відмовили — залишає оригінал (публікація не зривається)."""
    if os.getenv("NO_TRANSLATE") == "1":
        return texts
    clean = [re.sub(r"\s+", " ", t).strip() for t in texts]
    backends = [("Google", _google_gtx), ("Google (lib)", _google_lib),
                ("MyMemory", _mymemory)]
    out: list[str] = []
    for chunk in _chunks(clean):
        result = None
        for name, fn in backends:
            for attempt in range(3):
                try:
                    result = fn(chunk)
                    if result:
                        print(f"[info] переклад: {name} — ок", file=sys.stderr)
                    break
                except Exception as exc:
                    print(f"[warn] переклад {name} (спроба {attempt + 1}): {exc}",
                          file=sys.stderr)
                    time.sleep(3 * (attempt + 1))
            if result:
                break
        if not result:
            print("[warn] переклад не вдався — залишаю оригінал", file=sys.stderr)
        out.extend(result or chunk)
        time.sleep(1.5)
    return out


def pick_fallback(items: list[dict]) -> list[dict]:
    top = sorted(items, key=heuristic_score, reverse=True)[:TOP_N]
    texts, has_sum = [], []
    for c in top:
        s = c["summary"]
        s = (s[:220].rsplit(" ", 1)[0] + "…") if len(s) > 220 else s
        has_sum.append(bool(s))
        texts += [c["title"], s or "-"]
    tr = translate_many(texts)
    for i, c in enumerate(top):
        c["title_out"] = tr[2 * i]
        c["summary_out"] = tr[2 * i + 1] if has_sum[i] else ""
    return top


# ---------- форматування і відправка ----------

SLOGAN = "Керуємо цифрами. Відсікаємо зайве."


def date_range() -> str:
    today = datetime.now(KYIV)
    start = today - timedelta(days=DAYS_BACK)
    return f"{start:%d.%m} – {today:%d.%m.%Y}"


def build_messages(news: list[dict]) -> list[str]:
    blocks = []
    for i, n in enumerate(news, 1):
        title = html.escape(n["title_out"])
        link = html.escape(n["link"], quote=True)
        block = f"<b>{i}. <a href=\"{link}\">{title}</a></b>\n"
        if n.get("summary_out"):
            block += f"{html.escape(n['summary_out'])}\n"
        block += f"<i>Джерело: {html.escape(n['source'])}</i>"
        blocks.append(block)
    blocks.append(f"<b>{SLOGAN}</b>")

    # Ділимо на кілька повідомлень, якщо перевищено ліміт Telegram
    messages, current = [], ""
    for b in blocks:
        if current and len(current) + len(b) + 2 > TG_LIMIT:
            messages.append(current.strip())
            current = ""
        current += b + "\n\n"
    messages.append(current.strip())
    return messages


def _tg(method: str, **kwargs) -> None:
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    r = requests.post(f"https://api.telegram.org/bot{token}/{method}",
                      timeout=60, **kwargs)
    if not r.ok:
        raise SystemExit(f"Telegram error {r.status_code}: {r.text}")
    time.sleep(1)


def publish_banner(banner: bytes) -> str | None:
    """Зберігає плашку в репозиторій (папка banners/) і повертає її публічну
    адресу raw.githubusercontent.com. Працює лише в GitHub Actions і лише
    для публічного репозиторію; інакше повертає None."""
    repo = os.getenv("GITHUB_REPOSITORY")
    branch = os.getenv("GITHUB_REF_NAME", "main")
    if not repo:
        return None
    import subprocess
    from pathlib import Path

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    try:
        folder = Path("banners")
        folder.mkdir(exist_ok=True)
        for old in folder.glob("*.png"):  # зберігаємо лише свіжу плашку
            old.unlink()
        name = f"banner-{datetime.now(KYIV):%Y-%m-%d-%H%M}.png"
        (folder / name).write_bytes(banner)
        prefix = git("rev-parse", "--show-prefix")  # напр. "seo-digest-bot/"
        git("config", "user.name", "github-actions[bot]")
        git("config", "user.email", "github-actions[bot]@users.noreply.github.com")
        git("add", "-A", str(folder))
        git("commit", "-m", f"Banner {name}")
        git("push")
    except Exception as exc:
        print(f"[warn] не вдалося зберегти плашку: {exc}", file=sys.stderr)
        return None

    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{prefix}banners/{name}"
    for _ in range(6):  # чекаємо, поки файл стане доступним
        try:
            if requests.head(url, timeout=15).status_code == 200:
                return url
        except Exception:
            pass
        time.sleep(5)
    print("[warn] плашка недоступна публічно (репозиторій приватний?) — "
          "надсилаю її окремим фото", file=sys.stderr)
    return None


def send(banner: bytes, messages: list[str]) -> None:
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    url = publish_banner(banner)
    for i, text in enumerate(messages):
        payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
        if i == 0 and url:
            # Плашка — превʼю картинки над текстом першого повідомлення
            payload["link_preview_options"] = {
                "url": url, "prefer_large_media": True, "show_above_text": True,
            }
        else:
            if i == 0:  # запасний варіант: плашка окремим фото без підпису
                _tg("sendPhoto", data={"chat_id": chat_id},
                    files={"photo": ("banner.png", banner, "image/png")})
            payload["link_preview_options"] = {"is_disabled": True}
        _tg("sendMessage", json=payload)


def should_run_now() -> bool:
    """GitHub запускає скрипт двічі (05:00 і 06:00 UTC), бо Київ то UTC+2,
    то UTC+3. Публікуємо лише той запуск, що припав на 08:xx за Києвом."""
    if os.getenv("FORCE_RUN") == "1" or os.getenv("DRY_RUN") == "1":
        return True
    now = datetime.now(KYIV)
    return now.weekday() == 0 and now.hour == 8


def main() -> None:
    if not should_run_now():
        print("[info] зараз не понеділок 08:xx за Києвом — пропускаю")
        return
    items = fetch_entries()
    if not items:
        raise SystemExit("Не вдалося зібрати жодної статті")
    news = pick_with_claude(items) or pick_fallback(items)
    messages = build_messages(news)
    banner = make_banner(date_range(), len(news))
    if os.getenv("DRY_RUN") == "1":
        open("banner-preview.png", "wb").write(banner)
        print("\n\n---\n\n".join(messages))
        return
    send(banner, messages)
    print(f"[ok] опубліковано {len(news)} новин")


if __name__ == "__main__":
    main()
