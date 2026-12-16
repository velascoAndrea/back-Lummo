"""Formato PAA por defecto: secciones, cantidades, tiempos, niveles y escalas.

    python -m app.core.paa_default            # configura los diagnósticos PAA
    DATABASE_URL=<url> python -m app.core.paa_default

Se puede ejecutar varias veces: no pisa una estructura ni una escala que ya exista.
"""
import unicodedata
from sqlalchemy.orm import Session
from ..models import (
    TipoDiagnostico, Componente, Subtema, TipoPregunta, Pregunta, Diagnostico,
    DiagPregunta, Formula, EscalaPuntaje, DiagEstructura, DiagSeccion, DiagSeccionTema,
)

FUENTE = "https://unx.mx/wp-content/uploads/2021/08/tabla-conversion.pdf"

# Posición = aciertos (0…70). La tabla publicada empieza en 1; con 0 aciertos es el mínimo, 200.
LENGUAJE = [
    200, 208, 217, 225, 234, 242, 251, 259, 268, 276, 284, 293, 301, 310, 318, 326, 335, 343, 352, 360,
    363, 377, 385, 394, 402, 411, 419, 428, 436, 445, 453, 462, 470, 479, 487, 495, 504, 512, 521, 529,
    538, 546, 554, 563, 571, 580, 588, 596, 605, 613, 621, 630, 638, 647, 655, 663, 672, 681, 689, 698,
    707, 715, 724, 733, 742, 752, 761, 771, 780, 790, 800,
]
# Posición = aciertos (0…55).
MATEMATICA = [
    200, 205, 212, 222, 232, 245, 258, 271, 285, 300, 315, 330, 342, 360, 375, 390, 405, 419, 434, 449,
    463, 477, 491, 504, 518, 530, 543, 555, 566, 577, 588, 598, 608, 617, 626, 634, 642, 650, 658, 665,
    673, 680, 688, 696, 704, 712, 721, 730, 740, 749, 759, 769, 778, 787, 795, 800,
]
NOTA_MATE = ("El PDF publica 704 para 48 aciertos, menos que los 730 de 47 aciertos. "
             "Se usa 740 por ser un error de impresión evidente (dígitos invertidos).")
ESCALAS = {
    "PAA Lectura y Redacción": (LENGUAJE, None),
    "PAA Matemática": (MATEMATICA, NOTA_MATE),
}

_LEER = ("Selecciona la mejor respuesta para cada ejercicio basándote únicamente en lo que las lecturas "
         "afirman o sugieren. Lee todas las opciones antes de elegir.")
SECCIONES = {
    "lectura": {
        "nombre": "Lectura", "area": "Lenguaje", "escala": "PAA Lectura y Redacción", "tiempo": 50,
        "formulario": False, "instrucciones": _LEER,
        "temas": [("Vocabulario en contexto", 9, 0), ("Ideas explícitas e implícitas", 9, 0),
                  ("Análisis e inferencias", 9, 0), ("Información cuantitativa", 9, 0), ("Análisis literario", 9, 0)],
    },
    "redaccion": {
        "nombre": "Redacción", "area": "Lenguaje", "escala": "PAA Lectura y Redacción", "tiempo": 30,
        "formulario": False, "instrucciones": _LEER,
        "temas": [("Elisión", 5, 0), ("Adición", 5, 0), ("Generalización", 5, 0), ("Integración", 5, 0),
                  ("Particularización", 5, 0)],
    },
    "matematica": {
        "nombre": "Matemática", "area": "Matemática", "escala": "PAA Matemática", "tiempo": 60,
        "formulario": True,
        "instrucciones": (
            "Parte I — Opción múltiple. Resuelve cada problema y selecciona la única respuesta correcta.\n\n"
            "Parte II — Respuesta escrita. Resuelve cada problema y escribe la respuesta con el teclado. "
            "Las fracciones van con diagonal, así: 5/7. Los números mixtos, como fracción impropia.\n\n"
            "Puedes consultar el formulario. No está permitido usar calculadora."),
        "temas": [("Aritmética", 12, 3), ("Álgebra", 16, 4), ("Geometría", 8, 2),
                  ("Análisis de Datos y Probabilidad", 9, 1)],
    },
}
FORMATOS = {
    "paa_completo": ["lectura", "redaccion", "matematica"],
    "paa_lectura": ["lectura"],
    "paa_redaccion": ["redaccion"],
    "paa_matematica": ["matematica"],
}


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFD", (t or "").lower())
    return " ".join("".join(c for c in t if unicodedata.category(c) != "Mn").split())


def asegurar_escalas(db: Session) -> dict:
    out = {}
    for nombre, (valores, nota) in ESCALAS.items():
        e = db.query(EscalaPuntaje).filter(EscalaPuntaje.nombre == nombre).first()
        if not e:
            e = EscalaPuntaje(nombre=nombre, minimo=200, maximo=800, valores=valores, fuente=FUENTE, nota=nota)
            db.add(e)
            db.flush()
        out[nombre] = e
    return out


def _subtemas_del_tipo(db: Session, tipo_id: int) -> dict:
    filas = (db.query(Subtema).join(Componente).filter(Componente.tipo_diagnostico_id == tipo_id)
             .order_by(Subtema.id.desc()).all())
    return {_norm(s.nombre): s for s in filas}


def _asegurar_subtemas(db: Session, tipo_id: int, claves: list) -> dict:
    """Busca los subtemas por nombre (sin acentos ni mayúsculas) y crea los que falten."""
    existentes = _subtemas_del_tipo(db, tipo_id)
    for clave in claves:
        sec = SECCIONES[clave]
        for i, (nombre, _, _) in enumerate(sec["temas"]):
            if _norm(nombre) in existentes:
                continue
            palabra = "matem" if clave == "matematica" else "lectura"
            comps = db.query(Componente).filter(Componente.tipo_diagnostico_id == tipo_id).order_by(Componente.id).all()
            comp = (next((c for c in comps if _norm(c.nombre) == _norm(sec["nombre"])), None)
                    or next((c for c in comps if palabra in _norm(c.nombre)), None))
            if not comp:
                comp = Componente(tipo_diagnostico_id=tipo_id, nombre=sec["nombre"], orden=len(comps) + 1)
                db.add(comp)
                db.flush()
            s = Subtema(componente_id=comp.id, nombre=nombre, orden=10 + i)
            db.add(s)
            db.flush()
            existentes[_norm(nombre)] = s
    return existentes


def borrar_estructura(db: Session, diagnostico_id: int):
    for s in db.query(DiagSeccion).filter(DiagSeccion.diagnostico_id == diagnostico_id).all():
        db.delete(s)
    db.query(DiagEstructura).filter(DiagEstructura.diagnostico_id == diagnostico_id).delete()
    db.flush()


def aplicar_formato(db: Session, diag: Diagnostico, formato: str, completar_banco=True):
    """Reemplaza la estructura del diagnóstico por la del formato PAA indicado."""
    claves = FORMATOS[formato]
    escalas = asegurar_escalas(db)
    subtemas = _asegurar_subtemas(db, diag.tipo_diagnostico_id, claves)
    borrar_estructura(db, diag.id)
    db.add(DiagEstructura(diagnostico_id=diag.id, umbral_bajo=40, umbral_medio=65))
    usados = []
    for orden, clave in enumerate(claves, start=1):
        sec = SECCIONES[clave]
        # La tabla de Lenguaje es sobre 70 (Lectura + Redacción): una sola de las
        # dos no da para calcular un puntaje PAA, así que ahí no se aplica.
        sola = sec["area"] == "Lenguaje" and not {"lectura", "redaccion"} <= set(claves)
        s = DiagSeccion(
            diagnostico_id=diag.id, orden=orden, nombre=sec["nombre"],
            area=sec["nombre"] if sola else sec["area"],
            escala_id=None if sola else escalas[sec["escala"]].id,
            tiempo_minutos=sec["tiempo"], mostrar_formulario=sec["formulario"],
            cierre_automatico=False, instrucciones=sec["instrucciones"],
        )
        for nombre, om, esc in sec["temas"]:
            sid = subtemas[_norm(nombre)].id
            usados.append(sid)
            s.temas.append(DiagSeccionTema(subtema_id=sid, opcion_multiple=om, escritas=esc))
        db.add(s)
    db.flush()

    if completar_banco:
        ya = {pid for (pid,) in db.query(DiagPregunta.pregunta_id).filter(DiagPregunta.diagnostico_id == diag.id)}
        nuevas = (db.query(Pregunta.id).filter(Pregunta.subtema_id.in_(usados), Pregunta.activo == True)
                  .order_by(Pregunta.id).all())
        for i, (pid,) in enumerate(p for p in nuevas if p[0] not in ya):
            db.add(DiagPregunta(diagnostico_id=diag.id, pregunta_id=pid, orden=len(ya) + i))

    if "matematica" in claves and not db.query(Formula).filter(Formula.diagnostico_id == diag.id).first():
        # El formulario es por diagnóstico: se copia de otro del mismo examen que ya lo tenga
        origen = (db.query(Formula.diagnostico_id).join(Diagnostico, Diagnostico.id == Formula.diagnostico_id)
                  .filter(Diagnostico.tipo_diagnostico_id == diag.tipo_diagnostico_id)
                  .order_by(Formula.diagnostico_id).first())
        if origen:
            for f in db.query(Formula).filter(Formula.diagnostico_id == origen[0]).all():
                db.add(Formula(diagnostico_id=diag.id, nombre=f.nombre, contenido=f.contenido,
                               imagen_url=f.imagen_url, tip=f.tip, orden=f.orden, activo=f.activo))
    db.flush()


def configurar_paa(db: Session) -> list:
    """Configura los diagnósticos PAA existentes y separa Lectura de Redacción."""
    log = []
    tipo = db.query(TipoDiagnostico).filter(TipoDiagnostico.nombre == "PAA").first()
    if not tipo:
        return ["No existe el examen PAA: nada que configurar."]
    if not db.get(TipoPregunta, 2):
        db.add(TipoPregunta(id=2, nombre="respuesta_escrita"))
        db.flush()
    asegurar_escalas(db)

    diags = db.query(Diagnostico).filter(Diagnostico.tipo_diagnostico_id == tipo.id).order_by(Diagnostico.id).all()
    con = {d for (d,) in db.query(DiagEstructura.diagnostico_id)}

    def formato_de(d):
        n = _norm(d.nombre)
        if "completo" in n:
            return "paa_completo"
        if "lectura" in n and "redaccion" in n:
            return "combinado"
        if "lectura" in n:
            return "paa_lectura"
        if "redaccion" in n:
            return "paa_redaccion"
        return "paa_matematica" if "matem" in n else None

    for d in diags:
        f = formato_de(d)
        if d.id in con or f is None:
            continue
        if f == "combinado":
            # Se conserva con su historial, pero ya no se ofrece
            if d.activo:
                d.activo = False
                log.append(f"Desactivado (reemplazado por Lectura y Redacción separados): {d.nombre}")
            continue
        aplicar_formato(db, d, f)
        log.append(f"Configurado como {f}: {d.nombre}")

    for f, nombre in (("paa_lectura", "Diagnóstico PAA — Lectura v1.0"),
                      ("paa_redaccion", "Diagnóstico PAA — Redacción v1.0"),
                      ("paa_matematica", "Diagnóstico PAA — Matemática v1.0"),
                      ("paa_completo", "Diagnóstico PAA Completo v1.0")):
        if not any(formato_de(d) == f for d in diags):
            d = Diagnostico(tipo_diagnostico_id=tipo.id, nombre=nombre, version="1.0", activo=True)
            db.add(d)
            db.flush()
            aplicar_formato(db, d, f)
            log.append(f"Creado: {nombre}")
    db.commit()
    return log or ["Los diagnósticos PAA ya estaban configurados."]


if __name__ == "__main__":
    from ..database import SessionLocal, engine, Base
    from .secciones import resumen_estructura
    Base.metadata.create_all(bind=engine)
    _db = SessionLocal()
    try:
        print("\n".join(configurar_paa(_db)))
        for _e in _db.query(DiagEstructura).order_by(DiagEstructura.diagnostico_id).all():
            for _s in resumen_estructura(_db, _e.diagnostico_id):
                print(f"  diagnóstico {_e.diagnostico_id} · {_s['nombre']}: {_s['total']} de {_s['total_esperado']} preguntas disponibles")
                for _t in _s["temas"]:
                    _fom = max(0, _t["opcion_multiple"] - _t["banco_opcion_multiple"])
                    _fes = max(0, _t["escritas"] - _t["banco_escritas"])
                    if _fom or _fes:
                        print(f"      faltan en {_t['subtema']}: {_fom} de opción múltiple, {_fes} escritas")
    finally:
        _db.close()
