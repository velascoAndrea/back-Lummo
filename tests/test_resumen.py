import json
import httpx
import pytest
from app.core import resumen as r
from .conftest import API

BUENO = {"texto": "Tienes una base sólida y con práctica constante puedes seguir subiendo tu resultado.",
         "fortalezas": ["Geometría"], "prioridades": ["Álgebra"], "pasos": ["Repasa ecuaciones lineales cada día."]}


@pytest.fixture
def token(intento, diag):
    t = intento(diag("— Redacción v"))
    t.seccion(1, 12)
    return t.post("finalizar").json()["token_reporte"], t.email


def falso(monkeypatch, contenido, estado=200):
    llamadas = []
    def post(url, **kw):
        llamadas.append({"url": url, **kw})
        if isinstance(contenido, Exception):
            raise contenido
        return httpx.Response(estado, json={"choices": [{"message": {"content": contenido}}]}, request=httpx.Request("POST", url))
    monkeypatch.setattr(r.httpx, "post", post)
    return llamadas


def test_sin_clave_usa_reglas(c, token, monkeypatch):
    ll = falso(monkeypatch, "{}")
    rep = c.get(f"{API}/reportes/{token[0]}").json()
    assert rep["resumen"]["texto"] and not rep["resumen_ia_pendiente"]
    assert c.post(f"{API}/reportes/{token[0]}/resumen").json()["con_ia"] is False and not ll


def test_con_ia_una_sola_llamada_y_sin_datos_personales(c, token, monkeypatch):
    monkeypatch.setenv("IA_API_KEY", "clave")
    ll = falso(monkeypatch, json.dumps(BUENO, ensure_ascii=False))
    assert c.get(f"{API}/reportes/{token[0]}").json()["resumen_ia_pendiente"]
    for _ in range(3):
        x = c.post(f"{API}/reportes/{token[0]}/resumen").json()
        assert x["con_ia"] and x["resumen"]["texto"] == BUENO["texto"]
    assert len(ll) == 1
    enviado = json.dumps(ll[0]["json"], ensure_ascii=False)
    assert token[1] not in enviado and "Privada" not in enviado
    assert ll[0]["url"] == "https://api.groq.com/openai/v1/chat/completions"
    rep = c.get(f"{API}/reportes/{token[0]}").json()
    assert rep["resumen"]["texto"] == BUENO["texto"] and rep["nivel_global"] == "medio"


@pytest.mark.parametrize("contenido,estado", [
    (httpx.ConnectTimeout("x"), 200), ("esto no es json", 200), ("{}", 200), ("[]", 200), ("null", 200), (json.dumps(BUENO), 429),
    (json.dumps({**BUENO, "texto": BUENO["texto"] + " Sacaste 999 puntos."}), 200),
    (json.dumps({**BUENO, "pasos": []}), 200), (json.dumps({**BUENO, "fortalezas": "x"}), 200)])
def test_fallos_de_ia_no_rompen_y_tienen_limite(c, token, monkeypatch, contenido, estado):
    monkeypatch.setenv("IA_API_KEY", "clave")
    ll = falso(monkeypatch, contenido, estado)
    for _ in range(5):
        x = c.post(f"{API}/reportes/{token[0]}/resumen")
        assert x.status_code == 200 and not x.json()["con_ia"] and x.json()["resumen"]["texto"]
    assert len(ll) == 3


def test_token_invalido(c):
    assert c.post(f"{API}/reportes/no-existe/resumen").status_code == 404
