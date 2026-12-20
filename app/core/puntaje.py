"""Cálculo de puntajes y niveles.

Hay dos porcentajes distintos y no hay que mezclarlos:
  · % de aciertos  = correctas / preguntas. Decide el nivel de cada sección y área.
  · % de la escala = (puntaje − mínimo) / (máximo − mínimo). Para el PAA completo
    es (Lenguaje + Matemática − 400) / 12 y decide el nivel global.

Los niveles se comparan con el porcentaje truncado a entero. Así coinciden con
las tablas de aciertos del PAA: 46 de 70 es 65.7 % y sigue siendo "medio".
"""


def nivel(numerador: int, denominador: int, umbral_bajo: int, umbral_medio: int) -> str:
    entero = (numerador * 100) // denominador if denominador > 0 else 0
    if entero <= umbral_bajo:
        return "bajo"
    return "medio" if entero <= umbral_medio else "alto"


def porcentaje(numerador: int, denominador: int) -> float:
    return round(numerador * 100 / denominador, 1) if denominador > 0 else 0.0


def aciertos_para(nivel_meta: str, total: int, umbral_bajo: int, umbral_medio: int) -> int:
    """Mínimo de aciertos con el que se alcanza un nivel."""
    orden = {"bajo": 0, "medio": 1, "alto": 2}
    for n in range(total + 1):
        if orden[nivel(n, total, umbral_bajo, umbral_medio)] >= orden[nivel_meta]:
            return n
    return total


def calcular_area(nombre: str, secciones: list, escala, umbral_bajo: int, umbral_medio: int) -> dict:
    """`secciones`: dicts con nombre, correctas, total y total_esperado."""
    correctas = sum(s["correctas"] for s in secciones)
    total = sum(s["total"] for s in secciones)
    esperado = sum(s["total_esperado"] for s in secciones)
    area = {
        "area": nombre,
        "secciones": [s["nombre"] for s in secciones],
        "correctas": correctas,
        "total": total,
        "total_esperado": esperado,
        "porcentaje": porcentaje(correctas, total),
        "nivel": nivel(correctas, total, umbral_bajo, umbral_medio),
        "puntaje": None, "minimo": None, "maximo": None, "porcentaje_escala": None,
        "escala": None, "aciertos_tabla": None, "total_tabla": None, "estimado": False,
    }
    if escala and total > 0:
        total_tabla = len(escala.valores) - 1
        # Si el banco no alcanzó para todas las preguntas, se busca en la tabla el
        # equivalente proporcional y el puntaje queda marcado como estimado.
        en_tabla = correctas if total == total_tabla else (2 * correctas * total_tabla + total) // (2 * total)
        puntaje = escala.valores[en_tabla]
        area.update({
            "puntaje": puntaje, "minimo": escala.minimo, "maximo": escala.maximo,
            "porcentaje_escala": porcentaje(puntaje - escala.minimo, escala.maximo - escala.minimo),
            "escala": escala.nombre, "aciertos_tabla": en_tabla, "total_tabla": total_tabla,
            "estimado": total != total_tabla,
        })
    return area


def calcular_global(areas: list, umbral_bajo: int, umbral_medio: int) -> dict:
    correctas, total = sum(a["correctas"] for a in areas), sum(a["total"] for a in areas)
    con_escala = bool(areas) and all(a["puntaje"] is not None for a in areas)
    res = {
        "correctas": correctas, "total": total,
        "puntaje": None, "minimo": None, "maximo": None, "formula": None,
        "porcentaje": porcentaje(correctas, total),
        "nivel": nivel(correctas, total, umbral_bajo, umbral_medio),
        "base_nivel": "aciertos",
        "estimado": any(a["estimado"] for a in areas),
        "umbral_bajo": umbral_bajo, "umbral_medio": umbral_medio,
    }
    if con_escala:
        puntaje = sum(a["puntaje"] for a in areas)
        minimo, maximo = sum(a["minimo"] for a in areas), sum(a["maximo"] for a in areas)
        divisor = (maximo - minimo) / 100
        suma = " + ".join(str(a["puntaje"]) for a in areas)
        res.update({
            "puntaje": puntaje, "minimo": minimo, "maximo": maximo,
            "formula": f"({suma} − {minimo}) ÷ {divisor:g} = {porcentaje(puntaje - minimo, maximo - minimo):g} %",
        })
        if len(areas) > 1:
            # Con varias áreas el nivel global sale del puntaje combinado
            res.update({
                "porcentaje": porcentaje(puntaje - minimo, maximo - minimo),
                "nivel": nivel(puntaje - minimo, maximo - minimo, umbral_bajo, umbral_medio),
                "base_nivel": "escala",
            })
    return res
