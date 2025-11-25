# news_daily.py — requests 版（縮量＋可自訂關鍵字）
import os, re, time, hashlib, argparse, datetime as dt, json
from pathlib import Path
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode, quote_plus,quote

import requests, feedparser
import random
from bs4 import BeautifulSoup
from dateutil import parser as dparser
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ── 載入 .env ──
load_dotenv()

# === 基本設定 ===
ALERTS_RSS = {
    "殯葬": os.getenv("ALERT_RSS_FUNERAL"),
    "康養": os.getenv("ALERT_RSS_ELDERLY"),
    "旅遊": os.getenv("ALERT_RSS_TRAVEL"),
}
USE_TELEGRAM = os.getenv("USE_TELEGRAM", "False") == "True"
USE_EMAIL    = os.getenv("USE_EMAIL", "False") == "True"
MAX_PER_CAT  = int(os.getenv("MAX_PER_CAT", "8"))   # ← 預設縮量：每類最多 8 則

SMTP_SERVER  = os.getenv("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT    = int(os.getenv("SMTP_PORT", "465"))
SMTP_SENDER  = os.getenv("SMTP_SENDER", "")
SMTP_PASS    = os.getenv("SMTP_PASSWORD", "")
SMTP_TO      = os.getenv("SMTP_RECEIVER", "")

TG_TOKEN     = os.getenv("TELEGRAM_BOT_TOKEN", "")
TG_CHAT_ID   = os.getenv("TELEGRAM_CHAT_ID", "")

OUTPUT_DIR = Path("out"); OUTPUT_DIR.mkdir(exist_ok=True)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) NewsBot/1.0"

# --- User-Agent pool and proxy support ---
UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/117.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:116.0) Gecko/20100101 Firefox/116.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Safari/605.1.15",
    UA,
]

PROXY_URL = os.getenv("HTTP_PROXY") or os.getenv("HTTPS_PROXY") or None

# CLI-controllable defaults (can be overridden from main())
USE_PROXY_ENABLED = True if PROXY_URL else False
JITTER_BASE = 0.4
JITTER_RANGE = 0.4
DEBUG_REQUESTS = False  # when True, print per-request UA & proxy info
USE_PLAYWRIGHT = False
PLAYWRIGHT_USED = []  # records of URLs fetched via Playwright
PLAYWRIGHT_RETRIES = 1
PLAYWRIGHT_HEADLESS = True
PLAYWRIGHT_HUMANITY = "medium"  # low, medium, high
PLAYWRIGHT_HUMANITY_SCALE = 1.0


def _random_headers(extra=None):
    h = {
        "User-Agent": random.choice(UA_POOL),
        "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": "https://www.google.com/",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    if extra:
        h.update(extra)
    return h

def jitter_sleep(base: float | None = None, jitter: float | None = None):
    """Sleep for base + random(0..jitter). If base/jitter are None use module defaults."""
    b = JITTER_BASE if base is None else base
    j = JITTER_RANGE if jitter is None else jitter
    time.sleep(b + random.random() * j)

# 預設關鍵字（可被 JSON 檔或 --kw 覆寫）
KEYWORDS_DEFAULT = {
    "殯葬": [
        "殯葬","殯儀館","殯葬業","生命事業","禮儀師","墓園","喪禮","葬禮",
        "龍巖","金寶山","萬安生命","福壽園","殯葬改革","終活","殯葬科技","智能殯葬","環保葬",
        # 簡體
        "殡葬","殡仪馆","殡葬业","礼仪师","公墓","火化","丧礼","丧葬","福寿园"
    ],
    "康養": ["養老","銀髮經濟","長照","康養","智慧養老","高齡化","日照中心","退休","适老","养老"],
    "旅遊": ["文旅","旅遊","觀光","景點","航空","酒店","酒店業","飯店","旅館","文旅集团"]
}

EXCLUDES = ["遊戲","喪鐘","旅遊手帳","開箱","折扣碼"]

# === Session + Retry ===
_session = None
def get_session():
    global _session
    if _session is None:
        s = requests.Session()
        retries = Retry(
            total=3, backoff_factor=0.8,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "POST"]
        )
        s.mount("http://", HTTPAdapter(max_retries=retries))
        s.mount("https://", HTTPAdapter(max_retries=retries))
        _session = s
    return _session

def http_get(url, **kw):
    headers = kw.pop("headers", None)
    if headers is None:
        headers = _random_headers()
    else:
        headers.setdefault("User-Agent", random.choice(UA_POOL))
    timeout = kw.pop("timeout", 20)
    proxies = None
    if PROXY_URL and USE_PROXY_ENABLED:
        proxies = {"http": PROXY_URL, "https": PROXY_URL}
    if DEBUG_REQUESTS:
        proxy_info = proxies.get('http') if proxies else None
        print(f"[HTTP] GET {url} UA={headers.get('User-Agent')} PROXY={'YES' if proxy_info else 'NO'} PROXY_URL={proxy_info}")
    resp = get_session().get(url, headers=headers, timeout=timeout, proxies=proxies, **kw)
    resp.raise_for_status()
    return resp


def fetch_with_playwright(url, wait_selector=None, headless=True, timeout=20000, retries=1, human_like=True, humanity: str | None = None, scale: float | None = None):
    """Attempt to fetch the page using Playwright (sync).
    Params:
      - retries: number of attempts (default 1)
      - human_like: perform extra mouse moves/scrolls/pauses to look more human
    Returns HTML string on success, or None on failure.
    """
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:
        print(f"[WARN] Playwright not available: {e}. Install with `pip install playwright && playwright install` to enable fallback.")
        return None

    for attempt in range(1, max(1, int(retries)) + 1):
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=headless, args=["--no-sandbox"]) 
                context = browser.new_context(user_agent=random.choice(UA_POOL), locale="zh-TW", viewport={"width":1280,"height":800})
                page = context.new_page()
                # navigate
                page.goto(url, timeout=timeout)

                if human_like:
                    # determine effective humanity settings (global overridden by args)
                    eff_humanity = (humanity or PLAYWRIGHT_HUMANITY).lower()
                    eff_scale = (scale if scale is not None else PLAYWRIGHT_HUMANITY_SCALE) or 1.0

                    if eff_humanity == "low":
                        moves_min, moves_max = 1, 2
                        steps_min, steps_max = 3, 10
                        pause_min_ms, pause_max_ms = 60, 200
                        scrolls_min, scrolls_max = 0, 1
                        scroll_amount_min, scroll_amount_max = 100, 300
                        typing_chance = 0.1
                    elif eff_humanity == "high":
                        moves_min, moves_max = 5, 12
                        steps_min, steps_max = 10, 40
                        pause_min_ms, pause_max_ms = 200, 600
                        scrolls_min, scrolls_max = 2, 6
                        scroll_amount_min, scroll_amount_max = 300, 1200
                        typing_chance = 0.6
                    else:  # medium
                        moves_min, moves_max = 2, 5
                        steps_min, steps_max = 5, 25
                        pause_min_ms, pause_max_ms = 120, 300
                        scrolls_min, scrolls_max = 1, 3
                        scroll_amount_min, scroll_amount_max = 100, 800
                        typing_chance = 0.3

                    moves_min = int(moves_min * eff_scale)
                    moves_max = max(moves_min, int(moves_max * eff_scale))
                    steps_min = max(1, int(steps_min * eff_scale))
                    steps_max = max(steps_min, int(steps_max * eff_scale))
                    pause_min_ms = int(pause_min_ms * eff_scale)
                    pause_max_ms = int(pause_max_ms * eff_scale)
                    scrolls_min = int(scrolls_min * eff_scale)
                    scrolls_max = max(scrolls_min, int(scrolls_max * eff_scale))
                    scroll_amount_min = int(scroll_amount_min * eff_scale)
                    scroll_amount_max = max(scroll_amount_min, int(scroll_amount_max * eff_scale))

                    # a few random mouse moves across the viewport
                    for _ in range(random.randint(moves_min, moves_max)):
                        x = random.randint(50, 1200)
                        y = random.randint(50, 700)
                        steps = random.randint(steps_min, steps_max)
                        try:
                            page.mouse.move(x, y, steps=steps)
                        except Exception:
                            pass
                        # small pause
                        page.wait_for_timeout(int(pause_min_ms + random.random() * (pause_max_ms - pause_min_ms)))
                    # occasional scrolls
                    for _ in range(random.randint(scrolls_min, scrolls_max)):
                        try:
                            page.mouse.wheel(0, random.randint(scroll_amount_min, scroll_amount_max))
                        except Exception:
                            pass
                        page.wait_for_timeout(int(pause_min_ms + random.random() * (pause_max_ms - pause_min_ms)))
                    # small harmless typing into an input if exists (search box) to mimic attention
                    try:
                        search_input = page.query_selector('input[type="search"], input[name*="q"], input[id*="kw"], input[name*="query"]')
                        if search_input and random.random() < typing_chance:
                            try:
                                search_input.click()
                                # type a short random character then erase
                                page.keyboard.type(".")
                                page.keyboard.press('Backspace')
                            except Exception:
                                pass
                    except Exception:
                        pass

                if wait_selector:
                    try:
                        page.wait_for_selector(wait_selector, timeout=4000)
                    except Exception:
                        pass

                html = page.content()

                # record usage
                try:
                    PLAYWRIGHT_USED.append({"url": url, "time": dt.datetime.now(TPE_TZ).isoformat(), "attempts": attempt})
                except Exception:
                    PLAYWRIGHT_USED.append({"url": url, "time": str(time.time()), "attempts": attempt})

                try:
                    context.close()
                except Exception:
                    pass
                try:
                    browser.close()
                except Exception:
                    pass
                return html
        except Exception as e:
            print(f"[WARN] Playwright attempt {attempt} failed for {url}: {e}")
            # short backoff before retry
            time.sleep(0.5 + random.random() * 0.5)
            continue
    return None

# === URL 規範化 + 去重 ===
BAD_QS = {"utm_source","utm_medium","utm_campaign","utm_term","utm_content","spm","from","share","source"}

def canonical_url(u: str) -> str:
    if not u: return ""
    try:
        p = urlparse(u)
        qs = [(k,v) for k,v in parse_qsl(p.query, keep_blank_values=True) if k.lower() not in BAD_QS]
        new_qs = urlencode(sorted(qs))
        p2 = p._replace(query=new_qs, fragment="")
        return urlunparse(p2)
    except Exception:
        return u

def dedup(items):
    seen, out = set(), []
    for it in items:
        link = canonical_url((it.get("link") or "").strip())
        it["link"] = link
        key = hashlib.md5(link.encode("utf-8")).hexdigest()
        if key in seen: 
            continue
        seen.add(key); out.append(it)
    return out

# === 時間解析（台北時區，解析不到就當作不新） ===
TPE_TZ = dt.timezone(dt.timedelta(hours=8))

def parse_when(text):
    if not text: 
        return None
    t = text.strip()
    now = dt.datetime.now(TPE_TZ)
    m = re.search(r"(\d+)\s*分鐘前", t)
    if m: return now - dt.timedelta(minutes=int(m.group(1)))
    m = re.search(r"(\d+)\s*小時前", t)
    if m: return now - dt.timedelta(hours=int(m.group(1)))
    if "昨天" in t: return now - dt.timedelta(days=1)
    try:
        d = dparser.parse(t, fuzzy=True)
        if d.tzinfo is None:
            d = d.replace(tzinfo=TPE_TZ)
        return d.astimezone(TPE_TZ)
    except Exception:
        return None

def is_recent(text, source=None, days_google=30, days_others=10):
    """
    時間解析不到：保留（讓後續 per-cat 截斷）；避免整批變空。
    Google Alerts：預設 30 天內都算近期（RSS 常帶舊文）。
    其他來源：預設 10 天。
    """
    now = dt.datetime.now(TPE_TZ)
    d = parse_when(text)
    if d is None:
        return True
    days = days_google if source == "Google Alerts" else days_others
    return d >= (now - dt.timedelta(days=days))



# === 反爬驗證頁訊號 ===
def looks_like_bot_wall(text: str) -> bool:
    return any(k in text for k in ["验证码", "验证访问", "访问验证", "人机验证", "abtest", "anti-bot"])

# === looks_relevant 支援自訂分類 ===
def looks_relevant(title: str, category: str, kw_map: dict | None = None) -> bool:
    if any(bad in title for bad in EXCLUDES):
        return False
    if kw_map and category in kw_map:
        return any(k in title for k in kw_map[category])
    # 內建三分類（保留相容）
    if category == "殯葬":
        return any(k in title for k in ["殯","葬","喪禮","殯儀","墓","福壽園","龍巖","金寶山"])
    if category == "康養":
        return any(k in title for k in ["養老","長照","銀髮","康養","高齡"])
    if category == "旅遊":
        return any(k in title for k in ["旅遊","文旅","飯店","酒店","觀光","景點","航空"])
    return True

# === 來源：Google Alerts RSS ===
def fetch_google_alerts():
    out = []
    for cat, url in ALERTS_RSS.items():
        if not url: 
            continue
        feed = feedparser.parse(url, request_headers={"User-Agent": UA})
        for e in feed.entries:
            title = (e.get("title") or "").strip()
            link  = e.get("link","")
            when  = e.get("published","") or e.get("updated","")
            # 結構化時間 → ISO
            dtobj = None
            if "published_parsed" in e and e.published_parsed:
                dtobj = dt.datetime(*e.published_parsed[:6], tzinfo=TPE_TZ)
            elif "updated_parsed" in e and e.updated_parsed:
                dtobj = dt.datetime(*e.updated_parsed[:6], tzinfo=TPE_TZ)
            if dtobj:
                when = dtobj.isoformat()
            out.append({
                "category": cat,
                "title": title,
                "link": link,
                "source": "Google Alerts",
                "time": when,
            })
    return out



def ensure_toutiao_ttwid():
    """
    許多時候沒有 ttwid 會拿到空頁／驗證頁。
    透過官方 redirect 取得並落到 Session cookies。
    """
    s = get_session()
    if any(c.name == "ttwid" for c in s.cookies):
        return
    try:
        redirect_url = quote("https://so.toutiao.com/", safe="")
        url = f"https://so.toutiao.com/ttwid/redirect/?redirect_url={redirect_url}"
        r = s.get(url, headers={
            "User-Agent": UA,
            "Referer": "https://so.toutiao.com/",
            "Accept-Language": "zh-TW,zh;q=0.9",
        }, timeout=20, allow_redirects=True)
        # 若成功，之後 s.cookies 會多出 ttwid
    except Exception as e:
        print(f"[WARN] 無法取得 ttwid：{e}")

# === 來源：今日頭條（純 requests，多頁） ===
def search_toutiao_bs(keyword: str, pages=1, per_page=5, debug=False):
    items = []
    ensure_toutiao_ttwid()
    for p in range(pages):
        offset = p * per_page
        url = f"https://so.toutiao.com/search?dvpf=pc&pd=information&keyword={quote_plus(keyword)}&offset={offset}"
        try:
            resp = http_get(url, headers={
                "User-Agent": UA,
                "Referer": "https://so.toutiao.com/",
                "Accept-Language": "zh-TW,zh;q=0.9",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Connection": "keep-alive",
                "Upgrade-Insecure-Requests": "1",
            })
            html = resp.text
        except Exception as e:
            print(f"[WARN] 頭條請求失敗（{keyword} p{p}）：{e}")
            continue

        if looks_like_bot_wall(html):
            print(f"[WARN] 可能遇到反爬驗證頁：{keyword} p{p}")
            dump_debug(f"toutiao_{keyword}_p{p}_botwall", html, debug)
            # Try Playwright fallback if enabled
            if USE_PLAYWRIGHT:
                html2 = fetch_with_playwright(url, headless=PLAYWRIGHT_HEADLESS, retries=PLAYWRIGHT_RETRIES, human_like=True)
                if html2:
                    html = html2
                else:
                    continue
            else:
                continue

        soup = BeautifulSoup(html, "lxml")
        cards = soup.select("div.ResultRoot, div.result, div.result-content")
        count_this_page = 0
        for card in cards:
            a = card.select_one("a[href]")
            if not a:
                continue
            title = a.get_text(strip=True)
            href  = a.get("href","")
            if not title or not href:
                continue
            if href.startswith("/"):
                href = "https://so.toutiao.com" + href
            whole = card.get_text(" ", strip=True)
            m = re.search(r"(\d{4}[./-]\d{1,2}[./-]\d{1,2}.*?\d{1,2}:\d{2}|昨天|\d+小時前|\d+分鐘前)", whole)
            when = m.group(1) if m else ""
            items.append({"title": title, "link": href, "source": "今日頭條搜尋", "time": when})
            count_this_page += 1
            if count_this_page >= per_page:
                break

        if count_this_page == 0:
            dump_debug(f"toutiao_{keyword}_p{p}_empty", html, debug)

    jitter_sleep()
    return items


def init_weixin_cookies():
    """
    先打首頁讓服務端種下 ABTEST/SUID，再補 SUV（若無）。
    這能顯著降低 302 到驗證頁的機率。
    """
    s = get_session()
    try:
        r = s.get("https://weixin.sogou.com/", headers={
            "User-Agent": UA,
            "Accept-Language": "zh-TW,zh;q=0.9",
            "Upgrade-Insecure-Requests": "1",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Connection": "keep-alive",
        }, timeout=20)
    except Exception as e:
        print(f"[WARN] weixin.sogou 首頁請求失敗：{e}")

    # SUV 通常是時間戳生成的長整數；若沒有就補一個
    if "SUV" not in s.cookies:
        s.cookies.set("SUV", str(int(time.time() * 1000000)))

# === 來源：微信（搜狗）近一週 ===
def search_weixin(keyword: str, limit=4, debug=False):
    init_weixin_cookies()
    url = f"https://weixin.sogou.com/weixin?type=2&query={quote_plus(keyword)}&tsn=2"
    try:
        resp = http_get(url, headers={
            "User-Agent": UA,
            "Referer": "https://weixin.sogou.com/",
            "Accept-Language": "zh-TW,zh;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
        })
        resp.encoding = "utf-8"
        html = resp.text
    except Exception as e:
        print(f"[WARN] 微信請求失敗（{keyword}）：{e}")
        return []

    if looks_like_bot_wall(html):
        print(f"[WARN] 微信可能遇到反爬驗證：{keyword}")
        dump_debug(f"weixin_{keyword}_botwall", html, debug)
        if USE_PLAYWRIGHT:
            html2 = fetch_with_playwright(url, headless=PLAYWRIGHT_HEADLESS, retries=PLAYWRIGHT_RETRIES, human_like=True)
            if html2:
                html = html2
            else:
                return []
        else:
            return []

    soup = BeautifulSoup(html, "lxml")
    results = []
    anchors = soup.select("a[uigs='article_title']") or soup.select("ul.news-list li div.txt-box h3 a")
    if not anchors:
        dump_debug(f"weixin_{keyword}_empty", html, debug)

    for a in anchors:
        title = a.get_text(strip=True)
        href  = a.get("href","")
        if not title or not href:
            continue
        parent = a.find_parent("div", class_="txt-box") or a.parent
        when = ""
        if parent:
            t = parent.get_text(" ", strip=True)
            m = re.search(r"(\d{4}[./-]\d{1,2}[./-]\d{1,2}|昨天|\d+小時前|\d+分鐘前)", t)
            if m:
                when = m.group(1)
        results.append({"title": title, "link": href, "source": "微信（搜狗）", "time": when})
        if len(results) >= limit:
            break
    return results


def search_baidu_news(keyword: str, limit=6, debug=False):
    """
    百度新聞：比頭條/微信更穩、反爬較鬆。
    例： https://news.baidu.com/ns?word=殡葬&tn=news&from=news&cl=2&rn=20&ct=1
    """
    base = "https://news.baidu.com/ns"
    params = {
        "word": keyword,
        "tn": "news",
        "from": "news",
        "cl": "2",
        "rn": "20",
        "ct": "1",
    }
    try:
        resp = http_get(base, params=params, headers={
            "User-Agent": UA,
            "Referer": "https://news.baidu.com/",
            "Accept-Language": "zh-CN,zh;q=0.9",
        })
        resp.encoding = "utf-8"
        html = resp.text
    except Exception as e:
        print(f"[WARN] 百度新聞請求失敗（{keyword}）：{e}")
        return []

    if looks_like_bot_wall(html):
        print(f"[WARN] 百度可能遇到反爬驗證：{keyword}")
        dump_debug(f"baidu_{keyword}_botwall", html, debug)
        if USE_PLAYWRIGHT:
            # build full URL with params and try Playwright
            try:
                from urllib.parse import urlencode
                full_url = base + "?" + urlencode(params)
            except Exception:
                full_url = base
            html2 = fetch_with_playwright(full_url, headless=PLAYWRIGHT_HEADLESS, retries=PLAYWRIGHT_RETRIES, human_like=True)
            if html2:
                html = html2
            else:
                return []
        else:
            return []

    soup = BeautifulSoup(html, "lxml")
    # 結構常變，盡量兼容多種容器
    cards = (soup.select("div.result")
             or soup.select("div.news-list div.result")
             or soup.select("div.result-op"))

    out = []
    for c in cards:
        a = c.select_one("h3 a, a.news-title_1, a")  # 多種備援
        if not a:
            continue
        title = a.get_text(strip=True)
        link  = a.get("href", "")
        if not title or not link:
            continue

        # 優先從作者/時間區塊抓時間
        author = c.select_one("p.c-author, span.c-author, div.c-author")
        meta = author.get_text(" ", strip=True) if author else c.get_text(" ", strip=True)

        m = re.search(
            r"(\d{4}[./-]\d{1,2}[./-]\d{1,2}\s*\d{1,2}:\d{2}"
            r"|\d{4}[./-]\d{1,2}[./-]\d{1,2}"
            r"|\d{1,2}\s*小时前|\d{1,2}\s*小時前|\d{1,2}\s*分鐘前|\d{1,2}\s*分鍾前)",
            meta
        )
        when = m.group(1) if m else ""

        out.append({
            "title": title,
            "link": canonical_url(link),
            "source": "百度新聞",
            "time": when
        })
        if len(out) >= limit:
            break

    if not out:
        dump_debug(f"baidu_{keyword}_empty", html, debug)

    return out


# === 關鍵字載入 ===
def load_keywords_from_file(path: str):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    out = {}
    for cat, words in data.items():
        if isinstance(words, list):
            out[str(cat)] = [str(w).strip() for w in words if str(w).strip()]
    return out

def apply_kw_overrides(kw_map: dict, specs: list):
    # "分類:關鍵1,關鍵2" 可多次
    for spec in specs:
        if ":" not in spec:
            continue
        cat, rest = spec.split(":", 1)
        cat = cat.strip()
        words = [w.strip() for w in re.split(r"[，,、]", rest) if w.strip()]
        if not words: 
            continue
        kw_map[cat] = words
    return kw_map

# === 輸出 ===
def _format_suffix(src: str, when: str) -> str:
    # 正規化時間：能 parse 的話轉成 YYYY-MM-DD HH:MM（+08）
    w = (when or "").strip()
    d = parse_when(w)
    if d:
        w = d.strftime("%Y-%m-%d %H:%M")
    parts = []
    if src: parts.append(src)
    if w:   parts.append(w)
    return f"（{'；'.join(parts)}）" if parts else ""

def build_markdown(grouped, cat_order=None):
    today = dt.datetime.now(TPE_TZ).strftime("%Y-%m-%d")
    lines = [f"# 每日新聞 {today}\n"]
    order = cat_order or list(grouped.keys())
    any_data = False
    for cat in order:
        rows = grouped.get(cat, [])
        if not rows:
            continue
        any_data = True
        lines.append(f"## {cat}")
        for it in rows:
            lines.append(f"- [{it['title']}]({it['link']}) {_format_suffix(it.get('source',''), it.get('time',''))}")
        lines.append("")
    if not any_data:
        lines += ["（今日沒有彙整到符合條件的新聞）", ""]
    return "\n".join(lines)


# === 推送（可選） ===
def send_telegram(md_text: str):
    if not USE_TELEGRAM:
        return
    if not (TG_TOKEN and TG_CHAT_ID):
        print("⚠️ Telegram 未設定，跳過")
        return
    # 改用 HTML 避免 Markdown 轉義問題
    html = "<b>每日新聞</b><br/>" + md_text.replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")
    html = html.replace("\n- ", "<br/>• ").replace("\n", "<br/>")
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    data = {"chat_id": TG_CHAT_ID, "text": html, "parse_mode": "HTML", "disable_web_page_preview": True}
    try:
        get_session().post(url, data=data, timeout=20)
        print("📨 Telegram 已送出")
    except Exception as e:
        print("❌ Telegram 送出失敗：", e)

def send_email(md_text: str):
    if not USE_EMAIL:
        return
    if not (SMTP_SENDER and SMTP_PASS and SMTP_TO):
        print("⚠️ Email 未設定，跳過")
        return
    import smtplib
    from email.mime.text import MIMEText
    msg = MIMEText(md_text, "plain", "utf-8")
    msg["From"], msg["To"], msg["Subject"] = SMTP_SENDER, SMTP_TO, "每日新聞"
    try:
        if SMTP_PORT == 465:
            with smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT, timeout=20) as s:
                s.login(SMTP_SENDER, SMTP_PASS); s.send_message(msg)
        else:
            with smtplib.SMTP(SMTP_SERVER, SMTP_PORT, timeout=20) as s:
                s.ehlo(); s.starttls(); s.login(SMTP_SENDER, SMTP_PASS); s.send_message(msg)
        print("📧 Email 已寄出")
    except Exception as e:
        print("❌ Email 寄送失敗：", e)

def dump_debug(name: str, content: str, enable: bool):
    if not enable: 
        return
    d = OUTPUT_DIR / "debug"
    d.mkdir(exist_ok=True)
    ts = dt.datetime.now().strftime("%H%M%S")
    path = d / f"{ts}_{name}.html"
    try:
        path.write_text(content, encoding="utf-8")
        print(f"[DEBUG] 已輸出 {path}")
    except Exception as e:
        print(f"[DEBUG] 寫入 debug 檔失敗：{e}")


# === 主流程 ===
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--keywords-file", type=str,
        help="JSON 檔路徑，格式：{'分類1':['關鍵1','關鍵2'], '分類2':[...]}（會覆蓋預設）")
    parser.add_argument("--kw", action="append", default=[],
        help="以『分類:關鍵1,關鍵2』形式覆蓋/新增關鍵字；可重複多次")

    parser.add_argument("--kw-limit", type=int, default=3, help="每類最多用前 N 個關鍵字（預設 3）")
    parser.add_argument("--toutiao-pages", type=int, default=1, help="今日頭條翻頁數（預設 1）")
    parser.add_argument("--toutiao-per-page", type=int, default=5, help="今日頭條每頁抓取數（預設 5）")
    parser.add_argument("--weixin-limit", type=int, default=4, help="微信每關鍵字抓取數（預設 4）")
    parser.add_argument("--per-cat", type=int, default=MAX_PER_CAT, help="輸出時每類最多幾則（預設 8）")
    parser.add_argument("--no-push", action="store_true", help="只輸出檔案，不推送")
    parser.add_argument("--debug", action="store_true", help="存下原始 HTML 以便除錯")  # ← 這行移到 parse_args() 之前
    parser.add_argument("--use-proxy", action="store_true", help="Enable HTTP proxy from HTTP_PROXY/HTTPS_PROXY env (overrides .env detection)")
    parser.add_argument("--no-proxy", action="store_true", help="Disable use of proxy even if HTTP_PROXY is set")
    parser.add_argument("--jitter-base", type=float, default=None, help="Base seconds to sleep between requests (overrides default)")
    parser.add_argument("--jitter-range", type=float, default=None, help="Additional random jitter (overrides default)")
    parser.add_argument("--use-playwright", action="store_true", help="Enable Playwright fallback when a bot-wall is detected (requires playwright installed)")
    parser.add_argument("--playwright-retries", type=int, default=None, help="Number of Playwright retry attempts when used (default 1)")
    parser.add_argument("--no-playwright-headless", action="store_true", help="Run Playwright in headful mode (show browser window)")

    args = parser.parse_args()

    # apply proxy / jitter CLI overrides
    global USE_PROXY_ENABLED, PROXY_URL, JITTER_BASE, JITTER_RANGE
    global DEBUG_REQUESTS
    DEBUG_REQUESTS = bool(args.debug)
    if args.use_proxy:
        USE_PROXY_ENABLED = True
    if args.no_proxy:
        USE_PROXY_ENABLED = False
    # If proxy disabled, clear PROXY_URL used by http_get
    if not USE_PROXY_ENABLED:
        PROXY_URL = None
    if args.jitter_base is not None:
        JITTER_BASE = float(args.jitter_base)
    if args.jitter_range is not None:
        JITTER_RANGE = float(args.jitter_range)
    if args.use_playwright:
        USE_PLAYWRIGHT = True
    if args.playwright_retries is not None:
        PLAYWRIGHT_RETRIES = max(1, int(args.playwright_retries))
    if args.no_playwright_headless:
        PLAYWRIGHT_HEADLESS = False


    # 1) 準備關鍵字
    keywords_map = dict(KEYWORDS_DEFAULT)
    if args.keywords_file:
        try:
            keywords_map = load_keywords_from_file(args.keywords_file)
        except Exception as e:
            print(f"⚠️ 載入 --keywords-file 失敗：{e}，改用預設 KEYWORDS_DEFAULT")
    keywords_map = apply_kw_overrides(keywords_map, args.kw)

    # 2) 抓資料
    all_items = []
    source_counts = {"Google Alerts":0, "今日頭條搜尋":0, "微信（搜狗）":0, "百度新聞":0}

    # Google Alerts
    ga = fetch_google_alerts()
    for it in ga:
        source_counts[it["source"]] += 1
    all_items += ga
   


    # 今日頭條 & 微信（每類前 N 個關鍵字）
    for cat, words in keywords_map.items():
        for w in words[: max(0, args.kw_limit) ]:
            # 頭條
            tt_list = search_toutiao_bs(w, pages=args.toutiao_pages, per_page=args.toutiao_per_page, debug=args.debug)
            for it in tt_list:
                it["category"] = cat
                source_counts["今日頭條搜尋"] += 1
                all_items.append(it)
            jitter_sleep()
            # 微信
            wx_list = search_weixin(w, limit=args.weixin_limit, debug=args.debug)
            for it in wx_list:
                it["category"] = cat
                source_counts["微信（搜狗）"] += 1
                all_items.append(it)
            jitter_sleep()

            # 百度新聞（新增）
            bd_list = search_baidu_news(w, limit=max(3, args.toutiao_per_page), debug=args.debug)
            for it in bd_list:
                it["category"] = cat
                source_counts["百度新聞"] = source_counts.get("百度新聞", 0) + 1
                all_items.append(it)
            jitter_sleep()

    print("來源統計：", source_counts)

    # 3) 去重 → 近一週 → 分類 → 限量
    items = dedup(all_items)
    items = [it for it in items if is_recent(it.get("time",""), source=it.get("source"))]


    grouped = {cat: [] for cat in keywords_map.keys()}
    for it in items:
        cat = it.get("category")
        if cat not in grouped:
            continue
        # Google Alerts 直接信任；其它才做標題關鍵字檢查
        if it.get("source") == "Google Alerts" or looks_relevant(it["title"], cat, kw_map=keywords_map):
            grouped[cat].append(it)

# 依時間新→舊排序；沒時間的放最後，再做 per-cat 截斷
    def _dt_or_epoch(x):
        return parse_when(x.get("time","")) or dt.datetime(1970,1,1,tzinfo=TPE_TZ)

    for cat in grouped:
        grouped[cat].sort(key=_dt_or_epoch, reverse=True)
    grouped[cat] = grouped[cat][:args.per_cat]


    # 4) 輸出 + 推送
    md = build_markdown(grouped, cat_order=list(keywords_map.keys()))
    out_path = OUTPUT_DIR / f"news_{dt.datetime.now(TPE_TZ).strftime('%Y-%m-%d')}.md"
    out_path.write_text(md, encoding="utf-8")
    print(f"✅ 已輸出 {out_path}")

    if not args.no_push:
        send_telegram(md)
        send_email(md)

    # Report Playwright usage if any
    report_playwright_usage()

if __name__ == "__main__":
    main()


def report_playwright_usage():
    if not PLAYWRIGHT_USED:
        return
    print(f"[INFO] Playwright was used for {len(PLAYWRIGHT_USED)} page(s). Sample:")
    for rec in PLAYWRIGHT_USED[:5]:
        print(" -", rec.get("time"), rec.get("url"), f"(attempts={rec.get('attempts')})")
