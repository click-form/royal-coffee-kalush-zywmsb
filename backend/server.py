#!/usr/bin/env python3
"""Booking backend: receives a table reservation from the site and sends it to Telegram.

Standard library only. NOT used on GitHub Pages (static hosting only).
Run it on your own hosting:  python3 server.py
See README.md for setup.
"""
import hmac
import html
import json
import os
import re
import threading
import time
import datetime
import urllib.parse
import urllib.request
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def load_env(path=".env"):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env()

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
SITE_NAME = os.environ.get("SITE_NAME", "Сайт")
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()]
PORT = int(os.environ.get("PORT", "8080"))
TRUST_PROXY = os.environ.get("TRUST_PROXY", "0") == "1"
RATE_LIMIT = int(os.environ.get("RATE_LIMIT", "5"))
RATE_WINDOW = int(os.environ.get("RATE_WINDOW_SECONDS", "600"))
MAX_BODY = 4096
BOOKINGS_FILE = os.environ.get("BOOKINGS_FILE", "bookings.jsonl")
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
MAX_GUESTS = int(os.environ.get("MAX_GUESTS", "20"))
MIN_ADVANCE_MINUTES = int(os.environ.get("MIN_ADVANCE_MINUTES", "0"))
MAX_DAYS_AHEAD = int(os.environ.get("MAX_DAYS_AHEAD", "180"))
log_lock = threading.Lock()

hits = defaultdict(deque)
PHONE_RE = re.compile(r"^[0-9+()\- ]{7,20}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^\d{2}:\d{2}$")


def clean(value, limit):
    value = str(value or "")
    value = "".join(ch for ch in value if ch.isprintable())
    return value.strip()[:limit]


def rate_limited(ip):
    now = time.time()
    q = hits[ip]
    while q and now - q[0] > RATE_WINDOW:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        return True
    q.append(now)
    return False


# Generated from this site's selectable menu. Never accept client-provided dish names.
DISHES = {"0":"Круасан курка/шинка · Уточнити в закладі","1":"Паніні курка/шинка · 75","2":"Тост цезар · 104","3":"Тост з лососем · 104","4":"Тост сирний · S · 44","5":"Тост сирний · M · 62","6":"Тост шинка/курка · S · 52","7":"Тост шинка/курка · M · 72","8":"Хот-дог класичний · Уточнити в закладі","9":"Хот-дог баварський · Уточнити в закладі","10":"Лаваш фірмовий · Уточнити в закладі","11":"Лаваш з яловичиною · 165","12":"Лаваш з тунцем · 174","13":"Лаваш з тунцем та креветками · 285","14":"Лаваш з куркою · Уточнити в закладі","15":"Лаваш зі свинячим шашликом · Соус солодкий чилі · Уточнити в закладі","16":"Лаваш зі свинячим шашликом · Часниковий соус · Уточнити в закладі","17":"Лаваш з копченими ковбасками · Уточнити в закладі","18":"Лаваш вегетаріанський · Уточнити в закладі","19":"Брускета з прошуто та чері · 195","20":"Томатний суп Гаспачо · 145","21":"Бульйон імбирно-курячий · 157","22":"Круасан «Норвезький сніданок» · 195","23":"Круасан з ростбіфом · 195","24":"Бріош з сирним мусом, авокадо та сальсою · 135","25":"Панкейки зі шпинатом та лососем · 189","26":"Панкейки банан та карамель · 95","27":"Панкейки кюлі манго-маракуйя · 115","28":"Панкейки кюлі полуниця · 95","29":"Панкейки шоколадна паста · 115","30":"Панкейки мед та банан · 95","31":"Англійський сніданок · Уточнити в закладі","32":"Італійський сніданок · Уточнити в закладі","33":"Сніданок з лососем · 179","34":"Омлет зі шпинатом та тунцем · 165","35":"Яєшня з куркою · 195","36":"Крок мадам з шинкою · 155","37":"Крок мадам з мортаделою · 185","38":"Яйця Бенедикт з лососем · 189","39":"Вівсянка · Уточнити в закладі","40":"Вівсянка з полуничним мусом · 140","41":"Вівсянка з тунцем · 159","42":"Млинці з солодким сиром · 2 шт · 73","43":"Млинці з солодким сиром · 3 шт · 93","44":"Млинці з курячим рієтом · 2 шт · 77","45":"Млинці з курячим рієтом · 3 шт · 99","46":"Сирники зі сметаною · 3 шт · 67","47":"Сирники зі сметаною · 5 шт · 87","48":"Сирники мед-банан · 3 шт · 82","49":"Сирники мед-банан · 5 шт · 102","50":"Сирники солена карамель-банан · 3 шт · 82","51":"Сирники солена карамель-банан · 5 шт · 102","52":"Сирники полуничне кюлі · 3 шт · 82","53":"Сирники полуничне кюлі · 5 шт · 102","54":"Салат з тунцем · 175","55":"Салат цезар · 145","56":"Салат грецький · 125","57":"Боул з куркою · 155","58":"Боул з яловичиною · 185","59":"Боул з тунцем · 189","60":"Еспресо · 30 мл · Уточнити в закладі","61":"Американо · 90 мл · Уточнити в закладі","62":"Допіо · 60 мл · Уточнити в закладі","63":"Флет вайт · 250 мл · Уточнити в закладі","64":"Капучино · 250/360 мл · Уточнити в закладі","65":"Лате · 360/450 мл · Уточнити в закладі","66":"Фільтр кава · 52","67":"Афогато · Уточнити в закладі","68":"Мокачино · 360/450 мл · Уточнити в закладі","69":"Ванільний раф · 250/360 мл · Уточнити в закладі","70":"Лате солона карамель · 360/450 мл · Уточнити в закладі","71":"Лате медове · 360/450 мл · Уточнити в закладі","72":"Безлактозне молоко · Уточнити в закладі","73":"Кокосове/бананове молоко · Уточнити в закладі","74":"Шоколадний · Уточнити в закладі","75":"Орео шейк · Уточнити в закладі","76":"ICE лате · Уточнити в закладі","77":"Глясе · Уточнити в закладі","78":"Еспресо тонік · Уточнити в закладі","79":"Бамбл на апельсиновому фреші · Уточнити в закладі","80":"Бамбл на соді · Уточнити в закладі","81":"Апельсиновий фреш · Уточнити в закладі","82":"Грейпфрутовий фреш · Уточнити в закладі","83":"Фреш апельсин/грейпфрут · Уточнити в закладі","84":"Лимонад кавун-м’ята · 95","85":"Лимонад черешня · 79","86":"Лимонад маракуя-огірок · 99","87":"Лимонад кава-черешня · 95","88":"Лимонад кава-маракуя · 99","89":"Bumble bee — Бамбл-бі · 69","90":"Малиновий раф · Уточнити в закладі","91":"Пряна обліпиха · 75","92":"Гарбузове лате · 85","93":"Гарбузовий раф · 89","94":"Какао · Уточнити в закладі","95":"Milk splash · Уточнити в закладі","96":"Гарячий шоколад · 50","97":"Чай фруктовий · 32","98":"Чай малиновий · 29","99":"Живий чай в асортименті · 40","100":"Чай в асортименті · 25","101":"Чай матча · 57","102":"Матча лате · 75","103":"Айс матча лате · 82","104":"Матча оранж · Уточнити в закладі"}

def order_details(data):
    mode = data.get("mode", "menu")
    cutlery = data.get("cutlery", 0)
    if mode not in ("callback", "onsite", "menu") or type(cutlery) is not int or not 0 <= cutlery <= 99:
        raise ValueError("invalid order")
    result = {"mode": mode, "cutlery": cutlery, "items": []}
    if mode in ("callback", "onsite"):
        return result
    items = data.get("items", [])
    if not isinstance(items, list) or len(items) > 40:
        raise ValueError("invalid items")
    seen = set()
    for entry in items:
        if not isinstance(entry, dict):
            raise ValueError("invalid entry")
        idx, qty = entry.get("id"), entry.get("qty")
        if type(idx) is not int or str(idx) not in DISHES or idx in seen or type(qty) is not int or not 1 <= qty <= 99:
            raise ValueError("invalid selection")
        seen.add(idx)
        result["items"].append({"id":idx, "name":DISHES[str(idx)], "qty":qty})
    return result

def order_message(order):
    text = "\nКомплектів приборів: %d" % order["cutlery"]
    if order["mode"] == "onsite":
        return text + "\nГість обере страви в закладі."
    if order["mode"] == "callback":
        return text + "\n☎ Передзвоніть гостю, щоб узгодити страви телефоном. Кошик не передано."
    if not order["items"]:
        return text + "\nБез попереднього вибору страв."
    return text + "\nСтрави:\n" + "\n".join("%d × %s" % (i["qty"], html.escape(i["name"])) for i in order["items"])

def save_booking(rec):
    try:
        with log_lock, open(BOOKINGS_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError as exc:
        print("save error:", exc)


def read_bookings(limit=100):
    if not os.path.exists(BOOKINGS_FILE):
        return []
    with open(BOOKINGS_FILE, encoding="utf-8") as fh:
        rows = [json.loads(x) for x in fh if x.strip()]
    return rows[-limit:][::-1]


def date_ok(date, time_):
    try:
        when = datetime.datetime.strptime(date + " " + time_, "%Y-%m-%d %H:%M")
    except ValueError:
        return False
    now = datetime.datetime.now()
    if when < now + datetime.timedelta(minutes=MIN_ADVANCE_MINUTES):
        return False
    return when <= now + datetime.timedelta(days=MAX_DAYS_AHEAD)


def send_telegram(text):
    url = "https://api.telegram.org/bot%s/sendMessage" % BOT_TOKEN
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return resp.status == 200


class Handler(BaseHTTPRequestHandler):
    server_version = "Booking"
    sys_version = ""

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.client_address[0], fmt % args))

    def client_ip(self):
        if TRUST_PROXY:
            fwd = self.headers.get("X-Forwarded-For", "")
            if fwd:
                return fwd.split(",")[0].strip()
        return self.client_address[0]

    def cors_origin(self):
        origin = (self.headers.get("Origin") or "").rstrip("/")
        if origin and origin in ALLOWED_ORIGINS:
            return origin
        return ""

    def reply(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        origin = self.cors_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"ok": True})
        if self.path.split("?")[0] == "/api/bookings":
            auth = self.headers.get("Authorization", "")
            if not ADMIN_TOKEN or not hmac.compare_digest(auth, "Bearer " + ADMIN_TOKEN):
                return self.reply(401, {"ok": False, "error": "unauthorized"})
            return self.reply(200, {"ok": True, "bookings": read_bookings()})
        self.reply(404, {"ok": False, "error": "not_found"})

    def do_POST(self):
        if self.path != "/api/booking":
            return self.reply(404, {"ok": False, "error": "not_found"})
        if ALLOWED_ORIGINS and not self.cors_origin():
            return self.reply(403, {"ok": False, "error": "origin_not_allowed"})
        if rate_limited(self.client_ip()):
            return self.reply(429, {"ok": False, "error": "too_many_requests"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return self.reply(413, {"ok": False, "error": "bad_size"})
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError
        except Exception:
            return self.reply(400, {"ok": False, "error": "bad_json"})

        # Honeypot: real users never fill this hidden field. Pretend success to bots.
        if data.get("website"):
            return self.reply(200, {"ok": True})

        name = clean(data.get("name"), 80)
        phone = clean(data.get("phone"), 20)
        date = clean(data.get("date"), 10)
        time_ = clean(data.get("time"), 5)
        try:
            guests = int(clean(data.get("guests"), 3) or 2)
        except ValueError:
            guests = 0
        try:
            order = order_details(data)
        except ValueError:
            return self.reply(422, {"ok": False, "error": "invalid_order"})
        comment = clean(data.get("comment"), 300)
        if guests < 1 or guests > MAX_GUESTS or not date_ok(date, time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not name or not PHONE_RE.match(phone) or not DATE_RE.match(date) or not TIME_RE.match(time_):
            return self.reply(422, {"ok": False, "error": "invalid_fields"})
        if not BOT_TOKEN or not CHAT_ID:
            return self.reply(500, {"ok": False, "error": "server_not_configured"})

        text = (
            "<b>Нове бронювання столика</b>\n"
            "%s\n\n"
            "Ім'я: %s\n"
            "Телефон: %s\n"
            "Дата: %s\n"
            "Час: %s\n"
            "Гостей: %s\n"
            "Коментар: %s"
        ) % tuple(html.escape(str(v)) for v in (SITE_NAME, name, phone, date, time_, guests, comment or "-"))
        text += order_message(order)
        if len(text) > 4000:
            return self.reply(422, {"ok": False, "error": "order_too_long"})
        save_booking({"order": order, "created": datetime.datetime.now().isoformat(timespec="seconds"), "name": name, "phone": phone, "date": date, "time": time_, "guests": guests, "comment": comment, "ip": self.client_ip()})
        try:
            send_telegram(text)
        except Exception as exc:
            print("telegram error:", exc)
            return self.reply(502, {"ok": False, "error": "telegram_failed"})
        self.reply(200, {"ok": True})


if __name__ == "__main__":
    print("Booking backend on port %d" % PORT)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
