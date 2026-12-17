"""Intentos divididos en secciones: preparación, estado y cierre."""
import random
from datetime import datetime
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload
from ..models import (
    DiagEstructura, DiagSeccion, DiagSeccionTema, DiagPregunta, Pregunta, EscalaPuntaje,
    ResultadoDiag, ResultadoSeccion, RespuestaDiag,
)
from .puntaje import nivel, porcentaje, calcular_area

ESCRITA = 2          # tipo_pregunta_id
MARGEN_CIERRE = 15   # segundos de gracia por la latencia de red


def estructura_de(db: Session, diagnostico_id: int):
    return db.query(DiagEstructura).filter(DiagEstructura.diagnostico_id == diagnostico_id).first()


def secciones_de(db: Session, diagnostico_id: int) -> list:
    return (db.query(DiagSeccion).filter(DiagSeccion.diagnostico_id == diagnostico_id)
            .order_by(DiagSeccion.orden, DiagSeccion.id).all())


def banco_por_tema(db: Session, diagnostico_id: int) -> dict:
    """{(subtema_id, es_escrita): [pregunta_id]} con las preguntas activas asignadas."""
    filas = (
        db.query(Pregunta.id, Pregunta.subtema_id, Pregunta.tipo_pregunta_id)
        .join(DiagPregunta, DiagPregunta.pregunta_id == Pregunta.id)
        .filter(DiagPregunta.diagnostico_id == diagnostico_id, Pregunta.activo == True)
        .order_by(Pregunta.id).distinct().all()
    )
    banco = {}
    for pid, sid, tipo in filas:
        banco.setdefault((sid, tipo == ESCRITA), []).append(pid)
    return banco


def resumen_estructura(db: Session, diagnostico_id: int) -> list:
    """Secciones con lo que piden y lo que el banco puede dar hoy."""
    return resumen_estructuras(db, [diagnostico_id])[diagnostico_id]


def resumen_estructuras(db: Session, ids: list) -> dict:
    """{diagnostico_id: secciones} para varios diagnósticos con 3 consultas en total."""
    out = {i: [] for i in ids}
    secciones = (
        db.query(DiagSeccion).filter(DiagSeccion.diagnostico_id.in_(ids))
        .options(selectinload(DiagSeccion.temas).joinedload(DiagSeccionTema.subtema))
        .order_by(DiagSeccion.orden, DiagSeccion.id).all()
    ) if ids else []
    if not secciones:
        return out
    banco = {   # (diagnostico_id, subtema_id, es_escrita): preguntas activas asignadas
        (did, sid, escrita): n for did, sid, escrita, n in
        db.query(DiagPregunta.diagnostico_id, Pregunta.subtema_id,
                 func.coalesce(Pregunta.tipo_pregunta_id == ESCRITA, False),
                 func.count(Pregunta.id.distinct()))
        .join(Pregunta, DiagPregunta.pregunta_id == Pregunta.id)
        .filter(DiagPregunta.diagnostico_id.in_(ids), Pregunta.activo == True)
        .group_by(DiagPregunta.diagnostico_id, Pregunta.subtema_id,
                  func.coalesce(Pregunta.tipo_pregunta_id == ESCRITA, False))
    }
    for s in secciones:
        temas = []
        for t in s.temas:
            temas.append({
                "subtema_id": t.subtema_id, "subtema": t.subtema.nombre,
                "opcion_multiple": t.opcion_multiple, "escritas": t.escritas,
                "banco_opcion_multiple": banco.get((s.diagnostico_id, t.subtema_id, False), 0),
                "banco_escritas": banco.get((s.diagnostico_id, t.subtema_id, True), 0),
            })
        out[s.diagnostico_id].append({
            "id": s.id, "orden": s.orden, "nombre": s.nombre, "area": s.area,
            "escala_id": s.escala_id, "tiempo_minutos": s.tiempo_minutos,
            "mostrar_formulario": s.mostrar_formulario, "cierre_automatico": s.cierre_automatico,
            "instrucciones": s.instrucciones, "temas": temas,
            "total_esperado": sum(t["opcion_multiple"] + t["escritas"] for t in temas),
            "total": sum(min(t["opcion_multiple"], t["banco_opcion_multiple"])
                         + min(t["escritas"], t["banco_escritas"]) for t in temas),
        })
    return out


def filas_intento(db: Session, resultado_id: int, bloquear=False) -> list:
    q = (db.query(ResultadoSeccion).filter(ResultadoSeccion.resultado_diag_id == resultado_id)
         .order_by(ResultadoSeccion.orden))
    return (q.with_for_update() if bloquear else q).all()


def preparar_intento(db: Session, resultado: ResultadoDiag) -> list:
    """Sortea las preguntas de cada sección y guarda el sorteo en el intento.
    Los intentos que ya tenían respuestas antes de existir las secciones siguen
    con el formato anterior."""
    filas = filas_intento(db, resultado.id)
    if filas or not estructura_de(db, resultado.diagnostico_id):
        return filas
    if db.query(RespuestaDiag.id).filter(RespuestaDiag.resultado_diag_id == resultado.id).first():
        return []

    banco = banco_por_tema(db, resultado.diagnostico_id)
    rnd = random.SystemRandom()
    orden = 0
    for s in secciones_de(db, resultado.diagnostico_id):
        multiple, escritas, esperado = [], [], 0
        for t in s.temas:
            esperado += t.opcion_multiple + t.escritas
            for destino, es_escrita, cantidad in ((multiple, False, t.opcion_multiple), (escritas, True, t.escritas)):
                pool = banco.get((t.subtema_id, es_escrita), [])
                destino.extend(rnd.sample(pool, min(cantidad, len(pool))))
        rnd.shuffle(multiple)
        rnd.shuffle(escritas)
        ids = multiple + escritas    # las de respuesta escrita siempre al final
        if not ids:
            continue                 # sin preguntas en el banco no hay nada que evaluar
        orden += 1
        fila = ResultadoSeccion(
            resultado_diag_id=resultado.id, orden=orden, nombre=s.nombre, area=s.area,
            escala_id=s.escala_id, tiempo_minutos=s.tiempo_minutos,
            mostrar_formulario=s.mostrar_formulario, cierre_automatico=s.cierre_automatico,
            instrucciones=s.instrucciones, pregunta_ids=ids, total_esperado=esperado,
            estado="pendiente",
        )
        db.add(fila)
        filas.append(fila)
    db.flush()
    return filas


def segundos_restantes(fila: ResultadoSeccion):
    """Negativo si ya se pasó del tiempo; None si la sección no tiene tiempo."""
    if not fila.tiempo_minutos or not fila.iniciada_en:
        return None
    return int(fila.tiempo_minutos * 60 - (datetime.utcnow() - fila.iniciada_en).total_seconds())


def tiempo_agotado(fila: ResultadoSeccion) -> bool:
    restante = segundos_restantes(fila)
    return bool(fila.cierre_automatico and restante is not None and restante < -MARGEN_CIERRE)


def umbrales(db: Session, diagnostico_id: int) -> tuple:
    e = estructura_de(db, diagnostico_id)
    return (e.umbral_bajo, e.umbral_medio) if e else (40, 65)


def cerrar_seccion(db: Session, resultado: ResultadoDiag, fila: ResultadoSeccion):
    ids = set(fila.pregunta_ids)
    respuestas = [r for r in db.query(RespuestaDiag).filter(
        RespuestaDiag.resultado_diag_id == resultado.id).all() if r.pregunta_id in ids]
    fila.correctas = len({r.pregunta_id for r in respuestas if r.es_correcta})
    fila.respondidas = len({r.pregunta_id for r in respuestas})
    fila.porcentaje = porcentaje(fila.correctas, len(ids))
    fila.nivel = nivel(fila.correctas, len(ids), *umbrales(db, resultado.diagnostico_id))
    fila.estado = "completada"
    fila.finalizada_en = datetime.utcnow()
    if fila.iniciada_en:
        fila.duracion_segundos = int((fila.finalizada_en - fila.iniciada_en).total_seconds())
    db.flush()


def areas_completas(db: Session, resultado: ResultadoDiag, filas: list) -> list:
    """Puntaje de cada área cuyas secciones ya terminaron, en orden de aparición."""
    bajo, medio = umbrales(db, resultado.diagnostico_id)
    grupos = {}
    for f in filas:
        grupos.setdefault(f.area, []).append(f)
    out = []
    for area, fs in grupos.items():
        if any(f.estado != "completada" for f in fs):
            continue
        escala_id = next((f.escala_id for f in fs if f.escala_id), None)
        escala = db.get(EscalaPuntaje, escala_id) if escala_id else None
        out.append(calcular_area(area, [
            {"nombre": f.nombre, "correctas": f.correctas, "total": len(f.pregunta_ids),
             "total_esperado": f.total_esperado} for f in fs
        ], escala, bajo, medio))
    return out


def seccion_out(f: ResultadoSeccion) -> dict:
    return {
        "orden": f.orden, "nombre": f.nombre, "area": f.area, "estado": f.estado,
        "total": len(f.pregunta_ids), "tiempo_minutos": f.tiempo_minutos,
        "mostrar_formulario": f.mostrar_formulario, "cierre_automatico": f.cierre_automatico,
        "instrucciones": f.instrucciones,
        "correctas": f.correctas, "respondidas": f.respondidas, "porcentaje": f.porcentaje,
        "nivel": f.nivel, "duracion_segundos": f.duracion_segundos,
    }
