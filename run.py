"""Sobe os DOIS servidores locais de uma vez:
   - servidor principal (OTA + WebSocket + página) em http://localhost:8000 (ou próxima porta livre)
   - servidor espelho (mesmo conteúdo, outra origem)  em http://localhost:8001 (ou próxima porta livre)
Uso:  python run.py      (Ctrl+C encerra os dois)"""
import os
import socket
import subprocess
import sys


def pick_port(preferred: int, exclude: set[int] = frozenset()) -> int:
    candidates = [preferred, *range(8000, 8100), *range(8800, 8900)]
    for port in candidates:
        if port in exclude:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("Nenhuma porta TCP disponível encontrada entre 8000-8899")


main_port = pick_port(8000)
mirror_port = pick_port(8001, exclude={main_port})

env = os.environ.copy()
env["EMBED_MIRROR"] = "0"
env["MIRROR_PORT"] = str(mirror_port)

procs = [
    subprocess.Popen([sys.executable, "-m", "uvicorn", "server:app", "--host", "127.0.0.1", "--port", str(main_port)], env=env),
    subprocess.Popen([sys.executable, "-m", "uvicorn", "mirror:app", "--host", "127.0.0.1", "--port", str(mirror_port)], env=env),
]
if main_port != 8000 or mirror_port != 8001:
    print(f"\n[Aviso] Porta 8000/8001 ocupada ou reservada pelo Windows; usando {main_port} e {mirror_port}.")
print(f"\nAbra http://localhost:{main_port}  |  espelho em http://localhost:{mirror_port}\n")
try:
    for p in procs:
        p.wait()
except KeyboardInterrupt:
    pass
finally:
    for p in procs:
        if p.poll() is None:
            p.terminate()
    for p in procs:
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.kill()
