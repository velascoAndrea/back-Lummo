-- Migración: diagnósticos por secciones, tablas de conversión y punteos
-- Solo crea tablas nuevas (no altera ninguna existente). El backend también las
-- crea al arrancar con create_all; este archivo las deja documentadas.
--
-- Después de desplegar hay que cargar el formato PAA una vez por base:
--     DATABASE_URL=<url> python -m app.core.paa_default
-- Se puede repetir sin riesgo: no pisa lo que ya esté configurado.

CREATE TABLE IF NOT EXISTS escala_puntaje (
    id SERIAL PRIMARY KEY, nombre VARCHAR(120) NOT NULL UNIQUE,
    minimo INTEGER NOT NULL, maximo INTEGER NOT NULL,
    valores JSON NOT NULL, fuente VARCHAR(500), nota TEXT
);
CREATE TABLE IF NOT EXISTS diag_estructura (
    diagnostico_id INTEGER PRIMARY KEY REFERENCES diagnostico(id),
    umbral_bajo INTEGER NOT NULL, umbral_medio INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS diag_seccion (
    id SERIAL PRIMARY KEY, diagnostico_id INTEGER NOT NULL REFERENCES diagnostico(id),
    orden INTEGER NOT NULL, nombre VARCHAR(80) NOT NULL, area VARCHAR(80) NOT NULL,
    escala_id INTEGER REFERENCES escala_puntaje(id), tiempo_minutos INTEGER,
    mostrar_formulario BOOLEAN NOT NULL, cierre_automatico BOOLEAN NOT NULL, instrucciones TEXT
);
CREATE INDEX IF NOT EXISTS ix_diag_seccion_diagnostico_id ON diag_seccion (diagnostico_id);
CREATE TABLE IF NOT EXISTS diag_seccion_tema (
    id SERIAL PRIMARY KEY, seccion_id INTEGER NOT NULL REFERENCES diag_seccion(id),
    subtema_id INTEGER NOT NULL REFERENCES subtema(id),
    opcion_multiple INTEGER NOT NULL, escritas INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_diag_seccion_tema_seccion_id ON diag_seccion_tema (seccion_id);
CREATE TABLE IF NOT EXISTS resultado_seccion (
    id SERIAL PRIMARY KEY, resultado_diag_id INTEGER NOT NULL REFERENCES resultado_diag(id),
    orden INTEGER NOT NULL, nombre VARCHAR(80) NOT NULL, area VARCHAR(80) NOT NULL,
    escala_id INTEGER, tiempo_minutos INTEGER, mostrar_formulario BOOLEAN NOT NULL,
    cierre_automatico BOOLEAN NOT NULL, instrucciones TEXT, pregunta_ids JSON NOT NULL,
    total_esperado INTEGER NOT NULL, estado VARCHAR(20) NOT NULL,
    iniciada_en TIMESTAMP, finalizada_en TIMESTAMP, duracion_segundos INTEGER,
    correctas INTEGER, respondidas INTEGER, porcentaje DOUBLE PRECISION, nivel VARCHAR(10),
    UNIQUE (resultado_diag_id, orden)
);
CREATE INDEX IF NOT EXISTS ix_resultado_seccion_resultado_diag_id ON resultado_seccion (resultado_diag_id);
CREATE TABLE IF NOT EXISTS resultado_puntaje (
    resultado_diag_id INTEGER PRIMARY KEY REFERENCES resultado_diag(id),
    puntaje INTEGER, minimo INTEGER, maximo INTEGER, porcentaje DOUBLE PRECISION NOT NULL,
    nivel VARCHAR(10) NOT NULL, estimado BOOLEAN NOT NULL, calculo JSON NOT NULL,
    resumen JSON NOT NULL, resumen_ia JSON, ia_modelo VARCHAR(120), ia_intentos INTEGER NOT NULL
);
