import pytest
from app import models as m
from .conftest import API


def est(c, h, d, **cambios):
    e = c.get(f"{API}/admin/diagnosticos/{d}/estructura", headers=h).json()
    return {"umbral_bajo": e["umbral_bajo"], "umbral_medio": e["umbral_medio"], "secciones": e["secciones"], **cambios}


def nuevo(c, h, **kw):
    r = c.post(f"{API}/admin/diagnosticos", headers=h, json={"tipo_diagnostico_id": 1, "nombre": "Prueba", **kw})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_requiere_admin(c):
    for ruta in ("escalas", "punteos", "diagnosticos/1/estructura"):
        assert c.get(f"{API}/admin/{ruta}").status_code == 401
    assert c.put(f"{API}/admin/diagnosticos/1/estructura", json={"secciones": []}).status_code == 401


@pytest.mark.parametrize("formato,total,secciones", [("paa_completo", 125, 3), ("paa_lectura", 45, 1), ("paa_redaccion", 25, 1), ("paa_matematica", 55, 1)])
def test_crear_con_formato(c, admin, intento, formato, total, secciones):
    d = nuevo(c, admin, formato=formato)
    assert intento(d).ini["total_preguntas"] == total
    e = c.get(f"{API}/admin/diagnosticos/{d}/estructura", headers=admin).json()
    assert e["activa"] and len(e["secciones"]) == secciones and sum(s["total_esperado"] for s in e["secciones"]) == total
    assert bool(c.get(f"{API}/admin/diagnosticos/{d}/formulas", headers=admin).json()) is ("mat" in formato or "comp" in formato)
    c.put(f"{API}/admin/diagnosticos/{d}", headers=admin, json={"activo": False})


def test_estructura_personalizada_con_otra_escala(c, admin, intento):
    escala = c.post(f"{API}/admin/escalas", headers=admin, json={"nombre": "Sobre 10", "minimo": 0, "maximo": 10, "valores": list(range(11))}).json()
    d = nuevo(c, admin, formato="paa_matematica")
    e = est(c, admin, d, umbral_bajo=50, umbral_medio=80)
    s = e["secciones"][0]
    s.update(nombre="Álgebra", area="Álgebra", escala_id=escala["id"], tiempo_minutos=None, mostrar_formulario=False, cierre_automatico=True)
    s["temas"] = [{"subtema_id": t["subtema_id"], "opcion_multiple": 8, "escritas": 2} for t in s["temas"] if t["subtema"] == "Álgebra"]
    r = c.put(f"{API}/admin/diagnosticos/{d}/estructura", headers=admin, json=e)
    assert r.status_code == 200, r.text
    assert r.json()["secciones"][0]["cierre_automatico"] is False     # sin tiempo no hay nada que cerrar
    t = intento(d)
    ini = t.empezar(1)
    assert len(ini["preguntas"]) == 10 and ini["tiempo_restante_segundos"] is None and ini["formulario"] == []
    out = t.seccion(1, 8)
    assert out["area"]["puntaje"] == 8 and out["area"]["nivel"] == "medio"
    t.post("finalizar")
    assert c.delete(f"{API}/admin/escalas/{escala['id']}", headers=admin).status_code == 409
    # Volver al formato simple
    assert c.delete(f"{API}/admin/diagnosticos/{d}/estructura", headers=admin).json()["activa"] is False
    assert intento(d).get()["secciones"] == []
    assert c.delete(f"{API}/admin/escalas/{escala['id']}", headers=admin).status_code == 200
    c.put(f"{API}/admin/diagnosticos/{d}", headers=admin, json={"activo": False})


def test_validaciones_de_estructura(c, admin, diag):
    d = diag("completo")
    url = f"{API}/admin/diagnosticos/{d}/estructura"
    put = lambda b: c.put(url, headers=admin, json=b).status_code
    assert put(est(c, admin, d, umbral_bajo=70)) == 400
    assert put(est(c, admin, d, secciones=[])) == 400
    for cambio in (lambda s: s[1].update(nombre="Lectura"), lambda s: s[1].update(escala_id=None),
                   lambda s: s[0].update(temas=[]), lambda s: s[1].update(temas=s[0]["temas"]),
                   lambda s: s[0]["temas"].append(s[0]["temas"][0]), lambda s: s[0].update(area="  ")):
        b = est(c, admin, d)
        cambio(b["secciones"])
        assert put(b) == 400
    b = est(c, admin, d); b["secciones"][0]["temas"][0]["opcion_multiple"] = -1
    assert put(b) == 422
    b = est(c, admin, d); b["secciones"][2]["escala_id"] = 9999
    assert put(b) == 404
    assert c.get(f"{API}/admin/diagnosticos/99999/estructura", headers=admin).status_code == 404
    assert put(est(c, admin, d)) == 200


def test_editar_no_altera_intentos_iniciados(c, admin, intento):
    d = nuevo(c, admin, formato="paa_redaccion")
    t = intento(d)
    ids = [p["id"] for p in t.empezar(1)["preguntas"]]
    b = est(c, admin, d)
    b["secciones"][0]["tiempo_minutos"] = 5
    b["secciones"][0]["temas"][0]["opcion_multiple"] = 1
    assert c.put(f"{API}/admin/diagnosticos/{d}/estructura", headers=admin, json=b).status_code == 200
    assert [p["id"] for p in t.get()["preguntas"]] == ids and t.get()["tiempo_limite_minutos"] == 30
    assert len(intento(d).empezar(1)["preguntas"]) == 21
    c.put(f"{API}/admin/diagnosticos/{d}", headers=admin, json={"activo": False})


def test_banco_incompleto_se_avisa_y_se_estima(c, admin, intento, db):
    d = nuevo(c, admin, formato="paa_matematica")
    ids = [p for (p,) in db.query(m.DiagPregunta.pregunta_id).join(m.Pregunta, m.Pregunta.id == m.DiagPregunta.pregunta_id)
           .filter(m.DiagPregunta.diagnostico_id == d, m.Pregunta.tipo_pregunta_id == 2)]
    for p in ids:
        assert c.delete(f"{API}/admin/diagnosticos/{d}/preguntas/{p}", headers=admin).status_code == 200
    s = c.get(f"{API}/admin/diagnosticos/{d}/estructura", headers=admin).json()["secciones"][0]
    assert (s["total"], s["total_esperado"]) == (45, 55) and all(t["banco_escritas"] == 0 for t in s["temas"])
    r = intento(d).seccion(1, 45)
    assert r["area"]["puntaje"] == 800 and r["area"]["estimado"]
    c.put(f"{API}/admin/diagnosticos/{d}", headers=admin, json={"activo": False})


def test_banco_vacio_no_se_ofrece(c, admin, db):
    d = nuevo(c, admin, formato="paa_redaccion")
    db.query(m.DiagPregunta).filter_by(diagnostico_id=d).delete(); db.commit()
    assert d not in [x["id"] for t in c.get(f"{API}/diagnosticos/catalogo").json() for x in t["diagnosticos"]]
    r = c.post(f"{API}/diagnosticos/iniciar", json={"nombre": "x", "email": "vacio@example.com", "diagnostico_id": d})
    assert r.status_code == 409


def test_escalas(c, admin):
    es = c.get(f"{API}/admin/escalas", headers=admin).json()
    mate = next(e for e in es if e["nombre"] == "PAA Matemática")
    assert mate["total_aciertos"] == 55 and mate["usada_en"] and "704" in mate["nota"]
    url = f"{API}/admin/escalas/{mate['id']}"
    cuerpo = {k: mate[k] for k in ("nombre", "minimo", "maximo", "valores", "fuente", "nota")}
    malo = {**cuerpo, "valores": cuerpo["valores"][:48] + [704] + cuerpo["valores"][49:]}
    r = c.put(url, headers=admin, json=malo)
    assert r.status_code == 400 and "48 aciertos" in r.json()["detail"]
    assert c.put(url, headers=admin, json={**cuerpo, "maximo": 700}).status_code == 400
    assert c.put(url, headers=admin, json={**cuerpo, "nombre": "PAA Lectura y Redacción"}).status_code == 409
    assert c.put(url, headers=admin, json=cuerpo).status_code == 200
    assert c.delete(url, headers=admin).status_code == 409


def test_punteos_y_detalle_del_estudiante(c, admin, intento, diag):
    t = intento(diag("completo"), "punteo@example.com")
    for o, n in ((1, 20), (2, 12), (3, 30)):
        t.seccion(o, n)
    t.post("finalizar")
    p = c.get(f"{API}/admin/punteos", headers=admin, params={"busqueda": "punteo@"}).json()
    assert p["total"] == 1
    it = p["items"][0]
    assert it["puntaje"] == 470 + 588 and [s["correctas"] for s in it["secciones"]] == [20, 12, 30]
    assert it["areas"][0]["aciertos_tabla"] == 32 and "÷ 12" in it["global"]["formula"]
    assert c.get(f"{API}/admin/punteos", headers=admin, params={"busqueda": "punteo@", "nivel": "alto"}).json()["total"] == 0
    det = c.get(f"{API}/admin/analytics/estudiantes/{it['usuario_id']}", headers=admin).json()
    assert det["intentos"][0]["punteo"]["puntaje"] == 1058 and det["intentos"][0]["puntaje"] == 54.8
    assert c.get(f"{API}/admin/analytics/resumen", headers=admin).status_code == 200
    ds = c.get(f"{API}/admin/diagnosticos", headers=admin).json()
    assert next(x for x in ds if x["id"] == diag("completo"))["total_preguntas"] == 125
