"""Resumen del diagnóstico: uno por reglas (siempre) y, si hay clave, uno con IA.

La IA solo redacta: los puntajes y el nivel los calcula el sistema. Se le envían
puntajes y nombres de subtemas, nunca el nombre, el correo ni otros datos del
estudiante (muchos son menores de edad).

Cualquier proveedor compatible con la API de OpenAI sirve:
    IA_API_KEY   sin ella se usa únicamente el resumen por reglas
    IA_BASE_URL  por defecto Groq
    IA_MODEL     por defecto openai/gpt-oss-20b
"""
import json
import logging
import os
import re
import httpx
from .puntaje import aciertos_para

logger = logging.getLogger("lummo.ia")
TEXTO_NIVEL = {
    "bajo": "Estás construyendo tu base. Lo que más te va a rendir ahora es dominar lo fundamental antes de practicar contra el tiempo.",
    "medio": "Tienes una base sólida. Con práctica enfocada en tus temas más débiles puedes llegar al nivel alto.",
    "alto": "Vas muy bien. Lo que sigue es cuidar los detalles y practicar en condiciones reales de examen.",
}
MAX_INTENTOS_IA = 3


def resumen_por_reglas(nivel_global: str, secciones: list, temas: list, umbral_bajo: int, umbral_medio: int) -> dict:
    """secciones: {nombre, correctas, total, respondidas, nivel}; temas: {tema, correctas, total, porcentaje}."""
    fuertes = sorted((t for t in temas if t["porcentaje"] > umbral_medio), key=lambda t: -t["porcentaje"])[:3]
    debiles = sorted((t for t in temas if t["porcentaje"] <= umbral_medio), key=lambda t: t["porcentaje"])[:3]
    pasos = []
    if debiles:
        pasos.append(f"Empieza por {debiles[0]['tema']}: es donde más puedes subir.")
    candidatas = []
    for s in secciones:
        if s["nivel"] == "alto":
            continue
        meta = "medio" if s["nivel"] == "bajo" else "alto"
        faltan = aciertos_para(meta, s["total"], umbral_bajo, umbral_medio) - s["correctas"]
        candidatas.append((faltan, s["nombre"], meta))
    if candidatas:
        faltan, nombre, meta = min(candidatas)
        pasos.append(f"En {nombre} te {'falta' if faltan == 1 else 'faltan'} {faltan} "
                     f"{'acierto' if faltan == 1 else 'aciertos'} para llegar a nivel {meta}.")
    sin_responder = sum(s["total"] - s["respondidas"] for s in secciones)
    if sin_responder:
        pasos.append(f"Dejaste {sin_responder} {'pregunta' if sin_responder == 1 else 'preguntas'} sin responder. "
                     "Practica repartir tu tiempo: cuentan como incorrectas.")
    if not pasos:
        pasos.append("Haz simulacros completos con el tiempo real para mantener tu ritmo.")
    return {
        "texto": TEXTO_NIVEL[nivel_global],
        "fortalezas": [f"{t['tema']}: {t['correctas']} de {t['total']}" for t in fuertes],
        "prioridades": [f"{t['tema']}: {t['correctas']} de {t['total']}" for t in debiles],
        "pasos": pasos,
    }


def ia_configurada() -> bool:
    return bool(os.getenv("IA_API_KEY"))


def _numeros(texto: str) -> set:
    return {n.replace(",", ".").rstrip("0").rstrip(".") if re.search(r"[.,]", n) else n
            for n in re.findall(r"\d+(?:[.,]\d+)?", texto)}


def validar_resumen(crudo: str, datos: dict) -> dict:
    """Acepta solo el formato pedido y sin cifras que no estén en los datos."""
    d = json.loads(crudo)
    texto = d["texto"]
    if not isinstance(texto, str) or not 40 <= len(texto.strip()) <= 900:
        raise ValueError("texto fuera de rango")
    out = {"texto": texto.strip()}
    for campo in ("fortalezas", "prioridades", "pasos"):
        lista = d.get(campo, [])
        if not isinstance(lista, list) or len(lista) > 5 or not all(
                isinstance(x, str) and 0 < len(x.strip()) <= 300 for x in lista):
            raise ValueError(f"{campo} inválido")
        out[campo] = [x.strip() for x in lista]
    if not out["pasos"]:
        raise ValueError("faltan pasos")
    inventados = _numeros(json.dumps(out, ensure_ascii=False)) - _numeros(json.dumps(datos, ensure_ascii=False))
    if inventados:
        raise ValueError(f"cifras que no están en los datos: {sorted(inventados)}")
    return out


def generar_con_ia(datos: dict) -> tuple:
    """(resumen, modelo) o (None, None) si no hay clave o algo falla."""
    if not ia_configurada():
        return None, None
    modelo = os.getenv("IA_MODEL") or "openai/gpt-oss-20b"
    base = (os.getenv("IA_BASE_URL") or "https://api.groq.com/openai/v1").rstrip("/")
    instrucciones = (
        "Eres orientador académico en Guatemala y le explicas a un estudiante su diagnóstico de admisión. "
        "Escribe en español guatemalteco, de tú, claro, honesto y alentador, sin exagerar. "
        "Usa únicamente los datos recibidos: no inventes cifras, no menciones números que no aparezcan, "
        "no prometas resultados de admisión y no cambies el nivel. "
        "Responde solo con un objeto JSON con las claves: texto (2 a 4 oraciones), "
        "fortalezas (0 a 3 frases), prioridades (1 a 3 frases) y pasos (2 a 4 acciones concretas de estudio)."
    )
    try:
        r = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {os.environ['IA_API_KEY']}"},
            json={
                "model": modelo, "temperature": 0.4, "max_tokens": 2000,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": instrucciones},
                    {"role": "user", "content": json.dumps(datos, ensure_ascii=False)},
                ],
            },
            timeout=12,
        )
        r.raise_for_status()
        return validar_resumen(r.json()["choices"][0]["message"]["content"], datos), modelo
    except Exception as e:  # la IA es un extra: nunca debe romper el reporte
        logger.warning("Resumen con IA no disponible: %s: %s", type(e).__name__, e)
        return None, None
