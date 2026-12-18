"""PoC Handover Preditivo TV 3.0 - Módulos A (simulador) e B (motor de IA)."""
import asyncio
import json
import os
import socket
import threading
import time
from collections import deque
from contextlib import asynccontextmanager

import numpy as np
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from sklearn.linear_model import LinearRegression

# ---------- Parâmetros ----------
SNR_NORMAL = 25.0          # dB, regime estável
SNR_CRITICAL = 12.0        # dB, abaixo disso a imagem OTA trava
SNR_RECOVER = 16.0         # dB, limiar mínimo estável para failback OTA
WINDOW = 10                # amostras (segundos) na janela deslizante
HORIZON_PREPARE = 3        # prevê t+3 s (conforme o escopo)
MIN_PREPARE_S = 1          # mínimo de segundos entre preparar e trocar
SWITCH_MARGIN_EMERG = 0.5  # se o SNR chegar a crítico + 0,5 dB, troca SEMPRE (emergência)
RETRY_AFTER_S = 5          # se o IP falhar ao carregar, espera antes de tentar de novo
STABLE_FAILBACK_S = 5      # segundos estáveis acima de SNR_RECOVER para retornar ao OTA
IP_URI = "/static/ip.mp4"


# ---------- Módulo A: simulador de telemetria ----------
class SignalSimulator:
    def __init__(self):
        self.snr = SNR_NORMAL
        self.mode = "normal"  # normal | degrading | recovering

    def step(self):
        if self.mode == "degrading":
            self.snr -= 0.8
        elif self.mode == "recovering":
            self.snr += 1.0
            if self.snr >= SNR_NORMAL:
                self.snr = SNR_NORMAL
                self.mode = "normal"
        self.snr = max(3.0, min(SNR_NORMAL + 2, self.snr))
        return round(self.snr + np.random.normal(0, 0.25), 2)


# ---------- Módulo B: motor de predição ----------
class Predictor:
    def __init__(self):
        self.buf = deque(maxlen=WINDOW)

    def update(self, snr):
        self.buf.append(snr)

    def predict(self, horizon):
        if len(self.buf) < WINDOW:
            return None, 0.0
        y = np.array(self.buf)
        x = np.arange(len(y)).reshape(-1, 1)
        m = LinearRegression().fit(x, y)
        return float(m.predict([[len(y) - 1 + horizon]])[0]), float(m.coef_[0])


sim, pred = SignalSimulator(), Predictor()
clients: set[WebSocket] = set()
state = {
    "source": "OTA",
    "prepared": False,
    "stable": 0,
    "running": False,
    "prep_t": 0,
    "ip_ready": False,
    "retry_at": 0.0,
}


def reset_all():
    sim.snr, sim.mode = SNR_NORMAL, "normal"
    pred.buf.clear()
    state.update(
        source="OTA",
        prepared=False,
        stable=0,
        running=False,
        prep_t=0,
        ip_ready=False,
        retry_at=0.0,
    )


async def broadcast(msg: dict):
    payload = json.dumps(msg)
    for ws in list(clients):
        try:
            await ws.send_text(payload)
        except Exception:
            clients.discard(ws)


async def loop():
    t = 0
    while True:
        await asyncio.sleep(1)
        t += 1
        snr = sim.step()
        pred.update(snr)
        p3, slope = pred.predict(HORIZON_PREPARE)
        risk = p3 is not None and p3 < SNR_CRITICAL and slope < -0.2
        status = "RISCO_DE_QUEDA_IMINENTE" if risk else "NORMAL"
        await broadcast({
            "type": "TELEMETRY",
            "t": t,
            "snr": snr,
            "pred": p3,
            "slope": slope,
            "status": status,
            "source": state["source"],
            "critical": SNR_CRITICAL,
            "horizon": HORIZON_PREPARE,
        })

        if not state["running"]:
            continue  # só decide handover depois que o player clicou em Iniciar

        if state["source"] == "OTA":
            # "forced" = o sinal chegou ao limiar mínimo: troca obrigatória para evitar perda
            forced = snr <= SNR_CRITICAL + SWITCH_MARGIN_EMERG
            can_try = time.monotonic() >= state["retry_at"]
            if (risk or forced) and not state["prepared"] and can_try:
                state.update(prepared=True, prep_t=t, ip_ready=False)
                reason = (
                    f"previsto {p3:.1f} dB em t+{HORIZON_PREPARE}s"
                    if p3 is not None and risk
                    else f"sinal próximo ao limite ({snr:.1f} dB)"
                )
                await broadcast({"type": "PREPARE_HANDOVER", "uri": IP_URI, "reason": reason})
            if state["prepared"]:
                waited = t - state["prep_t"]
                if forced or (state["ip_ready"] and waited >= MIN_PREPARE_S):
                    state.update(source="IP", prepared=False, stable=0)
                    await broadcast({"type": "SWITCH_SOURCE", "target": "IP"})
        elif state["source"] == "IP":
            if snr >= SNR_RECOVER and slope >= -0.1:
                state["stable"] += 1
                if state["stable"] >= STABLE_FAILBACK_S:
                    state.update(source="OTA", prepared=False, stable=0)
                    await broadcast({"type": "SWITCH_SOURCE", "target": "OTA"})
            else:
                state["stable"] = 0


MIRROR_PORT = int(os.environ.get("MIRROR_PORT", "8001"))


def _can_bind(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _pick_mirror_port(preferred: int) -> int:
    for p in [preferred, *range(8001, 8100), *range(8801, 8900)]:
        if _can_bind(p):
            return p
    return preferred


def start_mirror(port: int):
    """Sobe o servidor espelho caso o server.py seja executado isoladamente."""
    from mirror import app as mirror_app

    config = uvicorn.Config(mirror_app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    server.run()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global MIRROR_PORT
    if os.environ.get("EMBED_MIRROR", "1") != "0":
        if _can_bind(MIRROR_PORT):
            threading.Thread(target=start_mirror, args=(MIRROR_PORT,), daemon=True).start()
        else:
            # Se a porta 8001 já não tem espelho ativo, escolhe outra porta livre
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                already_up = s.connect_ex(("127.0.0.1", MIRROR_PORT)) == 0
            if not already_up:
                MIRROR_PORT = _pick_mirror_port(MIRROR_PORT + 1)
                threading.Thread(target=start_mirror, args=(MIRROR_PORT,), daemon=True).start()
    task = asyncio.create_task(loop())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(lifespan=lifespan)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    clients.add(ws)
    try:
        while True:
            cmd = json.loads(await ws.receive_text())
            c = cmd.get("cmd")
            if c == "start":
                reset_all()
                state["running"] = True
            elif c == "ip_failed":
                state.update(
                    source="OTA",
                    prepared=False,
                    ip_ready=False,
                    retry_at=time.monotonic() + RETRY_AFTER_S,
                )
            elif c == "ip_ready" and state["prepared"]:
                state["ip_ready"] = True
            elif c == "degrade" and state["running"]:
                sim.mode = "degrading"
                state["stable"] = 0
            elif c == "recover" and state["running"]:
                sim.mode = "recovering"
    except WebSocketDisconnect:
        clients.discard(ws)


app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/config.js")
def config_js():
    return Response(
        f"window.APP_CONFIG = {json.dumps({'mirrorPort': MIRROR_PORT})};",
        media_type="application/javascript",
    )


@app.get("/")
def index():
    return FileResponse("static/index.html")
