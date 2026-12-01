"""冒烟验证：真实 uvicorn 服务器 + HTTP 请求。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["DATABASE_URL"] = "sqlite:///./dev.db"
os.environ["DEPLOYMENT_MODE"] = "private"

import threading
import time

import httpx
import uvicorn

from app.main import create_app

app = create_app()
config = uvicorn.Config(app, host="127.0.0.1", port=8765, log_level="warning")
server = uvicorn.Server(config)
t = threading.Thread(target=server.run, daemon=True)
t.start()

for _ in range(50):
    if server.started:
        break
    time.sleep(0.2)

with httpx.Client(base_url="http://127.0.0.1:8765") as c:
    h = c.get("/api/health")
    s = c.get("/api/system/config")
    print("HEALTH", h.status_code, h.json())
    print("CONFIG", s.status_code, s.json())

server.should_exit = True
t.join(timeout=5)

os.remove("./dev.db")
print("SMOKE_OK")
