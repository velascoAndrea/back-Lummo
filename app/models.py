from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Text, Boolean, Float,
    DateTime, Date, ForeignKey, UniqueConstraint, JSON
)
from sqlalchemy.orm import relationship
from .database import Base


# ── Catálogo ──────────────────────────────────────────────────────────────────

class TipoDiagnostico(Base):
    __tablename__ = "tipo_diagnostico"
    id = Column(Integer, primary_key=True)
    nombre = Column(String(50), unique=True, nullable=False)
    subtitulo = Column(String(200))          # e.g. "Prueba de Aptitud Académica"
    descripcion = Column(Text)
    areas = Column(Text)                     # comma-separated, e.g. "Aptitud Verbal,Cuantitativa"
    activo = Column(Boolean, default=True)
    componentes = relationship("Componente", back_populates="tipo_diagnostico")


class Componente(Base):
    __tablename__ = "componente"
    id = Column(Integer, primary_key=True)
    tipo_diagnostico_id = Column(Integer, ForeignKey("tipo_diagnostico.id"))
    nombre = Column(String(100), nullable=False)
    orden = Column(Integer, default=0)
    tipo_diagnostico = relationship("TipoDiagnostico", back_populates="componentes")
    subtemas = relationship("Subtema", back_populates="componente")


class Subtema(Base):
    __tablename__ = "subtema"
    id = Column(Integer, primary_key=True)
    componente_id = Column(Integer, ForeignKey("componente.id"))
    nombre = Column(String(100), nullable=False)
    descripcion = Column(Text)
    orden = Column(Integer, default=0)
    componente = relationship("Componente", back_populates="subtemas")
    preguntas = relationship("Pregunta", back_populates="subtema")


class TipoPregunta(Base):
    __tablename__ = "tipo_pregunta"
    id = Column(Integer, primary_key=True)
    nombre = Column(String(50))


class Pregunta(Base):
    __tablename__ = "pregunta"
    id = Column(Integer, primary_key=True)
    subtema_id = Column(Integer, ForeignKey("subtema.id"))
    tipo_pregunta_id = Column(Integer, ForeignKey("tipo_pregunta.id"))
    codigo = Column(String(10), unique=True)
    enunciado = Column(Text, nullable=False)
    imagen_url = Column(String(500), nullable=True)
    nivel = Column(String(10))
    activo = Column(Boolean, default=True)
    subtema = relationship("Subtema", back_populates="preguntas")
    tipo_pregunta = relationship("TipoPregunta")
    respuestas = relationship(
        "Respuesta", back_populates="pregunta",
        order_by="Respuesta.orden"
    )


class Respuesta(Base):
    __tablename__ = "respuesta"
    id = Column(Integer, primary_key=True)
    pregunta_id = Column(Integer, ForeignKey("pregunta.id"))
    texto = Column(Text, nullable=False)
    es_correcta = Column(Boolean, default=False)
    orden = Column(Integer)
    explicacion = Column(Text)
    pregunta = relationship("Pregunta", back_populates="respuestas")


class Diagnostico(Base):
    __tablename__ = "diagnostico"
    id = Column(Integer, primary_key=True)
    tipo_diagnostico_id = Column(Integer, ForeignKey("tipo_diagnostico.id"))
    nombre = Column(String(200), nullable=False)
    version = Column(String(10), default="1.0")
    activo = Column(Boolean, default=True)
    tiempo_limite_minutos = Column(Integer, nullable=True)   # None = sin límite
    instrucciones = Column(Text, nullable=True)              # se muestran antes de empezar
    creado_en = Column(DateTime, default=datetime.utcnow)
    tipo_diagnostico = relationship("TipoDiagnostico")
    preguntas = relationship(
        "DiagPregunta", back_populates="diagnostico",
        order_by="DiagPregunta.orden"
    )
    formulas = relationship(
        "Formula", back_populates="diagnostico",
        order_by="Formula.orden"
    )


class DiagPregunta(Base):
    __tablename__ = "diag_pregunta"
    id = Column(Integer, primary_key=True)
    diagnostico_id = Column(Integer, ForeignKey("diagnostico.id"))
    pregunta_id = Column(Integer, ForeignKey("pregunta.id"))
    orden = Column(Integer)
    mostrar_formulario = Column(Boolean, default=False)
    diagnostico = relationship("Diagnostico", back_populates="preguntas")
    pregunta = relationship("Pregunta")


class DiagTema(Base):
    """Cuántas preguntas de un tema (subtema) se muestran por intento.
    Si el tema tiene más preguntas asignadas, se eligen al azar.
    Sin fila (o cantidad NULL) ⇒ se muestran todas las del tema."""
    __tablename__ = "diag_tema"
    __table_args__ = (UniqueConstraint("diagnostico_id", "subtema_id"),)
    id = Column(Integer, primary_key=True)
    diagnostico_id = Column(Integer, ForeignKey("diagnostico.id"), nullable=False)
    subtema_id = Column(Integer, ForeignKey("subtema.id"), nullable=False)
    cantidad = Column(Integer, nullable=True)


class Formula(Base):
    """Fórmula del formulario consultable durante el diagnóstico."""
    __tablename__ = "formula"
    id = Column(Integer, primary_key=True)
    diagnostico_id = Column(Integer, ForeignKey("diagnostico.id"))
    nombre = Column(String(120), nullable=False)          # ej. "Área del círculo"
    contenido = Column(Text, nullable=True)               # ej. "A = πr²"
    imagen_url = Column(String(500), nullable=True)       # alternativa/complemento visual
    tip = Column(Text, nullable=True)                     # tip opcional
    orden = Column(Integer, default=0)
    activo = Column(Boolean, default=True)
    diagnostico = relationship("Diagnostico", back_populates="formulas")


# ── Estructura por secciones y puntaje ────────────────────────────────────────
# Todo vive en tablas nuevas (sin columnas nuevas en las existentes): así un
# deploy sin migración no rompe los SELECT de las tablas que ya están en RDS.

class EscalaPuntaje(Base):
    """Tabla de conversión de aciertos a puntaje (ej. Matemática: 55 → 800)."""
    __tablename__ = "escala_puntaje"
    id = Column(Integer, primary_key=True)
    nombre = Column(String(120), unique=True, nullable=False)
    minimo = Column(Integer, nullable=False, default=200)     # puntaje con 0 aciertos
    maximo = Column(Integer, nullable=False, default=800)
    valores = Column(JSON, nullable=False)                    # [puntaje con 0, con 1, …, con N aciertos]
    fuente = Column(String(500), nullable=True)
    nota = Column(Text, nullable=True)


class DiagEstructura(Base):
    """Marca un diagnóstico como dividido en secciones y guarda sus niveles."""
    __tablename__ = "diag_estructura"
    diagnostico_id = Column(Integer, ForeignKey("diagnostico.id"), primary_key=True)
    umbral_bajo = Column(Integer, nullable=False, default=40)    # hasta este % ⇒ bajo
    umbral_medio = Column(Integer, nullable=False, default=65)   # hasta este % ⇒ medio


class DiagSeccion(Base):
    __tablename__ = "diag_seccion"
    id = Column(Integer, primary_key=True)
    diagnostico_id = Column(Integer, ForeignKey("diagnostico.id"), nullable=False, index=True)
    orden = Column(Integer, nullable=False, default=1)
    nombre = Column(String(80), nullable=False)
    area = Column(String(80), nullable=False)                 # secciones con la misma área suman un solo puntaje
    escala_id = Column(Integer, ForeignKey("escala_puntaje.id"), nullable=True)
    tiempo_minutos = Column(Integer, nullable=True)
    mostrar_formulario = Column(Boolean, nullable=False, default=False)
    cierre_automatico = Column(Boolean, nullable=False, default=False)
    instrucciones = Column(Text, nullable=True)
    escala = relationship("EscalaPuntaje")
    temas = relationship("DiagSeccionTema", order_by="DiagSeccionTema.id", cascade="all, delete-orphan")


class DiagSeccionTema(Base):
    """Cuántas preguntas de un subtema, y de qué tipo, salen al azar en la sección."""
    __tablename__ = "diag_seccion_tema"
    id = Column(Integer, primary_key=True)
    seccion_id = Column(Integer, ForeignKey("diag_seccion.id"), nullable=False, index=True)
    subtema_id = Column(Integer, ForeignKey("subtema.id"), nullable=False)
    opcion_multiple = Column(Integer, nullable=False, default=0)
    escritas = Column(Integer, nullable=False, default=0)     # van al final de la sección
    subtema = relationship("Subtema")


class ResultadoSeccion(Base):
    """Sección de un intento. Copia la configuración al iniciar: si el admin la
    cambia después, los intentos en curso y los terminados no se alteran."""
    __tablename__ = "resultado_seccion"
    __table_args__ = (UniqueConstraint("resultado_diag_id", "orden"),)
    id = Column(Integer, primary_key=True)
    resultado_diag_id = Column(Integer, ForeignKey("resultado_diag.id"), nullable=False, index=True)
    orden = Column(Integer, nullable=False)
    nombre = Column(String(80), nullable=False)
    area = Column(String(80), nullable=False)
    escala_id = Column(Integer, nullable=True)
    tiempo_minutos = Column(Integer, nullable=True)
    mostrar_formulario = Column(Boolean, nullable=False, default=False)
    cierre_automatico = Column(Boolean, nullable=False, default=False)
    instrucciones = Column(Text, nullable=True)
    pregunta_ids = Column(JSON, nullable=False)
    total_esperado = Column(Integer, nullable=False)          # lo que pide la estructura
    estado = Column(String(20), nullable=False, default="pendiente")  # pendiente | en_progreso | completada
    iniciada_en = Column(DateTime, nullable=True)
    finalizada_en = Column(DateTime, nullable=True)
    duracion_segundos = Column(Integer, nullable=True)
    correctas = Column(Integer, nullable=True)
    respondidas = Column(Integer, nullable=True)
    porcentaje = Column(Float, nullable=True)
    nivel = Column(String(10), nullable=True)


class ResultadoPuntaje(Base):
    """Puntaje global del intento y el detalle de cómo se calculó."""
    __tablename__ = "resultado_puntaje"
    resultado_diag_id = Column(Integer, ForeignKey("resultado_diag.id"), primary_key=True)
    puntaje = Column(Integer, nullable=True)                  # None si el diagnóstico no usa escala
    minimo = Column(Integer, nullable=True)
    maximo = Column(Integer, nullable=True)
    porcentaje = Column(Float, nullable=False)
    nivel = Column(String(10), nullable=False)
    estimado = Column(Boolean, nullable=False, default=False)
    calculo = Column(JSON, nullable=False)                    # áreas, fórmula y umbrales usados
    resumen = Column(JSON, nullable=False)                    # resumen por reglas (siempre existe)
    resumen_ia = Column(JSON, nullable=True)
    ia_modelo = Column(String(120), nullable=True)
    ia_intentos = Column(Integer, nullable=False, default=0)


# ── Usuario ───────────────────────────────────────────────────────────────────

class Rol(Base):
    __tablename__ = "rol"
    id = Column(Integer, primary_key=True)
    nombre = Column(String(20), unique=True)


class Usuario(Base):
    __tablename__ = "usuario"
    id = Column(Integer, primary_key=True)
    nombre = Column(String(200), nullable=False)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    password_cambiado = Column(Boolean, default=False)
    rol_id = Column(Integer, ForeignKey("rol.id"))
    creado_en = Column(DateTime, default=datetime.utcnow)
    activo = Column(Boolean, default=True)
    graduado = Column(Boolean, nullable=True)
    anio_graduacion = Column(Integer, nullable=True)
    fecha_nacimiento = Column(Date, nullable=True)
    grado = Column(String(50), nullable=True)
    sector = Column(String(20), nullable=True)   # "publico" | "privado"
    rol = relationship("Rol")


class Plan(Base):
    __tablename__ = "plan"
    id = Column(Integer, primary_key=True)
    nombre = Column(String(50))
    precio_mensual = Column(Integer)
    precio_anual = Column(Integer)
    nivel_recomendado = Column(String(10))
    descripcion = Column(Text)
    activo = Column(Boolean, default=True)


class ResultadoDiag(Base):
    __tablename__ = "resultado_diag"
    id = Column(Integer, primary_key=True)
    usuario_id = Column(Integer, ForeignKey("usuario.id"))
    diagnostico_id = Column(Integer, ForeignKey("diagnostico.id"))
    estado = Column(String(20), default="en_progreso")
    nivel_global = Column(String(10))
    puntaje_global = Column(Float)
    iniciado_en = Column(DateTime, default=datetime.utcnow)
    finalizado_en = Column(DateTime, nullable=True)
    duracion_segundos = Column(Integer, nullable=True)   # cuánto tardó el estudiante
    usuario = relationship("Usuario")
    diagnostico = relationship("Diagnostico")
    respuestas = relationship("RespuestaDiag", back_populates="resultado")
    detalles = relationship("DetalleResultado", back_populates="resultado")


class RespuestaDiag(Base):
    __tablename__ = "respuesta_diag"
    id = Column(Integer, primary_key=True)
    resultado_diag_id = Column(Integer, ForeignKey("resultado_diag.id"))
    pregunta_id = Column(Integer, ForeignKey("pregunta.id"))
    respuesta_id = Column(Integer, ForeignKey("respuesta.id"), nullable=True)
    respuesta_texto = Column(Text, nullable=True)   # lo que escribió (preguntas de respuesta escrita)
    es_correcta = Column(Boolean)
    tiempo_segundos = Column(Integer, nullable=True)
    resultado = relationship("ResultadoDiag", back_populates="respuestas")
    pregunta = relationship("Pregunta")
    respuesta = relationship("Respuesta")


class DetalleResultado(Base):
    __tablename__ = "detalle_resultado"
    id = Column(Integer, primary_key=True)
    resultado_diag_id = Column(Integer, ForeignKey("resultado_diag.id"))
    subtema_id = Column(Integer, ForeignKey("subtema.id"))
    puntaje = Column(Float)
    nivel = Column(String(10))
    correctas = Column(Integer, default=0)
    total = Column(Integer, default=0)
    resultado = relationship("ResultadoDiag", back_populates="detalles")
    subtema = relationship("Subtema")


class TokenReporte(Base):
    __tablename__ = "token_reporte"
    id = Column(Integer, primary_key=True)
    usuario_id = Column(Integer, ForeignKey("usuario.id"))
    resultado_diag_id = Column(Integer, ForeignKey("resultado_diag.id"))
    token = Column(String(36), unique=True, index=True)
    expira_en = Column(DateTime)
    usado = Column(Boolean, default=False)
    usuario = relationship("Usuario")
    resultado = relationship("ResultadoDiag")


class Terminos(Base):
    __tablename__ = "terminos"
    id = Column(Integer, primary_key=True, default=1)
    contenido = Column(Text, nullable=False)   # JSON array of {title, items[]}
    fecha_modificacion = Column(DateTime, default=datetime.utcnow)
    version = Column(String(20), default="1.0")


class Configuracion(Base):
    """Ajustes globales de la plataforma editables desde el admin (clave/valor)."""
    __tablename__ = "configuracion"
    clave = Column(String(50), primary_key=True)
    valor = Column(String(200), nullable=False)


class Suscripcion(Base):
    __tablename__ = "suscripcion"
    id = Column(Integer, primary_key=True)
    usuario_id = Column(Integer, ForeignKey("usuario.id"))
    plan_id = Column(Integer, ForeignKey("plan.id"))
    modalidad = Column(String(10))
    estado = Column(String(20))
    inicia_en = Column(DateTime)
    vence_en = Column(DateTime)
    pago_referencia = Column(String(100), nullable=True)
    renovacion_automatica = Column(Boolean, default=False)
    usuario = relationship("Usuario")
    plan = relationship("Plan")


class ListaEspera(Base):
    """
    Correos capturados por la landing de soylummo.com antes de que Lummo Test abra.

    El correo es único: apuntarse dos veces no crea dos filas ni es un error para
    quien lo hace — el router responde 409 y la landing lo trata como éxito.
    """
    __tablename__ = "lista_espera"
    id = Column(Integer, primary_key=True)
    correo = Column(String(160), unique=True, nullable=False, index=True)
    origen = Column(String(40), default="landing")
    creado_en = Column(DateTime, default=datetime.utcnow)
    notificado_en = Column(DateTime, nullable=True)
