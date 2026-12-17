"""Selección de las preguntas que ve un estudiante en un intento.

Un diagnóstico puede tener más preguntas asignadas por tema de las que se
muestran: `DiagTema.cantidad` indica cuántas tomar al azar de cada tema.
La selección es determinística por `resultado_id` (mismo intento ⇒ mismas
preguntas y mismo orden), así el estudiante puede salir y volver.
"""
import random
from collections import defaultdict
from sqlalchemy import func
from sqlalchemy.orm import Session, contains_eager
from ..models import DiagPregunta, DiagTema, DiagEstructura, Pregunta


def cantidades_por_tema(db: Session, diagnostico_id: int) -> dict:
    """{subtema_id: cantidad} solo para temas con límite configurado."""
    rows = db.query(DiagTema).filter(DiagTema.diagnostico_id == diagnostico_id).all()
    return {r.subtema_id: r.cantidad for r in rows if r.cantidad is not None}


def _agrupar(diag_preguntas: list) -> dict:
    grupos = defaultdict(list)
    for dp in diag_preguntas:
        grupos[dp.pregunta.subtema_id].append(dp)
    return grupos


def total_efectivo(db: Session, diagnostico_id: int) -> int:
    """Cuántas preguntas verá el estudiante en cada intento."""
    return totales_efectivos(db, [diagnostico_id])[0][diagnostico_id]


def totales_efectivos(db: Session, ids: list) -> tuple:
    """({id: preguntas por intento}, {id: secciones}) para varios diagnósticos,
    con un número fijo de consultas sin importar cuántos sean."""
    from .secciones import resumen_estructuras
    con = {i for (i,) in db.query(DiagEstructura.diagnostico_id).filter(DiagEstructura.diagnostico_id.in_(ids))}
    secciones = resumen_estructuras(db, [i for i in ids if i in con])
    totales = {i: sum(s["total"] for s in secciones.get(i, [])) for i in ids}
    simples = [i for i in ids if i not in con]
    if simples:
        limites = {(t.diagnostico_id, t.subtema_id): t.cantidad
                   for t in db.query(DiagTema).filter(DiagTema.diagnostico_id.in_(simples)) if t.cantidad is not None}
        filas = (db.query(DiagPregunta.diagnostico_id, Pregunta.subtema_id, func.count(DiagPregunta.id))
                 .join(Pregunta, DiagPregunta.pregunta_id == Pregunta.id)
                 .filter(DiagPregunta.diagnostico_id.in_(simples))
                 .group_by(DiagPregunta.diagnostico_id, Pregunta.subtema_id))
        for did, sid, n in filas:
            totales[did] += min(n, limites.get((did, sid), n))
    return totales, secciones


def preguntas_de_sesion(db: Session, diagnostico_id: int, resultado_id: int) -> list:
    """DiagPreguntas del intento: muestra aleatoria por tema + orden barajado."""
    diag_preguntas = (
        db.query(DiagPregunta).join(DiagPregunta.pregunta).options(contains_eager(DiagPregunta.pregunta))
        .filter(DiagPregunta.diagnostico_id == diagnostico_id)
        .order_by(DiagPregunta.orden, DiagPregunta.id)
        .all()
    )
    cantidades = cantidades_por_tema(db, diagnostico_id)
    rnd = random.Random(resultado_id)

    seleccion = []
    grupos = _agrupar(diag_preguntas)
    # Iterar los temas en orden estable para que el resultado no dependa del dict
    for sid in sorted(grupos, key=lambda x: (x is None, x or 0)):
        dps = grupos[sid]
        cantidad = cantidades.get(sid)
        if cantidad is not None and cantidad < len(dps):
            dps = rnd.sample(dps, max(cantidad, 0))
        seleccion.extend(dps)

    rnd.shuffle(seleccion)
    return seleccion
