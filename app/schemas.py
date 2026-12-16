from typing import Optional, List, Literal
from datetime import datetime, date
from pydantic import BaseModel, EmailStr, Field


# ── Auth ──────────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class CambiarPasswordRequest(BaseModel):
    password_actual: str
    password_nuevo: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    usuario: dict


# ── Diagnóstico ───────────────────────────────────────────────────────────────

class IniciarDiagnosticoRequest(BaseModel):
    nombre: str
    email: EmailStr
    diagnostico_id: int
    graduado: Optional[bool] = None
    anio_graduacion: Optional[int] = None
    fecha_nacimiento: Optional[date] = None
    grado: Optional[str] = None
    sector: Optional[str] = None


class TipoDiagnosticoIn(BaseModel):
    nombre: str
    subtitulo: Optional[str] = None
    descripcion: Optional[str] = None
    areas: Optional[str] = None   # comma-separated tags
    activo: Optional[bool] = True


class IniciarDiagnosticoResponse(BaseModel):
    resultado_id: int
    sesion_token: str
    es_cuenta_nueva: bool
    total_preguntas: int
    ya_existe: bool = False
    token_reporte: Optional[str] = None


class OpcionOut(BaseModel):
    id: int
    texto: str
    orden: int

    class Config:
        from_attributes = True


class PreguntaOut(BaseModel):
    id: int
    enunciado: str
    imagen_url: Optional[str] = None
    mostrar_formulario: bool = False
    tipo: str = "opcion_multiple"   # opcion_multiple | respuesta_escrita
    opciones: List[OpcionOut]

    class Config:
        from_attributes = True


class FormulaOut(BaseModel):
    id: int
    nombre: str
    contenido: Optional[str] = None
    imagen_url: Optional[str] = None
    tip: Optional[str] = None
    orden: int = 0

    class Config:
        from_attributes = True


class RespuestaResumen(BaseModel):
    pregunta_id: int
    respuesta_id: Optional[int] = None
    respuesta_texto: Optional[str] = None   # preguntas de respuesta escrita
    es_correcta: bool
    respuesta_correcta_id: Optional[int] = None
    respuesta_correcta_letra: Optional[str] = None
    respuesta_correcta_texto: Optional[str] = None
    explicacion: Optional[str] = None


class PreguntasResponse(BaseModel):
    preguntas: List[PreguntaOut]
    ultima_respondida: int
    ids_respondidas: List[int] = []
    respuestas_dadas: List[RespuestaResumen] = []
    formulario: List[FormulaOut] = []
    tiempo_limite_minutos: Optional[int] = None
    tiempo_restante_segundos: Optional[int] = None
    instrucciones: Optional[str] = None
    # Solo en diagnósticos divididos en secciones
    secciones: List[dict] = []
    areas: List[dict] = []
    seccion_actual: Optional[int] = None
    completado: bool = False


class SeccionFinalizadaResponse(BaseModel):
    seccion: dict
    area: Optional[dict] = None      # puntaje del área, si con esta sección quedó completa
    secciones: List[dict]
    areas: List[dict]


class ResponderRequest(BaseModel):
    pregunta_id: int
    respuesta_id: Optional[int] = None      # opción múltiple
    respuesta_texto: Optional[str] = None   # respuesta escrita
    tiempo_segundos: Optional[int] = None   # tiempo en pantalla de la pregunta


class ResponderResponse(BaseModel):
    es_correcta: bool
    explicacion: Optional[str] = None
    respuesta_correcta_texto: Optional[str] = None
    respuesta_correcta_letra: Optional[str] = None
    siguiente_pregunta_id: Optional[int] = None
    es_ultima: bool


class DetalleSubtemaOut(BaseModel):
    subtema: str
    subtema_id: int
    puntaje: float
    nivel: str
    correctas: int
    total: int
    seccion: Optional[str] = None


class PlanOut(BaseModel):
    id: int
    nombre: str
    precio_mensual: int
    precio_anual: int
    nivel_recomendado: str
    descripcion: Optional[str] = None
    recomendado: bool = False

    class Config:
        from_attributes = True


class FinalizarResponse(BaseModel):
    nivel_global: str
    puntaje_global: float
    detalles_por_subtema: List[DetalleSubtemaOut]
    plan_recomendado: PlanOut
    token_reporte: str
    email_enviado: bool
    password_temporal: Optional[str] = None


# ── Reporte ───────────────────────────────────────────────────────────────────

class ResumenPreguntaOut(BaseModel):
    enunciado: str
    opcion_seleccionada: str
    es_correcta: bool
    opcion_correcta: str
    explicacion: str
    seccion: Optional[str] = None
    respondida: bool = True


class ReporteResponse(BaseModel):
    nivel_global: str
    puntaje_global: float
    heatmap: List[DetalleSubtemaOut]
    resumen_preguntas: List[ResumenPreguntaOut]
    plan_recomendado: PlanOut
    usuario: dict
    diagnostico: Optional[str] = None
    secciones: List[dict] = []
    puntaje: Optional[dict] = None       # puntaje global y cálculo por área
    resumen: Optional[dict] = None
    resumen_ia_pendiente: bool = False


# ── Admin ─────────────────────────────────────────────────────────────────────

class RespuestaAdminIn(BaseModel):
    texto: str
    es_correcta: bool
    orden: int
    explicacion: Optional[str] = None


class PreguntaAdminIn(BaseModel):
    subtema_id: int
    tipo_pregunta_id: int = 1
    codigo: str
    enunciado: str
    imagen_url: Optional[str] = None
    nivel: str
    respuestas: List[RespuestaAdminIn]


class RespuestaAdminUpdate(BaseModel):
    id: int
    texto: Optional[str] = None
    explicacion: Optional[str] = None


class PreguntaAdminUpdate(BaseModel):
    subtema_id: Optional[int] = None
    codigo: Optional[str] = None
    enunciado: Optional[str] = None
    imagen_url: Optional[str] = None
    nivel: Optional[str] = None
    activo: Optional[bool] = None
    respuestas: Optional[List[RespuestaAdminUpdate]] = None


class DiagnosticoAdminIn(BaseModel):
    tipo_diagnostico_id: int
    nombre: str
    version: str = "1.0"
    tiempo_limite_minutos: Optional[int] = None
    instrucciones: Optional[str] = None
    pregunta_ids: List[int] = []
    formato: Optional[Literal["paa_completo", "paa_lectura", "paa_redaccion", "paa_matematica"]] = None


class SeccionTemaIn(BaseModel):
    subtema_id: int
    opcion_multiple: int = Field(0, ge=0, le=200)
    escritas: int = Field(0, ge=0, le=200)


class SeccionIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=80)
    area: str = Field(min_length=1, max_length=80)
    escala_id: Optional[int] = None
    tiempo_minutos: Optional[int] = Field(None, ge=1, le=600)
    mostrar_formulario: bool = False
    cierre_automatico: bool = False
    instrucciones: Optional[str] = None
    temas: List[SeccionTemaIn]


class EstructuraIn(BaseModel):
    umbral_bajo: int = Field(40, ge=1, le=98)
    umbral_medio: int = Field(65, ge=2, le=99)
    secciones: List[SeccionIn]


class FormatoIn(BaseModel):
    formato: Literal["paa_completo", "paa_lectura", "paa_redaccion", "paa_matematica"]
    completar_banco: bool = True


class EscalaIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=120)
    minimo: int
    maximo: int
    valores: List[int] = Field(min_length=2, max_length=401)
    fuente: Optional[str] = Field(None, max_length=500)
    nota: Optional[str] = None


class DiagnosticoAdminUpdate(BaseModel):
    nombre: Optional[str] = None
    version: Optional[str] = None
    activo: Optional[bool] = None
    tiempo_limite_minutos: Optional[int] = None
    instrucciones: Optional[str] = None
    pregunta_ids: Optional[List[int]] = None


class FormulaAdminIn(BaseModel):
    nombre: str
    contenido: Optional[str] = None
    imagen_url: Optional[str] = None
    tip: Optional[str] = None
    orden: int = 0


class FormulaAdminUpdate(BaseModel):
    nombre: Optional[str] = None
    contenido: Optional[str] = None
    imagen_url: Optional[str] = None
    tip: Optional[str] = None
    orden: Optional[int] = None
    activo: Optional[bool] = None


class MostrarFormularioUpdate(BaseModel):
    mostrar_formulario: bool


class CantidadTemaUpdate(BaseModel):
    cantidad: Optional[int] = None   # None ⇒ mostrar todas las del tema


class ConfiguracionUpdate(BaseModel):
    valor: str


class SubtemaAdminIn(BaseModel):
    componente_id: int
    nombre: str
    descripcion: Optional[str] = None
    orden: int = 0


class SubtemaAdminUpdate(BaseModel):
    nombre: Optional[str] = None
    descripcion: Optional[str] = None
    orden: Optional[int] = None
