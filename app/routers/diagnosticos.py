from datetime import datetime, timedelta
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from ..database import get_db
from ..models import (
    Usuario, Rol, ResultadoDiag, RespuestaDiag, DetalleResultado,
    Diagnostico, DiagPregunta, Pregunta, Respuesta, Plan, TokenReporte,
    TipoDiagnostico, Formula, ResultadoPuntaje,
)
from ..schemas import (
    IniciarDiagnosticoRequest, IniciarDiagnosticoResponse,
    PreguntasResponse, PreguntaOut, OpcionOut, FormulaOut,
    ResponderRequest, ResponderResponse,
    FinalizarResponse, DetalleSubtemaOut, PlanOut,
    RespuestaResumen, SeccionFinalizadaResponse,
)
from ..core.security import (
    create_access_token, generate_temp_password, hash_password,
    generate_report_token, get_sesion_token,
)
from ..core.email import send_results_email
from ..core.seleccion import preguntas_de_sesion, total_efectivo
from ..core import secciones as sec
from ..core.puntaje import nivel as nivel_de, porcentaje, calcular_global
from ..core.resumen import resumen_por_reglas

router = APIRouter(prefix="/diagnosticos", tags=["diagnosticos"])


def _nivel_from_puntaje(pct: float) -> str:
    if pct <= 30:
        return "bajo"
    if pct <= 60:
        return "medio"
    return "alto"


def _tipo_pregunta(p: Pregunta) -> str:
    return p.tipo_pregunta.nombre if p.tipo_pregunta and p.tipo_pregunta.nombre else "opcion_multiple"


def _normalizar_respuesta(texto: str) -> str:
    """Normaliza una respuesta escrita para compararla: sin espacios,
    minúsculas, coma decimal → punto. '5/7', ' 5 / 7 ' y '5/ 7' son iguales."""
    return (texto or "").strip().lower().replace(" ", "").replace(",", ".")


def _resultado_de_sesion(db: Session, resultado_id: int, sesion: dict) -> ResultadoDiag:
    """El token de sesión solo sirve para el intento con el que se emitió."""
    if sesion.get("resultado_id") != resultado_id:
        raise HTTPException(status_code=403, detail="Esta sesión no corresponde a este diagnóstico")
    resultado = db.query(ResultadoDiag).filter(ResultadoDiag.id == resultado_id).first()
    if not resultado:
        raise HTTPException(status_code=404, detail="Resultado no encontrado")
    return resultado


@router.get("/catalogo")
def get_catalogo(db: Session = Depends(get_db)):
    """Devuelve todos los TipoDiagnostico activos con sus Diagnosticos disponibles."""
    tipos = db.query(TipoDiagnostico).filter(TipoDiagnostico.activo == True).order_by(TipoDiagnostico.id).all()
    result = []
    for tipo in tipos:
        diagnosticos = (
            db.query(Diagnostico)
            .filter(Diagnostico.tipo_diagnostico_id == tipo.id, Diagnostico.activo == True)
            .order_by(Diagnostico.id)
            .all()
        )
        diag_list = []
        for d in diagnosticos:
            secciones = [x for x in sec.resumen_estructura(db, d.id) if x["total"]] if sec.estructura_de(db, d.id) else []
            total_q = sum(x["total"] for x in secciones) if secciones else total_efectivo(db, d.id)
            if not total_q:
                continue  # sin preguntas en el banco no se puede presentar
            tiempos = [x["tiempo_minutos"] for x in secciones]
            diag_list.append({
                "id": d.id,
                "nombre": d.nombre,
                "version": d.version,
                "total_preguntas": total_q,
                "tiempo_limite_minutos": (sum(tiempos) if all(tiempos) else None) if secciones else d.tiempo_limite_minutos,
                "secciones": [
                    {"nombre": x["nombre"], "total": x["total"], "tiempo_minutos": x["tiempo_minutos"]}
                    for x in secciones
                ],
            })
        if diag_list:
            result.append({
                "id": tipo.id,
                "nombre": tipo.nombre,
                "subtitulo": tipo.subtitulo,
                "descripcion": tipo.descripcion,
                "areas": tipo.areas,
                "diagnosticos": diag_list,
            })
    return result


@router.post("/iniciar", response_model=IniciarDiagnosticoResponse)
def iniciar_diagnostico(req: IniciarDiagnosticoRequest, db: Session = Depends(get_db)):
    usuario = db.query(Usuario).filter(Usuario.email == req.email).first()
    es_cuenta_nueva = False
    password_temporal = None

    if usuario:
        resultado_existente = (
            db.query(ResultadoDiag)
            .filter(
                ResultadoDiag.usuario_id == usuario.id,
                ResultadoDiag.diagnostico_id == req.diagnostico_id,
                ResultadoDiag.estado == "completado",
            )
            .first()
        )
        if resultado_existente:
            token_obj = db.query(TokenReporte).filter(
                TokenReporte.resultado_diag_id == resultado_existente.id
            ).first()
            return IniciarDiagnosticoResponse(
                resultado_id=resultado_existente.id,
                sesion_token="",
                es_cuenta_nueva=False,
                total_preguntas=0,
                ya_existe=True,
                token_reporte=token_obj.token if token_obj else None,
            )
    else:
        password_temporal = generate_temp_password()
        rol_est = db.query(Rol).filter(Rol.nombre == "estudiante").first()
        usuario = Usuario(
            nombre=req.nombre,
            email=req.email,
            password_hash=hash_password(password_temporal),
            password_cambiado=False,
            rol_id=rol_est.id if rol_est else None,
            graduado=req.graduado,
            anio_graduacion=req.anio_graduacion if req.graduado else None,
            fecha_nacimiento=req.fecha_nacimiento,
            grado=req.grado,
            sector=req.sector,
        )
        db.add(usuario)
        db.flush()
        es_cuenta_nueva = True

    if not es_cuenta_nueva:
        # Refresca datos demográficos si vienen en la solicitud
        if req.graduado is not None:
            usuario.graduado = req.graduado
            usuario.anio_graduacion = req.anio_graduacion if req.graduado else None
            if req.graduado:
                usuario.grado = None
            elif req.grado:
                usuario.grado = req.grado
        if req.sector:
            usuario.sector = req.sector
        if req.fecha_nacimiento:
            usuario.fecha_nacimiento = req.fecha_nacimiento

    diagnostico = db.query(Diagnostico).filter(
        Diagnostico.id == req.diagnostico_id,
        Diagnostico.activo == True,
    ).first()
    if not diagnostico:
        raise HTTPException(status_code=404, detail="Diagnóstico no encontrado")

    total_preguntas = total_efectivo(db, diagnostico.id)
    if not total_preguntas:
        raise HTTPException(status_code=409, detail="Este diagnóstico aún no tiene preguntas disponibles")

    # Si ya tiene un intento abierto de este diagnóstico, se retoma en vez de
    # crear otro (antes cada entrada creaba un intento vacío nuevo).
    resultado = None
    if not es_cuenta_nueva:
        resultado = (
            db.query(ResultadoDiag)
            .filter(
                ResultadoDiag.usuario_id == usuario.id,
                ResultadoDiag.diagnostico_id == diagnostico.id,
                ResultadoDiag.estado == "en_progreso",
            )
            .order_by(ResultadoDiag.id.desc())
            .first()
        )
    if resultado:
        sec.preparar_intento(db, resultado)
        db.commit()  # guarda los datos demográficos refrescados
    else:
        resultado = ResultadoDiag(
            usuario_id=usuario.id,
            diagnostico_id=diagnostico.id,
            estado="en_progreso",
        )
        db.add(resultado)
        db.flush()
        sec.preparar_intento(db, resultado)
        db.commit()
        db.refresh(resultado)

    sesion_token = create_access_token(
        {"resultado_id": resultado.id, "usuario_id": usuario.id},
        expires_delta=timedelta(hours=4),
    )

    return IniciarDiagnosticoResponse(
        resultado_id=resultado.id,
        sesion_token=sesion_token,
        es_cuenta_nueva=es_cuenta_nueva,
        total_preguntas=total_preguntas,
        ya_existe=False,
    )


def _respuestas_dadas(db: Session, filas: list) -> list:
    """Detalle de lo ya respondido, para mostrar correctas e incorrectas al repasar."""
    out = []
    for rd in filas:
        item = RespuestaResumen(
            pregunta_id=rd.pregunta_id,
            respuesta_id=rd.respuesta_id,
            respuesta_texto=rd.respuesta_texto,
            es_correcta=rd.es_correcta,
        )
        if not rd.es_correcta:
            correcta = db.query(Respuesta).filter(
                Respuesta.pregunta_id == rd.pregunta_id,
                Respuesta.es_correcta == True,
            ).first()
            if correcta:
                item.respuesta_correcta_id    = correcta.id
                item.respuesta_correcta_letra = chr(65 + correcta.orden) if correcta.orden is not None and rd.respuesta_id else None
                item.respuesta_correcta_texto = correcta.texto
                item.explicacion              = correcta.explicacion
        out.append(item)
    return out


def _pregunta_out(p: Pregunta, mostrar_formulario: bool) -> PreguntaOut:
    tipo = _tipo_pregunta(p)
    # En las escritas no se envían las respuestas aceptadas al cliente
    opciones = [] if tipo == "respuesta_escrita" else [
        OpcionOut(id=r.id, texto=r.texto, orden=r.orden)
        for r in sorted(p.respuestas, key=lambda x: (x.orden is None, x.orden))
    ]
    return PreguntaOut(
        id=p.id, enunciado=p.enunciado, imagen_url=p.imagen_url,
        mostrar_formulario=mostrar_formulario, tipo=tipo, opciones=opciones,
    )


def _formulas_de(db: Session, diagnostico_id: int) -> list:
    """Formulario consultable (fórmulas activas del diagnóstico)."""
    formulas = (
        db.query(Formula)
        .filter(Formula.diagnostico_id == diagnostico_id, Formula.activo == True)
        .order_by(Formula.orden, Formula.id)
        .all()
    )
    return [FormulaOut.model_validate(f) for f in formulas]


def _preguntas_por_seccion(db: Session, resultado: ResultadoDiag, filas: list) -> PreguntasResponse:
    """Estado del examen por secciones. Las preguntas solo viajan cuando el
    estudiante ya inició la sección, para que el tiempo cuente desde que las ve."""
    actual = next((f for f in filas if f.estado == "en_progreso"), None)
    if actual and sec.tiempo_agotado(actual):
        sec.cerrar_seccion(db, resultado, actual)
        db.commit()
        actual = None
    resp = PreguntasResponse(
        preguntas=[], ultima_respondida=0,
        secciones=[sec.seccion_out(f) for f in filas],
        areas=sec.areas_completas(db, resultado, filas),
        completado=resultado.estado == "completado",
    )
    if not actual:
        return resp
    por_id = {p.id: p for p in db.query(Pregunta).filter(Pregunta.id.in_(actual.pregunta_ids)).all()}
    dadas = db.query(RespuestaDiag).filter(
        RespuestaDiag.resultado_diag_id == resultado.id,
        RespuestaDiag.pregunta_id.in_(actual.pregunta_ids),
    ).all()
    resp.seccion_actual = actual.orden
    resp.preguntas = [_pregunta_out(por_id[i], actual.mostrar_formulario) for i in actual.pregunta_ids if i in por_id]
    resp.ids_respondidas = [r.pregunta_id for r in dadas]
    resp.ultima_respondida = len(dadas)
    resp.respuestas_dadas = _respuestas_dadas(db, dadas)
    # El formulario no sale del servidor si la sección no lo permite
    resp.formulario = _formulas_de(db, resultado.diagnostico_id) if actual.mostrar_formulario else []
    resp.tiempo_limite_minutos = actual.tiempo_minutos
    resp.tiempo_restante_segundos = sec.segundos_restantes(actual)
    resp.instrucciones = actual.instrucciones
    return resp


@router.post("/{resultado_id}/secciones/{orden}/iniciar", response_model=PreguntasResponse)
def iniciar_seccion(
    resultado_id: int,
    orden: int,
    sesion: dict = Depends(get_sesion_token),
    db: Session = Depends(get_db),
):
    resultado = _resultado_de_sesion(db, resultado_id, sesion)
    filas = sec.filas_intento(db, resultado_id, bloquear=True)
    fila = next((f for f in filas if f.orden == orden), None)
    if not fila:
        raise HTTPException(status_code=404, detail="Sección no encontrada")
    if fila.estado == "completada":
        raise HTTPException(status_code=409, detail="Ya terminaste esta sección")
    if any(f.orden < orden and f.estado != "completada" for f in filas):
        raise HTTPException(status_code=409, detail="Termina primero la sección anterior")
    if fila.estado == "pendiente":     # repetir la llamada no reinicia el tiempo
        fila.estado = "en_progreso"
        fila.iniciada_en = datetime.utcnow()
    db.commit()
    return _preguntas_por_seccion(db, resultado, filas)


@router.post("/{resultado_id}/secciones/{orden}/finalizar", response_model=SeccionFinalizadaResponse)
def finalizar_seccion(
    resultado_id: int,
    orden: int,
    sesion: dict = Depends(get_sesion_token),
    db: Session = Depends(get_db),
):
    resultado = _resultado_de_sesion(db, resultado_id, sesion)
    filas = sec.filas_intento(db, resultado_id, bloquear=True)
    fila = next((f for f in filas if f.orden == orden), None)
    if not fila:
        raise HTTPException(status_code=404, detail="Sección no encontrada")
    if fila.estado == "pendiente":
        raise HTTPException(status_code=409, detail="Esta sección aún no ha comenzado")
    if fila.estado == "en_progreso":   # si ya estaba cerrada devuelve el mismo resultado
        sec.cerrar_seccion(db, resultado, fila)
    areas = sec.areas_completas(db, resultado, filas)
    db.commit()
    return SeccionFinalizadaResponse(
        seccion=sec.seccion_out(fila),
        area=next((a for a in areas if a["area"] == fila.area), None),
        secciones=[sec.seccion_out(f) for f in filas],
        areas=areas,
    )


@router.get("/{resultado_id}/preguntas", response_model=PreguntasResponse)
def get_preguntas(
    resultado_id: int,
    sesion: dict = Depends(get_sesion_token),
    db: Session = Depends(get_db),
):
    resultado = _resultado_de_sesion(db, resultado_id, sesion)
    filas = sec.filas_intento(db, resultado_id)
    if filas:
        return _preguntas_por_seccion(db, resultado, filas)

    # Selección determinística por sesión: mismo resultado_id ⇒ mismas
    # preguntas y mismo orden (el estudiante puede salir y volver), pero cada
    # intento/estudiante ve una muestra y un orden distintos.
    diag_preguntas = preguntas_de_sesion(db, resultado.diagnostico_id, resultado_id)

    respondidas_rows = db.query(RespuestaDiag).filter(
        RespuestaDiag.resultado_diag_id == resultado_id
    ).all()
    ids_respondidas = [r.pregunta_id for r in respondidas_rows]

    respuestas_dadas = _respuestas_dadas(db, respondidas_rows)

    preguntas_out = [_pregunta_out(dp.pregunta, bool(dp.mostrar_formulario)) for dp in diag_preguntas]

    formulario = _formulas_de(db, resultado.diagnostico_id)

    # Tiempo restante si el diagnóstico tiene límite configurado
    diagnostico = db.query(Diagnostico).filter(Diagnostico.id == resultado.diagnostico_id).first()
    tiempo_limite = diagnostico.tiempo_limite_minutos if diagnostico else None
    tiempo_restante = None
    if tiempo_limite:
        transcurrido = (datetime.utcnow() - resultado.iniciado_en).total_seconds()
        tiempo_restante = max(0, int(tiempo_limite * 60 - transcurrido))

    return PreguntasResponse(
        preguntas=preguntas_out,
        ultima_respondida=len(ids_respondidas),
        ids_respondidas=ids_respondidas,
        respuestas_dadas=respuestas_dadas,
        formulario=formulario,
        tiempo_limite_minutos=tiempo_limite,
        tiempo_restante_segundos=tiempo_restante,
        instrucciones=diagnostico.instrucciones if diagnostico else None,
    )


@router.post("/{resultado_id}/responder", response_model=ResponderResponse)
def responder_pregunta(
    resultado_id: int,
    req: ResponderRequest,
    sesion: dict = Depends(get_sesion_token),
    db: Session = Depends(get_db),
):
    resultado = _resultado_de_sesion(db, resultado_id, sesion)
    if resultado.estado != "en_progreso":
        raise HTTPException(status_code=400, detail="Diagnóstico no disponible")

    filas = sec.filas_intento(db, resultado_id, bloquear=True)
    seccion = next((f for f in filas if f.estado == "en_progreso"), None)
    if filas:
        if not seccion or req.pregunta_id not in seccion.pregunta_ids:
            raise HTTPException(status_code=409, detail="Esta pregunta no pertenece a la sección en curso")
        if sec.tiempo_agotado(seccion):
            raise HTTPException(status_code=409, detail="Se acabó el tiempo de esta sección")

    ya_existe = db.query(RespuestaDiag).filter(
        RespuestaDiag.resultado_diag_id == resultado_id,
        RespuestaDiag.pregunta_id == req.pregunta_id,
    ).first()
    if ya_existe:
        raise HTTPException(status_code=409, detail="Pregunta ya respondida")

    pregunta = db.query(Pregunta).filter(Pregunta.id == req.pregunta_id).first()
    if not pregunta:
        raise HTTPException(status_code=404, detail="Pregunta no encontrada")

    if _tipo_pregunta(pregunta) == "respuesta_escrita":
        # ── Respuesta escrita: comparar contra las respuestas aceptadas ──
        if not (req.respuesta_texto and req.respuesta_texto.strip()):
            raise HTTPException(status_code=400, detail="Escribe tu respuesta antes de confirmar")
        aceptadas = [r for r in pregunta.respuestas if r.es_correcta]
        if not aceptadas:
            raise HTTPException(status_code=500, detail="La pregunta no tiene respuesta configurada")
        normalizada = _normalizar_respuesta(req.respuesta_texto)
        es_correcta = normalizada in {_normalizar_respuesta(r.texto) for r in aceptadas}
        resp_diag = RespuestaDiag(
            resultado_diag_id=resultado_id,
            pregunta_id=req.pregunta_id,
            respuesta_id=None,
            respuesta_texto=req.respuesta_texto.strip(),
            es_correcta=es_correcta,
        )
    else:
        # ── Opción múltiple ──
        if not req.respuesta_id:
            raise HTTPException(status_code=400, detail="Selecciona una opción antes de confirmar")
        respuesta_sel = db.query(Respuesta).filter(Respuesta.id == req.respuesta_id).first()
        if not respuesta_sel or respuesta_sel.pregunta_id != pregunta.id:
            raise HTTPException(status_code=404, detail="Respuesta no encontrada")
        es_correcta = respuesta_sel.es_correcta
        resp_diag = RespuestaDiag(
            resultado_diag_id=resultado_id,
            pregunta_id=req.pregunta_id,
            respuesta_id=req.respuesta_id,
            es_correcta=es_correcta,
        )

    if req.tiempo_segundos is not None:
        # Tiempo que la pregunta estuvo en pantalla; se acota para descartar pestañas olvidadas
        resp_diag.tiempo_segundos = max(0, min(int(req.tiempo_segundos), 3600))

    db.add(resp_diag)
    db.commit()

    # Siguiente pregunta
    pregunta_ids = list(seccion.pregunta_ids) if seccion else [
        dp.pregunta_id for dp in preguntas_de_sesion(db, resultado.diagnostico_id, resultado_id)]
    try:
        idx = pregunta_ids.index(req.pregunta_id)
    except ValueError:
        idx = len(pregunta_ids) - 1

    es_ultima = idx == len(pregunta_ids) - 1
    siguiente_id = pregunta_ids[idx + 1] if not es_ultima else None

    # Retroalimentación solo si incorrecta
    explicacion = None
    correcta_texto = None
    correcta_letra = None
    if not es_correcta:
        resp_correcta = db.query(Respuesta).filter(
            Respuesta.pregunta_id == req.pregunta_id,
            Respuesta.es_correcta == True,
        ).first()
        if resp_correcta:
            explicacion = resp_correcta.explicacion
            correcta_texto = resp_correcta.texto
            correcta_letra = chr(65 + resp_correcta.orden) if resp_correcta.orden is not None and _tipo_pregunta(pregunta) != "respuesta_escrita" else None

    return ResponderResponse(
        es_correcta=es_correcta,
        explicacion=explicacion,
        respuesta_correcta_texto=correcta_texto,
        respuesta_correcta_letra=correcta_letra,
        siguiente_pregunta_id=siguiente_id,
        es_ultima=es_ultima,
    )


@router.post("/{resultado_id}/finalizar", response_model=FinalizarResponse)
def finalizar_diagnostico(
    resultado_id: int,
    sesion: dict = Depends(get_sesion_token),
    db: Session = Depends(get_db),
):
    resultado = _resultado_de_sesion(db, resultado_id, sesion)
    filas = sec.filas_intento(db, resultado_id, bloquear=True)
    db.refresh(resultado)   # otra petición pudo terminar mientras se esperaba el bloqueo
    if resultado.estado == "completado":
        raise HTTPException(status_code=400, detail="Diagnóstico ya finalizado")

    if any(f.estado != "completada" for f in filas):
        raise HTTPException(status_code=409, detail="Aún tienes secciones sin terminar")

    # Cargar todas las respuestas del diagnóstico
    if filas:
        ids = [i for f in filas for i in f.pregunta_ids]
        por_id = {p.id: p for p in db.query(Pregunta).filter(Pregunta.id.in_(ids)).all()}
        preguntas = [por_id[i] for i in ids if i in por_id]
        bajo, medio = sec.umbrales(db, resultado.diagnostico_id)
    else:
        preguntas = [dp.pregunta for dp in preguntas_de_sesion(db, resultado.diagnostico_id, resultado_id)]
    respuestas_diag = (
        db.query(RespuestaDiag)
        .filter(RespuestaDiag.resultado_diag_id == resultado_id)
        .all()
    )
    respuestas_map = {r.pregunta_id: r for r in respuestas_diag}

    # Calcular puntaje por subtema
    subtema_stats: dict = {}
    for p in preguntas:
        subtema = p.subtema
        if subtema.id not in subtema_stats:
            subtema_stats[subtema.id] = {"nombre": subtema.nombre, "correctas": 0, "total": 0}
        subtema_stats[subtema.id]["total"] += 1
        rd = respuestas_map.get(p.id)
        if rd and rd.es_correcta:
            subtema_stats[subtema.id]["correctas"] += 1

    detalles = []
    for subtema_id, stats in subtema_stats.items():
        pct = (stats["correctas"] / stats["total"] * 100) if stats["total"] > 0 else 0
        nivel = nivel_de(stats["correctas"], stats["total"], bajo, medio) if filas else _nivel_from_puntaje(pct)
        d = DetalleResultado(
            resultado_diag_id=resultado_id,
            subtema_id=subtema_id,
            puntaje=round(pct, 1),
            nivel=nivel,
            correctas=stats["correctas"],
            total=stats["total"],
        )
        db.add(d)
        detalles.append(DetalleSubtemaOut(
            subtema=stats["nombre"],
            subtema_id=subtema_id,
            puntaje=round(pct, 1),
            nivel=nivel,
            correctas=stats["correctas"],
            total=stats["total"],
        ))

    total_correctas = sum(1 for p in preguntas if (rd := respuestas_map.get(p.id)) and rd.es_correcta)
    total_preguntas = len(preguntas)
    puntaje_global = round((total_correctas / total_preguntas * 100) if total_preguntas > 0 else 0, 1)
    nivel_global = _nivel_from_puntaje(puntaje_global)
    if filas:
        areas = sec.areas_completas(db, resultado, filas)
        total_g = calcular_global(areas, bajo, medio)
        puntaje_global, nivel_global = total_g["porcentaje"], total_g["nivel"]
        db.add(ResultadoPuntaje(
            resultado_diag_id=resultado_id, puntaje=total_g["puntaje"], minimo=total_g["minimo"],
            maximo=total_g["maximo"], porcentaje=puntaje_global, nivel=nivel_global,
            estimado=total_g["estimado"], calculo={"areas": areas, "global": total_g},
            resumen=resumen_por_reglas(nivel_global, [sec.seccion_out(f) for f in filas], [
                {"tema": st["nombre"], "correctas": st["correctas"], "total": st["total"],
                 "porcentaje": porcentaje(st["correctas"], st["total"])}
                for st in subtema_stats.values()
            ], bajo, medio),
        ))

    resultado.estado = "completado"
    resultado.nivel_global = nivel_global
    resultado.puntaje_global = puntaje_global
    resultado.finalizado_en = datetime.utcnow()
    # Cuánto tardó el estudiante en el examen (para reportes/analytics)
    if resultado.iniciado_en:
        resultado.duracion_segundos = int((resultado.finalizado_en - resultado.iniciado_en).total_seconds())
    if filas:
        # Solo el tiempo dentro de las secciones, sin los descansos entre ellas
        resultado.duracion_segundos = sum(f.duracion_segundos or 0 for f in filas)
    db.flush()

    # Token de reporte
    token_str = generate_report_token()
    token_obj = TokenReporte(
        usuario_id=resultado.usuario_id,
        resultado_diag_id=resultado_id,
        token=token_str,
        expira_en=datetime.utcnow() + timedelta(days=365),
    )
    db.add(token_obj)

    # Plan recomendado
    plan = db.query(Plan).filter(Plan.nivel_recomendado == nivel_global, Plan.activo == True).first()
    if not plan:
        plan = db.query(Plan).filter(Plan.activo == True).first()

    db.commit()

    # Email stub
    usuario = resultado.usuario
    password_temporal = None
    if not usuario.password_cambiado:
        password_temporal = generate_temp_password()
        usuario.password_hash = hash_password(password_temporal)
        usuario.password_cambiado = False
        db.commit()

    send_results_email(
        to_email=usuario.email,
        nombre=usuario.nombre,
        nivel_global=nivel_global,
        puntaje_global=puntaje_global,
        token_reporte=token_str,
        password_temporal=password_temporal,
    )

    plan_out = PlanOut(
        id=plan.id,
        nombre=plan.nombre,
        precio_mensual=plan.precio_mensual,
        precio_anual=plan.precio_anual,
        nivel_recomendado=plan.nivel_recomendado,
        descripcion=plan.descripcion,
        recomendado=True,
    )

    return FinalizarResponse(
        nivel_global=nivel_global,
        puntaje_global=puntaje_global,
        detalles_por_subtema=detalles,
        plan_recomendado=plan_out,
        token_reporte=token_str,
        email_enviado=True,
        password_temporal=password_temporal,
    )
