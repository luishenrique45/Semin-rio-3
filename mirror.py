"""Servidor espelho (porta 8001): serve os mesmos arquivos de static/ a partir de outra origem.
Uso:  python -m uvicorn mirror:app --port 8001
Permite testar o chaveamento entre DOIS servidores com o MESMO conteúdo, sem internet."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                   allow_headers=["*"], expose_headers=["*"])
app.mount("/static", StaticFiles(directory="static"), name="static")
