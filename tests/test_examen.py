from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import pytest
from app import models as m
from app.core.paa_default import configurar_paa, LENGUAJE, MATEMATICA
from .conftest import API


def test_catalogo_separa_lectura_y_redaccion(c):
    paa = next(t for t in c.get(f"{API}/diagnosticos/catalogo").json() if t["nombre"] == "PAA")
    d = {x["nombre"]: x for x in paa["diagnosticos"]}
    assert len(d) == 4 and not any("Lectura y Redacción" in n for n in d)
    comp = d["Diagnóstico PAA Completo v1.0"]
    assert (comp["total_preguntas"], comp["tiempo_limite_minutos"]) == (125, 140)
    assert [(s["nombre"], s["total"], s["tiempo_minutos"]) for s in comp["secciones"]] == [
        ("Lectura", 45, 50), ("Redacción", 25, 30), ("Matemática", 55, 60)]
    assert d["Diagnóstico PAA — Redacción v1.0"]["total_preguntas"] == 25


def test_examen_completo(intento, diag, c, db):
    t = intento(diag("completo"))
    e = t.get()
    assert e["preguntas"] == [] and e["seccion_actual"] is None
    assert [s["estado"] for s in e["secciones"]] == ["pendiente"] * 3
    # No se puede saltar el orden, ni responder o terminar antes de empezar
    assert t.post("secciones/2/iniciar").status_code == 409
    assert t.post("secciones/1/finalizar").status_code == 409
    assert t.post("secciones/9/iniciar").status_code == 404
    assert t.post("finalizar").status_code == 409

    lec = t.empezar(1)
    assert len(lec["preguntas"]) == 45 and lec["tiempo_limite_minutos"] == 50
    assert 2990 <= lec["tiempo_restante_segundos"] <= 3000
    assert lec["formulario"] == [] and not any(p["mostrar_formulario"] for p in lec["preguntas"])
    # Recargar conserva las mismas preguntas y el mismo orden
    assert [p["id"] for p in t.get()["preguntas"]] == [p["id"] for p in lec["preguntas"]]
    assert "es_correcta" not in str(lec["preguntas"])

    r = t.seccion(1, 30)
    assert (r["seccion"]["correctas"], r["seccion"]["nivel"], r["seccion"]["porcentaje"]) == (30, "alto", 66.7)
    assert r["area"] is None            # Lenguaje aún no está completo
    assert t.post("secciones/1/iniciar").status_code == 409
    assert t.post("responder", json={"pregunta_id": lec["preguntas"][0]["id"], "respuesta_id": 1}).status_code == 409
    assert t.post("secciones/1/finalizar").json()["seccion"]["correctas"] == 30   # idempotente

    r = t.seccion(2, 16, en_blanco=4)
    assert (r["seccion"]["correctas"], r["seccion"]["respondidas"], r["seccion"]["nivel"]) == (16, 21, "medio")
    assert (r["area"]["area"], r["area"]["correctas"], r["area"]["puntaje"], r["area"]["nivel"]) == ("Lenguaje", 46, 588, "medio")

    mate = t.empezar(3)
    tipos = [p["tipo"] for p in mate["preguntas"]]
    assert tipos == ["opcion_multiple"] * 45 + ["respuesta_escrita"] * 10
    assert mate["formulario"] and all(p["mostrar_formulario"] for p in mate["preguntas"])
    assert all(p["opciones"] == [] for p in mate["preguntas"][45:])
    r = t.seccion(3, 37)
    assert (r["area"]["puntaje"], r["area"]["nivel"]) == (650, "alto")

    f = t.post("finalizar").json()
    assert f["puntaje_global"] == round((588 + 650 - 400) / 12, 1) == 69.8 and f["nivel_global"] == "alto"
    assert t.post("finalizar").status_code == 400

    rep = c.get(f"{API}/reportes/{f['token_reporte']}").json()
    assert rep["puntaje"]["puntaje"] == 1238 and rep["puntaje"]["maximo"] == 1600 and not rep["puntaje"]["estimado"]
    assert rep["puntaje"]["global"]["formula"] == "(588 + 650 − 400) ÷ 12 = 69.8 %"
    assert [a["puntaje"] for a in rep["puntaje"]["areas"]] == [588, 650]
    assert Counter(x["seccion"] for x in rep["resumen_preguntas"]) == {"Lectura": 45, "Redacción": 25, "Matemática": 55}
    assert sum(not x["respondida"] for x in rep["resumen_preguntas"]) == 4
    assert rep["resumen"]["texto"] and any("4 preguntas sin responder" in p for p in rep["resumen"]["pasos"])
    assert any("En Redacción te falta 1 acierto para llegar a nivel alto" in p for p in rep["resumen"]["pasos"])
    assert sum(h["total"] for h in rep["heatmap"]) == 125 and sum(h["correctas"] for h in rep["heatmap"]) == 83
    # Volver a entrar con el mismo correo lleva al reporte
    again = intento(diag("completo"), t.email).ini
    assert again["ya_existe"] and again["token_reporte"] == f["token_reporte"]


def test_distribucion_por_tema_y_azar(intento, diag, db):
    vistos = []
    for _ in range(6):
        t = intento(diag("completo"))
        filas = db.query(m.ResultadoSeccion).filter_by(resultado_diag_id=t.id).order_by(m.ResultadoSeccion.orden).all()
        for f in filas:
            assert len(set(f.pregunta_ids)) == len(f.pregunta_ids)
        cuenta = lambda ids: Counter((s, tp) for s, tp in db.query(m.Subtema.nombre, m.Pregunta.tipo_pregunta_id)
                                     .join(m.Pregunta).filter(m.Pregunta.id.in_(ids)))
        assert set(cuenta(filas[0].pregunta_ids).values()) == {9} and set(cuenta(filas[1].pregunta_ids).values()) == {5}
        assert cuenta(filas[2].pregunta_ids) == {
            ("Aritmética", 1): 12, ("Álgebra", 1): 16, ("Geometría", 1): 8, ("Análisis de Datos y Probabilidad", 1): 9,
            ("Aritmética", 2): 3, ("Álgebra", 2): 4, ("Geometría", 2): 2, ("Análisis de Datos y Probabilidad", 2): 1}
        vistos.append(tuple(tuple(f.pregunta_ids) for f in filas))
    for i in range(3):
        assert len({v[i] for v in vistos}) == 6                    # distinto orden
        assert len({frozenset(v[i]) for v in vistos}) > 1          # distintas preguntas


@pytest.mark.parametrize("nombre,orden,bien,nivel,puntaje", [
    ("— Lectura v", 1, 18, "bajo", None), ("— Lectura v", 1, 19, "medio", None),
    ("— Redacción v", 1, 17, "alto", None),
    ("Matemática", 1, 22, "bajo", 491), ("Matemática", 1, 36, "medio", 642), ("Matemática", 1, 55, "alto", 800)])
def test_diagnosticos_por_area(intento, diag, c, nombre, orden, bien, nivel, puntaje):
    t = intento(diag(nombre))
    t.seccion(1, bien)
    f = t.post("finalizar").json()
    rep = c.get(f"{API}/reportes/{f['token_reporte']}").json()
    assert f["nivel_global"] == nivel and rep["puntaje"]["puntaje"] == puntaje


def test_todo_en_blanco_y_todo_correcto(intento, diag, c):
    for bien, blanco, puntos, nivel in ((0, 999, 400, "bajo"), (999, 0, 1600, "alto")):
        t = intento(diag("completo"))
        for o, n in ((1, 45), (2, 25), (3, 55)):
            t.seccion(o, min(bien, n), min(blanco, n))
        f = t.post("finalizar").json()
        rep = c.get(f"{API}/reportes/{f['token_reporte']}").json()
        assert (rep["puntaje"]["puntaje"], f["nivel_global"]) == (puntos, nivel)


def test_sesion_ajena_rechazada(intento, diag, c):
    a, b = intento(diag("Matemática")), intento(diag("Matemática"))
    assert c.get(f"{API}/diagnosticos/{a.id}/preguntas", headers=b.h).status_code == 403
    for ruta in ("secciones/1/iniciar", "secciones/1/finalizar", "finalizar"):
        assert c.post(f"{API}/diagnosticos/{a.id}/{ruta}", headers=b.h).status_code == 403
    assert c.get(f"{API}/diagnosticos/{a.id}/preguntas").status_code == 401


def test_salir_y_volver(intento, diag):
    d = diag("completo")
    t = intento(d)
    ps = t.empezar(1)["preguntas"]
    t.responder(ps[0], True)
    t.responder(ps[1], False)
    v = intento(d, t.email)
    assert v.id == t.id
    e = v.get()
    assert e["seccion_actual"] == 1 and set(e["ids_respondidas"]) == {ps[0]["id"], ps[1]["id"]}
    assert [p["id"] for p in e["preguntas"]] == [p["id"] for p in ps]
    mala = next(r for r in e["respuestas_dadas"] if not r["es_correcta"])
    assert mala["respuesta_correcta_letra"] == "B" or mala["respuesta_correcta_texto"]


def _mover(db, t, orden, minutos):
    f = db.query(m.ResultadoSeccion).filter_by(resultado_diag_id=t.id, orden=orden).one()
    f.iniciada_en = datetime.utcnow() - timedelta(minutes=minutos)
    db.commit()
    return f


def test_tiempo_no_se_reinicia_y_no_corta_por_defecto(intento, diag, db):
    t = intento(diag("completo"))
    ps = t.empezar(1)["preguntas"]
    _mover(db, t, 1, 51)
    assert -70 <= t.empezar(1)["tiempo_restante_segundos"] <= -55
    t.responder(ps[0], True)
    assert t.post("secciones/1/finalizar").json()["seccion"]["duracion_segundos"] >= 3055
    assert t.empezar(2)["tiempo_restante_segundos"] >= 1790    # cada sección tiene su propio tiempo


def test_cierre_automatico(intento, diag, db):
    t = intento(diag("completo"))
    ps = t.empezar(1)["preguntas"]
    t.responder(ps[0], True)
    f = _mover(db, t, 1, 50)
    f.cierre_automatico = True
    db.commit()
    t.responder(ps[1], True)                     # dentro del margen de red
    _mover(db, t, 1, 51)
    r = t.post("responder", json={"pregunta_id": ps[2]["id"], "respuesta_id": ps[2]["opciones"][0]["id"]})
    assert r.status_code == 409 and "tiempo" in r.json()["detail"]
    e = t.get()
    assert e["secciones"][0]["estado"] == "completada" and e["secciones"][0]["correctas"] == 2 and e["seccion_actual"] is None
    t.empezar(2)


def test_respuestas_escritas(intento, diag):
    t = intento(diag("Matemática"))
    esc = [p for p in t.empezar(1)["preguntas"] if p["tipo"] == "respuesta_escrita" ]
    buena = t._buena(esc[0])
    r = t.post("responder", json={"pregunta_id": esc[0]["id"], "respuesta_texto": f"  {' '.join(buena)} "})
    assert r.json()["es_correcta"]
    assert t.post("responder", json={"pregunta_id": esc[1]["id"], "respuesta_texto": "  "}).status_code == 400
    assert t.post("responder", json={"pregunta_id": esc[1]["id"]}).status_code == 400
    r = t.responder(esc[1], False)
    assert r["respuesta_correcta_letra"] is None and r["respuesta_correcta_texto"]
    assert t.post("responder", json={"pregunta_id": esc[1]["id"], "respuesta_texto": "1"}).status_code == 409


def test_doble_clic_simultaneo(intento, diag, db):
    t = intento(diag("— Lectura v"))
    p = t.empezar(1)["preguntas"][0]
    cuerpo = {"pregunta_id": p["id"], "respuesta_id": p["opciones"][0]["id"]}
    with ThreadPoolExecutor(6) as ex:
        codigos = list(ex.map(lambda _: t.post("responder", json=cuerpo).status_code, range(6)))
    assert sorted(codigos) == [200] + [409] * 5
    assert db.query(m.RespuestaDiag).filter_by(resultado_diag_id=t.id).count() == 1
    t.post("secciones/1/finalizar")
    with ThreadPoolExecutor(4) as ex:
        codigos = list(ex.map(lambda _: t.post("finalizar").status_code, range(4)))
    assert sorted(codigos) == [200, 400, 400, 400]
    assert db.query(m.TokenReporte).filter_by(resultado_diag_id=t.id).count() == 1


def test_intento_anterior_sigue_con_formato_simple(intento, diag, db, c):
    """Quien ya había respondido antes de existir las secciones no pierde su avance."""
    d = diag("Matemática")
    u = m.Usuario(nombre="Viejo", email="viejo@example.com", password_hash="x")
    db.add(u); db.flush()
    r = m.ResultadoDiag(usuario_id=u.id, diagnostico_id=d, estado="en_progreso")
    db.add(r); db.flush()
    p = db.query(m.DiagPregunta).filter_by(diagnostico_id=d).first().pregunta
    db.add(m.RespuestaDiag(resultado_diag_id=r.id, pregunta_id=p.id, respuesta_id=p.respuestas[0].id, es_correcta=False))
    db.commit()
    t = intento(d, "viejo@example.com")
    e = t.get()
    assert t.id == r.id and e["secciones"] == [] and len(e["preguntas"]) > 55 and p.id in e["ids_respondidas"]
    f = t.post("finalizar").json()
    rep = c.get(f"{API}/reportes/{f['token_reporte']}").json()
    assert rep["puntaje"] is None and rep["secciones"] == [] and len(rep["resumen_preguntas"]) == 1


def test_configurar_es_idempotente(db):
    antes = (db.query(m.Diagnostico).count(), db.query(m.DiagSeccion).count(), db.query(m.DiagPregunta).count(),
             db.query(m.EscalaPuntaje).count(), db.query(m.Subtema).count())
    assert configurar_paa(db) == ["Los diagnósticos PAA ya estaban configurados."]
    assert antes == (db.query(m.Diagnostico).count(), db.query(m.DiagSeccion).count(), db.query(m.DiagPregunta).count(),
                     db.query(m.EscalaPuntaje).count(), db.query(m.Subtema).count())
    viejo = db.query(m.Diagnostico).filter(m.Diagnostico.nombre.like("%Lectura y Redacción%")).one()
    assert not viejo.activo


def test_catalogo_hace_pocas_consultas(c, db):
    """Cada consulta es un viaje de red a la base: no deben crecer con los diagnósticos."""
    from sqlalchemy import event
    from app.database import engine
    n = []
    contar = lambda *a: n.append(1)
    event.listen(engine, "before_cursor_execute", contar)
    try:
        assert c.get(f"{API}/diagnosticos/catalogo").status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", contar)
    assert len(n) <= 9
