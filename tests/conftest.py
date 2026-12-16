"""Pruebas de integración contra PostgreSQL en una base aparte.

    docker exec backend-db-1 createdb -U lummo lummo_test     # una sola vez
    docker run --rm --network backend_default -v "$PWD":/app \
      -e DATABASE_URL=postgresql://lummo:lummo_dev@db:5432/lummo_test \
      backend-backend sh -c "pip install -q pytest && python -m pytest -q"

Borran y recrean todas las tablas: se niegan a correr si la base no termina en _test.
"""
import itertools
import os
import pytest

if not os.getenv("DATABASE_URL", "").split("?")[0].endswith("_test"):
    pytest.exit("DATABASE_URL debe apuntar a una base terminada en _test", returncode=2)
os.environ.pop("IA_API_KEY", None)

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app.database import engine, Base, SessionLocal  # noqa: E402
from app import models as m  # noqa: E402
from app.seed import run_seed  # noqa: E402
from app.core.paa_default import SECCIONES, _norm, _subtemas_del_tipo  # noqa: E402

_n = itertools.count(1)
API = "/api/v1"


def llenar_banco(db, reserva=3):
    """Banco sintético: lo que pide el PAA más `reserva` por tema y tipo."""
    paa = db.query(m.TipoDiagnostico).filter_by(nombre="PAA").one()
    subtemas = _subtemas_del_tipo(db, paa.id)
    i = 0
    for clave, s in SECCIONES.items():
        for nombre, om, esc in s["temas"]:
            sub = subtemas[_norm(nombre)]
            for tipo, cuantas in ((1, om + reserva), (2, esc + reserva if esc else 0)):
                for _ in range(cuantas):
                    i += 1
                    p = m.Pregunta(subtema_id=sub.id, tipo_pregunta_id=tipo, codigo=f"T{i}", nivel="medio",
                                   enunciado=f"[{s['nombre']} · {nombre}] Pregunta de prueba {i}", activo=True)
                    if tipo == 1:
                        p.respuestas = [m.Respuesta(texto=f"Opción {x}", es_correcta=x == 1, orden=x,
                                                    explicacion="Porque sí." if x == 1 else None) for x in range(4)]
                    else:
                        p.respuestas = [m.Respuesta(texto="5/7", es_correcta=True, orden=0, explicacion="Es 5/7.")]
                    db.add(p)
                    db.flush()
                    for d in db.query(m.Diagnostico).filter_by(tipo_diagnostico_id=paa.id):
                        secc = db.query(m.DiagSeccionTema).join(m.DiagSeccion, m.DiagSeccion.id == m.DiagSeccionTema.seccion_id)
                        if secc.filter(m.DiagSeccion.diagnostico_id == d.id, m.DiagSeccionTema.subtema_id == sub.id).first():
                            db.add(m.DiagPregunta(diagnostico_id=d.id, pregunta_id=p.id, orden=1000 + i))
    db.add(m.Formula(diagnostico_id=1, nombre="Área", contenido="A = b·h", orden=0))
    completo = db.query(m.Diagnostico).filter(m.Diagnostico.nombre.ilike("%completo%")).one()
    db.add(m.Formula(diagnostico_id=completo.id, nombre="Área", contenido="A = b·h", orden=0))
    db.commit()


@pytest.fixture(scope="session", autouse=True)
def _base():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    db = SessionLocal()
    run_seed(db)
    llenar_banco(db)
    db.close()


@pytest.fixture
def db():
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture(scope="session")
def c():
    return TestClient(app)


@pytest.fixture(scope="session")
def admin(c):
    r = c.post(f"{API}/auth/login", json={"email": "admin@lummo.gt", "password": "LummoAdmin2025!"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def diag(db):
    def _(texto):
        return db.query(m.Diagnostico).filter(m.Diagnostico.nombre.ilike(f"%{texto}%"), m.Diagnostico.activo == True).one().id
    return _


class Intento:
    """Cliente de un estudiante que presenta un diagnóstico."""
    def __init__(self, c, diag_id, email=None):
        self.c, self.email = c, email or f"est{next(_n)}@example.com"
        r = c.post(f"{API}/diagnosticos/iniciar", json={"nombre": "Ana Privada", "email": self.email, "diagnostico_id": diag_id})
        assert r.status_code == 200, r.text
        self.ini = r.json()
        self.id = self.ini["resultado_id"]
        self.h = {"Authorization": f"Bearer {self.ini['sesion_token']}"}

    def get(self):
        r = self.c.get(f"{API}/diagnosticos/{self.id}/preguntas", headers=self.h)
        assert r.status_code == 200, r.text
        return r.json()

    def post(self, ruta, **kw):
        return self.c.post(f"{API}/diagnosticos/{self.id}/{ruta}", headers=self.h, **kw)

    def empezar(self, orden):
        r = self.post(f"secciones/{orden}/iniciar")
        assert r.status_code == 200, r.text
        return r.json()

    def responder(self, p, bien):
        if p["tipo"] == "respuesta_escrita":
            cuerpo = {"pregunta_id": p["id"], "respuesta_texto": self._buena(p) if bien else "nunca"}
        else:
            buena = self._buena(p)
            cuerpo = {"pregunta_id": p["id"], "respuesta_id": buena if bien else next(o["id"] for o in p["opciones"] if o["id"] != buena)}
        r = self.post("responder", json=cuerpo)
        assert r.status_code == 200, r.text
        assert r.json()["es_correcta"] is bien
        return r.json()

    def _buena(self, p):
        s = SessionLocal()
        r = s.query(m.Respuesta).filter_by(pregunta_id=p["id"], es_correcta=True).first()
        s.close()
        return r.texto if p["tipo"] == "respuesta_escrita" else r.id

    def seccion(self, orden, correctas, en_blanco=0):
        """Presenta una sección completa con N correctas y la termina."""
        ps = self.empezar(orden)["preguntas"]
        for i, p in enumerate(ps[:len(ps) - en_blanco]):
            self.responder(p, i < correctas)
        r = self.post(f"secciones/{orden}/finalizar")
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def intento(c):
    return lambda diag_id, email=None: Intento(c, diag_id, email)
