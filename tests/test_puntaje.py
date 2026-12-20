"""Reglas de puntaje contra las tablas que entregó el cliente y el PDF de UNX."""
import pytest
from types import SimpleNamespace
from app.core.paa_default import LENGUAJE, MATEMATICA, SECCIONES, ESCALAS
from app.core.puntaje import nivel, calcular_area, calcular_global, aciertos_para

L = SimpleNamespace(nombre="L", minimo=200, maximo=800, valores=LENGUAJE)
M = SimpleNamespace(nombre="M", minimo=200, maximo=800, valores=MATEMATICA)

# Copiado del PDF (pdftotext), de mayor a menor número de aciertos
PDF_L = {70: 800, 69: 790, 68: 780, 67: 771, 66: 761, 65: 752, 64: 742, 63: 733, 62: 724, 61: 715, 60: 707, 59: 698,
         58: 689, 57: 681, 56: 672, 55: 663, 54: 655, 53: 647, 52: 638, 51: 630, 50: 621, 49: 613, 48: 605, 47: 596,
         46: 588, 45: 580, 44: 571, 43: 563, 42: 554, 41: 546, 40: 538, 39: 529, 38: 521, 37: 512, 36: 504, 35: 495,
         34: 487, 33: 479, 32: 470, 31: 462, 30: 453, 29: 445, 28: 436, 27: 428, 26: 419, 25: 411, 24: 402, 23: 394,
         22: 385, 21: 377, 20: 363, 19: 360, 18: 352, 17: 343, 16: 335, 15: 326, 14: 318, 13: 310, 12: 301, 11: 293,
         10: 284, 9: 276, 8: 268, 7: 259, 6: 251, 5: 242, 4: 234, 3: 225, 2: 217, 1: 208}
PDF_M = {55: 800, 54: 795, 53: 787, 52: 778, 51: 769, 50: 759, 49: 749, 48: 704, 47: 730, 46: 721, 45: 712, 44: 704,
         43: 696, 42: 688, 41: 680, 40: 673, 39: 665, 38: 658, 37: 650, 36: 642, 35: 634, 34: 626, 33: 617, 32: 608,
         31: 598, 30: 588, 29: 577, 28: 566, 27: 555, 26: 543, 25: 530, 24: 518, 23: 504, 22: 491, 21: 477, 20: 463,
         19: 449, 18: 434, 17: 419, 16: 405, 15: 390, 14: 375, 13: 360, 12: 342, 11: 330, 10: 315, 9: 300, 8: 285,
         7: 271, 6: 258, 5: 245, 4: 232, 3: 222, 2: 212, 1: 205}


def test_tablas_identicas_al_pdf():
    assert len(LENGUAJE) == 71 and len(MATEMATICA) == 56
    assert {n: LENGUAJE[n] for n in PDF_L} == PDF_L
    assert {n: (MATEMATICA[n], v) for n, v in PDF_M.items() if MATEMATICA[n] != v} == {48: (740, 704)}
    for t in (LENGUAJE, MATEMATICA):
        assert t[0] == 200 and t == sorted(t)


@pytest.mark.parametrize("total,bajo,medio", [(45, 18, 29), (25, 10, 16), (70, 28, 46), (55, 22, 36)])
def test_niveles_por_aciertos(total, bajo, medio):
    """Lectura, Redacción, Lenguaje y Matemática: cada número de aciertos posible."""
    for n in range(total + 1):
        esperado = "bajo" if n <= bajo else "medio" if n <= medio else "alto"
        assert nivel(n, total, 40, 65) == esperado, (n, total)
    assert aciertos_para("medio", total, 40, 65) == bajo + 1
    assert aciertos_para("alto", total, 40, 65) == medio + 1


@pytest.mark.parametrize("puntaje,esperado", [(400, "bajo"), (880, "bajo"), (892, "medio"), (1180, "medio"), (1192, "alto"), (1600, "alto")])
def test_nivel_global(puntaje, esperado):
    assert nivel(puntaje - 400, 1200, 40, 65) == esperado


def area(nombre, correctas, total, escala, esperado=None):
    return calcular_area(nombre, [{"nombre": nombre, "correctas": correctas, "total": total, "total_esperado": esperado or total}], escala, 40, 65)


def test_global_todas_las_combinaciones():
    for l in range(71):
        for k in range(56):
            g = calcular_global([area("L", l, 70, L), area("M", k, 55, M)], 40, 65)
            assert g["puntaje"] == LENGUAJE[l] + MATEMATICA[k]
            assert g["porcentaje"] == round((g["puntaje"] - 400) / 12, 1)


def test_formulas_del_documento():
    a = area("L", 47, 70, L)
    assert (a["puntaje"], a["porcentaje_escala"]) == (596, round((596 - 200) / 6, 1))
    g = calcular_global([a, area("M", 37, 55, M)], 40, 65)
    assert g["formula"] == "(596 + 650 − 400) ÷ 12 = 70.5 %" and g["nivel"] == "alto"


def test_banco_incompleto_es_estimado():
    a = area("M", 20, 40, M, 55)
    assert a["estimado"] and a["aciertos_tabla"] == 28 and a["puntaje"] == MATEMATICA[28]
    assert area("M", 40, 40, M, 55)["puntaje"] == 800 and area("M", 0, 40, M, 55)["puntaje"] == 200


def test_sin_escala_usa_aciertos():
    g = calcular_global([area("X", 5, 10, None)], 40, 65)
    assert g["puntaje"] is None and g["porcentaje"] == 50 and g["nivel"] == "medio"


def test_estructura_por_defecto():
    tot = {k: (sum(t[1] for t in s["temas"]), sum(t[2] for t in s["temas"]), s["tiempo"], s["formulario"]) for k, s in SECCIONES.items()}
    assert tot == {"lectura": (45, 0, 50, False), "redaccion": (25, 0, 30, False), "matematica": (45, 10, 60, True)}
    assert all(t[1] == 9 for t in SECCIONES["lectura"]["temas"]) and all(t[1] == 5 for t in SECCIONES["redaccion"]["temas"])
    assert [t[1:] for t in SECCIONES["matematica"]["temas"]] == [(12, 3), (16, 4), (8, 2), (9, 1)]
    assert len(ESCALAS) == 2
