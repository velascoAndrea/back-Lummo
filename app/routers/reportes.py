from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import TokenReporte, ResultadoDiag, RespuestaDiag, Respuesta, Plan, Pregunta, ResultadoPuntaje
from ..schemas import ReporteResponse, DetalleSubtemaOut, ResumenPreguntaOut, PlanOut
from ..core import secciones as sec
from ..core.resumen import generar_con_ia, ia_configurada, MAX_INTENTOS_IA

router = APIRouter(prefix="/reportes", tags=["reportes"])


@router.get("/{token}", response_model=ReporteResponse)
def get_reporte(token: str, db: Session = Depends(get_db)):
    token_obj = db.query(TokenReporte).filter(TokenReporte.token == token).first()
    if not token_obj:
        raise HTTPException(status_code=404, detail="Reporte no encontrado")

    resultado = db.query(ResultadoDiag).filter(
        ResultadoDiag.id == token_obj.resultado_diag_id
    ).first()
    if not resultado:
        raise HTTPException(status_code=404, detail="Resultado no encontrado")

    # Resumen de preguntas
    filas = sec.filas_intento(db, resultado.id)
    if filas:
        # Las preguntas del sorteo del intento, en el orden en que las vio
        ids = [(i, f.nombre) for f in filas for i in f.pregunta_ids]
        por_id = {p.id: p for p in db.query(Pregunta).filter(Pregunta.id.in_([i for i, _ in ids])).all()}
        preguntas = [(por_id[i], nombre) for i, nombre in ids if i in por_id]
    else:
        preguntas = [(dp.pregunta, None) for dp in sorted(resultado.diagnostico.preguntas, key=lambda x: x.orden)]
    # Heatmap por subtema
    seccion_de = {p.subtema_id: nombre for p, nombre in preguntas}
    heatmap = [
        DetalleSubtemaOut(
            subtema=d.subtema.nombre,
            subtema_id=d.subtema_id,
            puntaje=d.puntaje,
            nivel=d.nivel,
            correctas=d.correctas,
            total=d.total,
            seccion=seccion_de.get(d.subtema_id),
        )
        for d in resultado.detalles
    ]

    respuestas_map = {r.pregunta_id: r for r in resultado.respuestas}

    resumen = []
    for pregunta, seccion in preguntas:
        rd = respuestas_map.get(pregunta.id)
        resp_correcta = next((r for r in pregunta.respuestas if r.es_correcta), None)
        if not rd:
            if seccion and resp_correcta:
                # En el examen por secciones lo que quedó en blanco cuenta: se muestra
                escrita = pregunta.tipo_pregunta_id == sec.ESCRITA or resp_correcta.orden is None
                resumen.append(ResumenPreguntaOut(
                    enunciado=pregunta.enunciado, opcion_seleccionada="Sin responder", es_correcta=False,
                    opcion_correcta=resp_correcta.texto if escrita else chr(65 + resp_correcta.orden),
                    explicacion=resp_correcta.explicacion or "", seccion=seccion, respondida=False,
                ))
            continue

        resp_sel = rd.respuesta

        es_escrita = rd.respuesta_id is None and rd.respuesta_texto is not None
        if es_escrita:
            # Respuesta escrita: mostrar lo que escribió y el texto correcto
            opcion_sel = rd.respuesta_texto
            opcion_cor = resp_correcta.texto if resp_correcta else "?"
        else:
            opcion_sel = chr(65 + resp_sel.orden) if resp_sel and resp_sel.orden is not None else "?"
            opcion_cor = chr(65 + resp_correcta.orden) if resp_correcta and resp_correcta.orden is not None else "?"

        resumen.append(ResumenPreguntaOut(
            enunciado=pregunta.enunciado,
            opcion_seleccionada=opcion_sel,
            es_correcta=rd.es_correcta,
            opcion_correcta=opcion_cor,
            explicacion=resp_correcta.explicacion or "" if resp_correcta else "",
            seccion=seccion,
        ))

    # Plan recomendado
    plan = db.query(Plan).filter(
        Plan.nivel_recomendado == resultado.nivel_global,
        Plan.activo == True,
    ).first()
    if not plan:
        plan = db.query(Plan).filter(Plan.activo == True).first()

    plan_out = PlanOut(
        id=plan.id,
        nombre=plan.nombre,
        precio_mensual=plan.precio_mensual,
        precio_anual=plan.precio_anual,
        nivel_recomendado=plan.nivel_recomendado,
        descripcion=plan.descripcion,
        recomendado=True,
    )

    usuario = resultado.usuario
    punt = db.get(ResultadoPuntaje, resultado.id)
    return ReporteResponse(
        nivel_global=resultado.nivel_global,
        puntaje_global=resultado.puntaje_global,
        heatmap=heatmap,
        resumen_preguntas=resumen,
        plan_recomendado=plan_out,
        usuario={"nombre": usuario.nombre, "email": usuario.email},
        diagnostico=resultado.diagnostico.nombre,
        secciones=[sec.seccion_out(f) for f in filas],
        puntaje=_puntaje_out(punt),
        resumen=(punt.resumen_ia or punt.resumen) if punt else None,
        resumen_ia_pendiente=bool(punt and not punt.resumen_ia and ia_configurada()
                                  and punt.ia_intentos < MAX_INTENTOS_IA),
    )


def _puntaje_out(p):
    return {
        "puntaje": p.puntaje, "minimo": p.minimo, "maximo": p.maximo, "porcentaje": p.porcentaje,
        "nivel": p.nivel, "estimado": p.estimado, "areas": p.calculo["areas"], "global": p.calculo["global"],
    } if p else None


@router.post("/{token}/resumen")
def generar_resumen(token: str, db: Session = Depends(get_db)):
    """Redacta el resumen con IA una sola vez por intento. Si la IA no está
    disponible devuelve el resumen por reglas, así la pantalla nunca queda vacía."""
    token_obj = db.query(TokenReporte).filter(TokenReporte.token == token).first()
    punt = db.get(ResultadoPuntaje, token_obj.resultado_diag_id) if token_obj else None
    if not punt:
        raise HTTPException(status_code=404, detail="Reporte no encontrado")
    if not punt.resumen_ia and ia_configurada() and punt.ia_intentos < MAX_INTENTOS_IA:
        # Se cuenta el intento antes de llamar: recargar la página no agota la cuota
        punt.ia_intentos += 1
        db.commit()
        resultado = token_obj.resultado
        datos = {   # sin nombre, correo ni ningún dato del estudiante
            "nivel_global": punt.nivel,
            "puntaje": punt.puntaje, "puntaje_maximo": punt.maximo,
            "secciones": [{"seccion": f.nombre, "correctas": f.correctas, "preguntas": len(f.pregunta_ids),
                           "respondidas": f.respondidas, "nivel": f.nivel}
                          for f in sec.filas_intento(db, resultado.id)],
            "subtemas": [{"subtema": d.subtema.nombre, "correctas": d.correctas, "preguntas": d.total, "nivel": d.nivel}
                         for d in resultado.detalles],
            "analisis": punt.resumen,
        }
        texto, modelo = generar_con_ia(datos)
        if texto:
            punt.resumen_ia, punt.ia_modelo = texto, modelo
            db.commit()
    return {"resumen": punt.resumen_ia or punt.resumen, "con_ia": bool(punt.resumen_ia)}


@router.post("/reenviar-link")
def reenviar_link(body: dict, db: Session = Depends(get_db)):
    from ..models import Usuario
    from ..core.email import send_results_email
    email = body.get("email")
    if not email:
        raise HTTPException(status_code=400, detail="Email requerido")

    usuario = db.query(Usuario).filter(Usuario.email == email).first()
    if not usuario:
        return {"ok": True, "mensaje": "Si existe una cuenta, recibirás el enlace"}

    ultimo = (
        db.query(TokenReporte)
        .join(ResultadoDiag)
        .filter(ResultadoDiag.usuario_id == usuario.id)
        .order_by(TokenReporte.id.desc())
        .first()
    )
    if ultimo:
        resultado = ultimo.resultado
        send_results_email(
            to_email=usuario.email,
            nombre=usuario.nombre,
            nivel_global=resultado.nivel_global or "medio",
            puntaje_global=resultado.puntaje_global or 0,
            token_reporte=ultimo.token,
        )
    return {"ok": True, "mensaje": "Si existe una cuenta, recibirás el enlace"}
