# Запуск: python3 server.py  (index.html и admin.html лежат рядом)
import hmac, json, os, pathlib, random, re, secrets, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

PASSWORD = os.environ.get("ADMIN_PASSWORD") or "28912345"
AUTH_LOCK = threading.Lock()  # проверки по одной, чтобы замедлить подбор
ROOT = pathlib.Path(__file__).parent
DB = ROOT / "orders.json"
LOCK = threading.Lock()
PLANS = [("1 месяц", 150), ("3 месяца", 400), ("6 месяцев", 700), ("1 год", 1200), ("Безлимит", 9500)]
STATUSES = ["Новая", "Сообщил об оплате", "Оплачено", "Ключ выдан", "Отклонено"]
PROMO_END = 1798743600  # 01.01.2027 00:00, Екатеринбург

def load():
    return json.loads(DB.read_text("utf-8")) if DB.exists() else []

def save(rows):
    tmp = DB.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
    tmp.replace(DB)

class Handler(BaseHTTPRequestHandler):
    timeout = 20

    def reply(self, code, body, kind="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def admin(self):
        with AUTH_LOCK:
            ok = hmac.compare_digest(self.headers.get("X-Password", "").encode("latin-1"), PASSWORD.encode())
            if not ok:
                time.sleep(1)
        if not ok:
            self.reply(401, {"error": "Неверный пароль"})
        return ok

    def do_GET(self):
        path = self.path.split("?")[0]
        pages = {"/": "index.html", "/index.html": "index.html", "/admin": "admin.html"}
        if path in pages:
            self.reply(200, (ROOT / pages[path]).read_bytes(), "text/html")
        elif path == "/api/orders":
            if self.admin():
                with LOCK:
                    self.reply(200, load()[::-1])
        else:
            self.reply(404, {"error": "Не найдено"})

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 2000:
                raise ValueError
            d = json.loads(self.rfile.read(size))
            if self.path == "/api/order":
                self.new_order(d)
            elif self.path == "/api/paid":
                self.change(d["id"], "Сообщил об оплате", only_from="Новая")
            elif self.path == "/api/status":
                if self.admin():
                    if d["status"] not in STATUSES:
                        raise ValueError
                    self.change(d["id"], d["status"])
            else:
                self.reply(404, {"error": "Не найдено"})
        except (ValueError, KeyError, TypeError):
            self.reply(400, {"error": "Неверные данные"})

    def new_order(self, d):
        email = str(d["email"]).strip()
        plan, extra = int(d["plan"]), int(d["extra"])
        if len(email) > 100 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise ValueError
        if not (0 <= plan < len(PLANS) and 0 <= extra <= 20):
            raise ValueError
        name, price = PLANS[plan]
        if d.get("promo") and time.time() < PROMO_END:
            price = int(price * 0.85 + 0.5)
        total = price + extra * 65
        with LOCK:
            rows = load()
            if len(rows) >= 5000:
                return self.reply(503, {"error": "Список заявок заполнен"})
            used = {r["sum"] for r in rows if r["status"] in STATUSES[:2]}
            free = [s for s in (f"{total},{k:02d}" for k in range(1, 100)) if s not in used]
            row = {"id": secrets.token_urlsafe(12), "time": int(time.time()), "email": email,
                   "plan": name, "devices": 3 + extra, "sum": random.choice(free or [f"{total},99"]),
                   "status": "Новая"}
            save(rows + [row])
        self.reply(200, {"id": row["id"], "sum": row["sum"]})

    def change(self, order_id, status, only_from=None):
        with LOCK:
            rows = load()
            for r in rows:
                if r["id"] == order_id:
                    if only_from in (None, r["status"]):
                        r["status"] = status
                        save(rows)
                    return self.reply(200, {"ok": True})
        self.reply(404, {"error": "Заявка не найдена"})

if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 8000))), Handler).serve_forever()
