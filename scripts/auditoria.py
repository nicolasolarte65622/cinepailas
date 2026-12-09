# =====================================================
# Cinepailas - scripts/auditoria.py
# Revisa TODO el sistema contra los requisitos del proyecto y escribe un reporte:
#   A) esquema (22 tablas, pgvector, índices HNSW)
#   B) datos cargados (40 películas, 280 documentos, chunks, funciones...)
#   C) restricciones de integridad (se intenta romperlas y se deshace)
#   D) cada consulta SQL que usa la app
#   E) rendimiento de la búsqueda vectorial (< 1 segundo)
#   F) el asistente con preguntas tipo profesor (RAG, filtros, RF-08, rankings)
#   G) búsqueda de afiches con CLIP
#   H) reseña nueva de un cliente
# Lo que se crea para probar (consultas, boletas, reseña) se borra al final.
#
# Se corre dentro del contenedor con:
#   docker compose exec app python scripts/auditoria.py
# El reporte queda en data/auditoria.md
# =====================================================
# sys: argumentos; time: medir tiempos; traceback: mostrar el detalle de un error
import sys
import time
import traceback
from pathlib import Path

# Agrega la carpeta del proyecto a la ruta para importar los módulos propios
sys.path.append(str(Path(__file__).resolve().parent.parent))
import psycopg2  # noqa: E402

import db  # noqa: E402
import rag  # noqa: E402
from chunking import ESTRATEGIAS  # noqa: E402
from modelos import modelo_texto  # noqa: E402

# Archivo del reporte y contadores globales
REPORTE = Path(__file__).resolve().parent.parent / "data" / "auditoria.md"
lineas = []          # líneas del reporte
resumen = {"ok": 0, "falla": 0, "aviso": 0}
consultas_de_prueba = []   # id_consulta creados por la auditoría (se borran al final)


def escribir(texto=""):
    # Recibe: un texto. Lo imprime en consola y lo guarda para el reporte.
    print(texto)
    lineas.append(texto)


def revisar(condicion, descripcion, detalle="", aviso=False):
    """Anota ✅ si se cumple; ❌ (o ⚠️ si es solo un aviso) si no."""
    # Recibe: la condición (True/False), la descripción, un detalle y si es solo aviso.
    # Devuelve: la misma condición.
    if condicion:
        marca, clave = "✅", "ok"
    elif aviso:
        marca, clave = "⚠️", "aviso"
    else:
        marca, clave = "❌", "falla"
    resumen[clave] += 1
    escribir(f"- {marca} {descripcion}" + (f" — {detalle}" if detalle else ""))
    return condicion


# Recibe: cursor, SQL y parámetros. Devuelve: el único valor de la primera fila
# (sirve para consultas como SELECT COUNT(*) ...).
def uno(cursor, sql, parametros=()):
    cursor.execute(sql, parametros)
    return cursor.fetchone()[0]


def titulo_real(cursor, patron):
    # Recibe: un patrón ILIKE (ej. "Par%sitos"). Devuelve: el título o None.
    """Busca el título como quedó guardado (TMDB lo trae en español)."""
    # SQL: título que se parece al patrón (ILIKE ignora mayúsculas); el más corto primero
    cursor.execute("SELECT p.titulo FROM pelicula AS p WHERE p.titulo ILIKE %s ORDER BY LENGTH(p.titulo) LIMIT 1;",
                   (patron,))
    fila = cursor.fetchone()
    return fila[0] if fila else None


# =====================================================
# A) Esquema
# =====================================================
def seccion_esquema(cursor):
    # Revisa que existan las 22 tablas, pgvector y los índices HNSW.
    escribir("\n## A) Esquema de la base de datos")
    tablas_esperadas = {
        "usuario", "clasificacion", "director", "genero", "actor", "sala", "asiento", "metodo_pago",
        "pregunta", "pelicula", "pelicula_genero", "pelicula_actor", "imagen", "documento", "funcion",
        "boleta", "embeddings_texto", "embeddings_imagen", "consulta", "query_embeddings", "resultado",
        "evaluacion"}
    # SQL: nombres de las tablas del esquema public (catálogo information_schema)
    cursor.execute("SELECT t.table_name FROM information_schema.tables AS t WHERE t.table_schema = 'public';")
    existentes = {fila[0] for fila in cursor.fetchall()}
    faltan = tablas_esperadas - existentes
    revisar(not faltan, f"Las 22 tablas de schema.sql existen ({len(tablas_esperadas & existentes)}/22)",
            f"faltan: {', '.join(sorted(faltan))}" if faltan else "")
    # SQL: versión de la extensión 'vector' (pgvector) instalada
    version = uno(cursor, "SELECT e.extversion FROM pg_extension AS e WHERE e.extname = 'vector';")
    revisar(version is not None, "Extensión pgvector instalada", f"versión {version}")
    # SQL: pg_indexes lista los índices; se buscan los que usan HNSW
    cursor.execute("SELECT i.tablename, i.indexdef FROM pg_indexes AS i WHERE i.indexdef ILIKE '%hnsw%';")
    indices = cursor.fetchall()
    tablas_hnsw = {fila[0] for fila in indices}
    revisar({"embeddings_texto", "embeddings_imagen"} <= tablas_hnsw,
            "Índices HNSW con distancia coseno en embeddings_texto y embeddings_imagen",
            "; ".join(sorted(tablas_hnsw)))
    revisar(all("vector_cosine_ops" in fila[1] for fila in indices), "Los índices usan vector_cosine_ops")
    # SQL: cuántas restricciones CHECK, UNIQUE y FOREIGN KEY tiene el esquema
    restricciones = uno(cursor, """
        SELECT COUNT(*) FROM information_schema.table_constraints AS tc
        WHERE tc.table_schema = 'public' AND tc.constraint_type IN ('CHECK', 'UNIQUE', 'FOREIGN KEY');""")
    escribir(f"  - Restricciones CHECK/UNIQUE/FK definidas: {restricciones}")


# =====================================================
# B) Datos cargados
# =====================================================
def seccion_datos(cursor):
    # Revisa que estén cargados los datos esperados (conteos de filas, documentos, chunks, funciones).
    escribir("\n## B) Datos cargados")
    # SQL: COUNT(*) de cada tabla (db.contar_filas)
    conteos = {t: db.contar_filas(cursor, t) for t in
               ["pelicula", "imagen", "embeddings_imagen", "documento", "usuario", "sala", "asiento",
                "funcion", "boleta", "genero", "actor", "director", "clasificacion", "metodo_pago",
                "embeddings_texto", "pregunta", "consulta", "evaluacion"]}
    escribir("  - Filas por tabla: " + ", ".join(f"{t} {n}" for t, n in conteos.items()))
    revisar(conteos["pelicula"] == 40, "40 películas", str(conteos["pelicula"]))
    revisar(conteos["imagen"] == 40, "40 afiches (imagen)", str(conteos["imagen"]))
    revisar(conteos["embeddings_imagen"] == 40, "40 vectores CLIP de afiches (512 dim)",
            str(conteos["embeddings_imagen"]))

    # SQL: cuántos documentos hay de cada tipo (GROUP BY tipo)
    cursor.execute("SELECT d.tipo, COUNT(*) FROM documento AS d GROUP BY d.tipo;")
    por_tipo = dict(cursor.fetchall())
    revisar(por_tipo.get("sinopsis") == 40, "40 sinopsis", str(por_tipo.get("sinopsis")))
    revisar(por_tipo.get("resena", 0) >= 200, "200 reseñas cortas de clientes", str(por_tipo.get("resena")))
    revisar(por_tipo.get("critica") == 40, "40 críticas extensas", str(por_tipo.get("critica")))

    # Críticas de 800 a 1.500 palabras
    # SQL: palabras de cada crítica = largo del arreglo que sale de partir el texto por espacios
    cursor.execute("""
        SELECT p.titulo, array_length(regexp_split_to_array(trim(d.texto), '\\s+'), 1) AS palabras, d.fuente
        FROM documento AS d JOIN pelicula AS p ON p.id_pelicula = d.id_pelicula
        WHERE d.tipo = 'critica' ORDER BY palabras;""")
    criticas = cursor.fetchall()
    fuera = [f"{t} ({n})" for t, n, _ in criticas if not 800 <= n <= 1500]
    if criticas:
        escribir(f"  - Palabras por crítica: mínimo {criticas[0][1]}, máximo {criticas[-1][1]}, "
                 f"promedio {sum(c[1] for c in criticas) // len(criticas)}")
    revisar(not fuera, "Todas las críticas tienen entre 800 y 1.500 palabras",
            "fuera del rango: " + ", ".join(fuera) if fuera else "", aviso=True)
    revisar(all(c[2] for c in criticas), "Todas las críticas tienen fuente")

    # SQL: mínimo y máximo de reseñas por película (subconsulta con GROUP BY en el FROM)
    cursor.execute("""SELECT MIN(n), MAX(n) FROM (SELECT COUNT(*) AS n FROM documento AS d
                      WHERE d.tipo = 'resena' GROUP BY d.id_pelicula) AS x;""")
    minimo, maximo = cursor.fetchone()
    revisar(minimo and minimo >= 1, "Todas las películas tienen reseñas", f"entre {minimo} y {maximo} por película")
    cursor.execute("SELECT d.calificacion, COUNT(*) FROM documento AS d WHERE d.tipo = 'resena' "
                   "GROUP BY d.calificacion ORDER BY 1;")
    escribir("  - Reseñas por calificación: " + ", ".join(f"{c}★ {n}" for c, n in cursor.fetchall()))

    # SQL: cuántos usuarios hay por rol
    cursor.execute("SELECT u.rol, COUNT(*) FROM usuario AS u GROUP BY u.rol;")
    roles = dict(cursor.fetchall())
    revisar(roles.get("cliente") == 100 and roles.get("taquilla") == 5, "100 clientes y 5 usuarios de taquilla",
            str(roles))

    # Chunks: cada documento tiene chunks en las 3 estrategias
    for estrategia in ESTRATEGIAS:
        # SQL: documentos que NO tienen chunks con esta estrategia (NOT EXISTS)
        sin_chunks = uno(cursor, """
            SELECT COUNT(*) FROM documento AS d
            WHERE NOT EXISTS (SELECT 1 FROM embeddings_texto AS e
                              WHERE e.id_documento = d.id_documento AND e.estrategia_chunking = %s);""",
                         (estrategia,))
        revisar(sin_chunks == 0, f"Todos los documentos tienen chunks con {estrategia}",
                f"{sin_chunks} documentos sin chunks" if sin_chunks else "")
    # SQL: chunks por estrategia y tipo; GROUP BY 1, 2 = agrupar por las columnas 1 y 2 del SELECT
    cursor.execute("""
        SELECT e.estrategia_chunking, d.tipo, COUNT(*), ROUND(COUNT(*)::numeric / COUNT(DISTINCT d.id_documento), 1)
        FROM embeddings_texto AS e JOIN documento AS d ON d.id_documento = e.id_documento
        GROUP BY 1, 2 ORDER BY 2, 1;""")
    escribir("  - Chunks (estrategia, tipo, total, por documento):")
    filas = cursor.fetchall()
    for estrategia, tipo, total, promedio in filas:
        escribir(f"    - {estrategia} · {tipo}: {total} ({promedio} por documento)")
    por_critica = {f[0]: float(f[3]) for f in filas if f[1] == "critica"}
    revisar(len(set(por_critica.values())) == 3, "Las 3 estrategias producen números de chunks distintos en las críticas",
            str(por_critica))

    # Chunks que pasan de 128 tokens (el modelo los cortaría)
    # Se cuentan los tokens de cada chunk con el tokenizador del modelo
    tokenizer = modelo_texto().tokenizer
    for estrategia in ESTRATEGIAS:
        # SQL: todos los textos de chunks de esta estrategia
        cursor.execute("SELECT e.chunk_texto FROM embeddings_texto AS e WHERE e.estrategia_chunking = %s;",
                       (estrategia,))
        tokens = [len(tokenizer.tokenize(texto)) for (texto,) in cursor.fetchall()]
        largos = sum(1 for n in tokens if n > 128)
        # Aviso (no falla): el modelo solo corta los tokens que sobran al final del chunk
        revisar(largos == 0, f"{estrategia}: ningún chunk pasa de 128 tokens",
                f"{largos} de {len(tokens)} chunks pasan de 128 (el más largo tiene {max(tokens)}); "
                "el modelo ignora lo que pase de 128", aviso=True)

    # Funciones
    momento = db.ahora()
    # SQL: cuántas funciones faltan por empezar y la fecha de la última función
    proximas = uno(cursor, "SELECT COUNT(*) FROM funcion AS f WHERE f.fecha_hora >= %s;", (momento,))
    ultima = uno(cursor, "SELECT MAX(f.fecha_hora) FROM funcion AS f;")
    revisar(proximas > 0, "Hay funciones próximas", f"{proximas} funciones; la última es {ultima}")
    if ultima:
        dias = (ultima - momento).days
        revisar(dias >= 4, "Las funciones alcanzan hasta después de la sustentación (miércoles 9)",
                f"quedan {dias} días de funciones" + ("" if dias >= 4 else
                " → renovar con: docker compose exec app python scripts/cargar_datos_ejemplo.py --solo-funciones"),
                aviso=True)
    # SQL: películas sin ninguna función próxima (NOT EXISTS)
    sin_funcion = [fila["titulo"] for fila in db.consultar("""
        SELECT p.titulo FROM pelicula AS p
        WHERE NOT EXISTS (SELECT 1 FROM funcion AS f WHERE f.id_pelicula = p.id_pelicula AND f.fecha_hora >= %s)
        ORDER BY p.titulo;""", (momento,))]
    escribir(f"  - Películas sin funciones próximas (para mostrar RF-08): {', '.join(sin_funcion) or 'ninguna'}")
    # SQL: funciones próximas agotadas (boletas vendidas = asientos de la sala)
    agotadas = uno(cursor, """
        SELECT COUNT(*) FROM funcion AS f WHERE f.fecha_hora >= %s
          AND (SELECT COUNT(*) FROM boleta AS b WHERE b.id_funcion = f.id_funcion)
            = (SELECT COUNT(*) FROM asiento AS a WHERE a.id_sala = f.id_sala);""", (momento,))
    revisar(agotadas > 0, "Hay funciones próximas agotadas (para mostrar RF-08)", f"{agotadas}", aviso=True)
    # SQL: funciones con más boletas que asientos (debe dar 0)
    sobrevendidas = uno(cursor, """
        SELECT COUNT(*) FROM funcion AS f
        WHERE (SELECT COUNT(*) FROM boleta AS b WHERE b.id_funcion = f.id_funcion)
            > (SELECT COUNT(*) FROM asiento AS a WHERE a.id_sala = f.id_sala);""")
    revisar(sobrevendidas == 0, "Ninguna función tiene más boletas que asientos")
    # SQL: boletas con valor 0 o negativo (debe dar 0)
    mal_valor = uno(cursor, "SELECT COUNT(*) FROM boleta AS b WHERE b.valor <= 0;")
    revisar(mal_valor == 0, "Todas las boletas tienen valor > 0")


# =====================================================
# C) Restricciones de integridad: se intenta romperlas (y se deshace)
# =====================================================
def intentar(cursor, descripcion, sql, parametros, error_esperado):
    # Recibe: cursor, descripción, SQL que DEBERÍA fallar, parámetros y el error esperado.
    # SAVEPOINT: punto de guardado dentro de la transacción, para poder deshacer solo esta prueba
    cursor.execute("SAVEPOINT prueba;")
    try:
        cursor.execute(sql, parametros)
        revisar(False, descripcion, "¡la base de datos lo ACEPTÓ!")
    except error_esperado as error:
        revisar(True, descripcion, f"rechazado por {type(error).__name__}")
    except psycopg2.Error as error:
        revisar(True, descripcion, f"rechazado por {type(error).__name__}", aviso=False)
    finally:
        # ROLLBACK TO SAVEPOINT: deshace lo que se intentó, pase lo que pase
        cursor.execute("ROLLBACK TO SAVEPOINT prueba;")


def seccion_integridad(cursor):
    # Intenta romper las restricciones (UNIQUE, FK, CHECK) y comprueba que la base lo impida.
    escribir("\n## C) Restricciones de integridad (se intenta romperlas)")
    # SQL: una boleta existente para tomar ids reales
    cursor.execute("""SELECT b.id_funcion, b.id_sala, b.id_asiento, b.id_usuario_cliente, b.id_usuario_taquilla,
                             b.id_metodo_pago FROM boleta AS b LIMIT 1;""")
    funcion, sala, asiento, cliente, taquilla, metodo = cursor.fetchone()
    # SQL: un asiento que pertenece a OTRA sala
    otra_sala_asiento = uno(cursor, "SELECT a.id_asiento FROM asiento AS a WHERE a.id_sala <> %s LIMIT 1;", (sala,))
    # INSERT de boleta que se reutiliza en varias pruebas
    insertar = """INSERT INTO boleta (id_funcion, id_sala, id_asiento, id_usuario_cliente, id_usuario_taquilla,
                                      id_metodo_pago, fecha_compra, valor)
                  VALUES (%s, %s, %s, %s, %s, %s, NOW(), %s);"""
    # UNIQUE (id_funcion, id_asiento): el mismo asiento no se vende dos veces
    intentar(cursor, "Vender dos veces el mismo asiento en la misma función", insertar,
             (funcion, sala, asiento, cliente, taquilla, metodo, 10000), psycopg2.errors.UniqueViolation)
    # FK compuesta (id_sala, id_asiento): el asiento debe ser de la sala de la función
    intentar(cursor, "Vender un asiento de otra sala", insertar,
             (funcion, sala, otra_sala_asiento, cliente, taquilla, metodo, 10000), psycopg2.errors.ForeignKeyViolation)
    # FK (id_usuario_cliente, rol_cliente): solo usuarios con rol 'cliente' pueden comprar
    intentar(cursor, "Registrar como cliente a un usuario de taquilla", insertar,
             (funcion, sala, asiento, taquilla, taquilla, metodo, 10000), psycopg2.errors.ForeignKeyViolation)
    # CHECK (valor > 0)
    intentar(cursor, "Boleta con valor 0", insertar,
             (funcion, sala, asiento, cliente, taquilla, metodo, 0), psycopg2.errors.CheckViolation)
    # CHECK condicional: si tipo = 'resena', calificación y usuario son obligatorios
    intentar(cursor, "Reseña sin calificación (CHECK condicional de documento)",
             "INSERT INTO documento (id_pelicula, id_usuario, tipo, texto, fecha) VALUES (1, %s, 'resena', 'x', NOW());",
             (cliente,), psycopg2.errors.CheckViolation)
    # CHECK (calificacion BETWEEN 1 AND 5)
    intentar(cursor, "Calificación 6 estrellas",
             "INSERT INTO documento (id_pelicula, id_usuario, tipo, texto, calificacion, fecha) "
             "VALUES (1, %s, 'resena', 'x', 6, NOW());", (cliente,), psycopg2.errors.CheckViolation)
    # Se crea una pregunta y una consulta de prueba (se deshacen al final con ROLLBACK TO p0)
    cursor.execute("SAVEPOINT p0;")
    cursor.execute("INSERT INTO pregunta (texto) VALUES ('prueba auditoría') RETURNING id_pregunta;")
    id_pregunta = cursor.fetchone()[0]
    # CHECK: una consulta 'rag' debe tener estrategia de chunking
    intentar(cursor, "Consulta RAG sin estrategia de chunking",
             "INSERT INTO consulta (id_pregunta, tipo_consulta, k, fecha_hora) VALUES (%s, 'rag', 5, NOW());",
             (id_pregunta,), psycopg2.errors.CheckViolation)
    cursor.execute("INSERT INTO consulta (id_pregunta, tipo_consulta, estrategia_chunking, k, fecha_hora) "
                   "VALUES (%s, 'rag', 'semantic', 5, NOW()) RETURNING id_consulta;", (id_pregunta,))
    id_consulta = cursor.fetchone()[0]
    # CHECK: las métricas deben estar entre 0 y 1
    intentar(cursor, "Métrica RAGAS fuera de 0..1",
             "INSERT INTO evaluacion (id_consulta, faithfulness, answer_relevancy, context_recall) "
             "VALUES (%s, 1.5, 0.5, 0.5);", (id_consulta,), psycopg2.errors.CheckViolation)
    # CHECK: un resultado apunta a un chunk O a una imagen, no a los dos
    intentar(cursor, "Resultado que apunta a chunk Y a imagen a la vez",
             "INSERT INTO resultado (id_consulta, id_embedding, id_imagen, posicion, similitud) "
             "VALUES (%s, (SELECT MIN(e.id_embedding) FROM embeddings_texto AS e), 1, 1, 0.5);",
             (id_consulta,), psycopg2.errors.CheckViolation)
    # UNIQUE (id_sala, fecha_hora): no hay dos funciones en la misma sala a la misma hora
    intentar(cursor, "Dos funciones en la misma sala a la misma hora",
             "INSERT INTO funcion (id_pelicula, id_sala, fecha_hora, precio) "
             "SELECT f.id_pelicula, f.id_sala, f.fecha_hora, f.precio FROM funcion AS f LIMIT 1;",
             (), psycopg2.errors.UniqueViolation)
    cursor.execute("ROLLBACK TO SAVEPOINT p0;")


# =====================================================
# D) Consultas SQL de la app
# =====================================================
def seccion_sql_app(cursor):
    # Prueba cada función de db.py que usan las páginas (cartelera, detalle, compra, experimento).
    escribir("\n## D) Consultas SQL de las páginas")
    generos, clasificaciones, idiomas = db.opciones_filtros()
    revisar(generos and clasificaciones and idiomas, "Filtros de cartelera (géneros, clasificaciones, idiomas)",
            f"{len(generos)} géneros, {len(clasificaciones)} clasificaciones, idiomas: {', '.join(idiomas)}")
    revisar(len(db.cartelera()) == 40, "Cartelera sin filtros muestra las 40")
    from datetime import date
    # RF-01: cartelera filtrada por idioma y rango de estreno
    rf01 = db.cartelera(idioma="Español", estreno_desde=date(2005, 1, 1), estreno_hasta=date(2020, 12, 31))
    revisar(len(rf01) > 0 and all(p["idioma"] == "Español" and 2005 <= p["fecha_estreno"].year <= 2020 for p in rf01),
            "RF-01: idioma = Español y estreno entre 2005 y 2020",
            ", ".join(p["titulo"] for p in rf01))
    animacion = [g for g in generos if g.lower().startswith("anima")]
    if animacion:
        filtradas = db.cartelera(generos=animacion)
        revisar(len(filtradas) > 0, f"Cartelera filtrada por género {animacion[0]}", f"{len(filtradas)} películas")
    hoy = db.ahora().date()
    con_funcion_hoy = db.cartelera(dia_funcion=hoy)
    revisar(len(con_funcion_hoy) > 0, "Cartelera: películas con función hoy", f"{len(con_funcion_hoy)}")

    id_pelicula = con_funcion_hoy[0]["id_pelicula"] if con_funcion_hoy else 1
    detalle = db.detalle_pelicula(id_pelicula)
    revisar(detalle and detalle["director"], "Detalle de película (ficha, director, géneros)", detalle["titulo"])
    revisar(len(db.reparto(id_pelicula)) > 0, "Reparto de la película")
    for tipo in ("sinopsis", "resena", "critica"):
        revisar(len(db.documentos(id_pelicula, tipo)) > 0, f"Documentos tipo {tipo} de la película")
    funciones = db.funciones_proximas(id_pelicula)
    revisar(len(funciones) > 0, "RF-07: funciones próximas con capacidad y vendidas", f"{len(funciones)} funciones")
    libre = next((f for f in funciones if f["vendidas"] < f["capacidad"]), None)
    if libre:
        mapa = db.mapa_asientos(libre["id_funcion"])
        ocupados = sum(a["ocupado"] for a in mapa)
        revisar(len(mapa) == libre["capacidad"] and ocupados == libre["vendidas"],
                "RF-07: mapa de asientos coincide con capacidad y vendidas",
                f"{len(mapa)} asientos, {ocupados} ocupados")
        # Venta real de un asiento libre (se borra después) y doble venta del mismo asiento
        asiento = next(a for a in mapa if not a["ocupado"])
        cliente = db.usuarios("cliente")[0]["id_usuario"]
        taquilla = db.usuarios("taquilla")[0]["id_usuario"]
        metodo = db.metodos_pago()[0]["id_metodo_pago"]
        # INSERT real de una boleta con db.vender_boletas (se borra al final)
        ids = db.vender_boletas(libre["id_funcion"], [asiento["id_asiento"]], cliente, taquilla, metodo)
        revisar(len(ids) == 1, "RF-07: vender_boletas registra la boleta", f"boleta #{ids[0]}")
        try:
            # Se intenta vender el MISMO asiento otra vez: debe saltar UniqueViolation
            db.vender_boletas(libre["id_funcion"], [asiento["id_asiento"]], cliente, taquilla, metodo)
            revisar(False, "La app no deja vender dos veces el mismo asiento")
        except psycopg2.errors.UniqueViolation:
            revisar(True, "La app no deja vender dos veces el mismo asiento", "UniqueViolation")
        # SQL: se borra la boleta de prueba
        cursor.execute("DELETE FROM boleta AS b WHERE b.id_boleta = ANY(%s);", (ids,))
        cursor.connection.commit()
    revisar(len(db.metodos_pago()) > 0, "Métodos de pago")
    revisar(len(db.chunks_por_estrategia()) == 9, "Experimento: chunks por estrategia y tipo (3 x 3)")
    metricas = db.metricas_por_estrategia()
    revisar(len(metricas) == 3, "RF-06: métricas RAGAS por estrategia (consulta de la sección 7.3)",
            f"{len(metricas)} estrategias evaluadas" + (" → falta correr el experimento (Fase 6)" if not metricas else ""))
    db.resumen_consultas()
    revisar(True, "Resumen de consultas por tipo")


# =====================================================
# E) Rendimiento
# =====================================================
def seccion_rendimiento(cursor):
    # Mide cuánto tarda la búsqueda vectorial (debe ser < 1 segundo).
    escribir("\n## E) Rendimiento de la búsqueda vectorial (requisito: < 1 segundo)")
    vector = modelo_texto().encode("una comedia para ver en familia", normalize_embeddings=True)
    filtros = {"peliculas": [], "generos": [], "edad_maxima": None, "dia": None, "franja": None,
               "solo_disponibles": False}
    for estrategia in ESTRATEGIAS:
        inicio = time.time()
        # rag.buscar_chunks ejecuta el SELECT con ORDER BY <=> (búsqueda vectorial)
        rag.buscar_chunks(cursor, vector, estrategia, 5, filtros)
        ms = (time.time() - inicio) * 1000
        revisar(ms < 1000, f"Búsqueda vectorial {estrategia} (k = 5)", f"{ms:.0f} ms")
    filtros.update({"generos": ["Comedia"], "edad_maxima": 7, "dia": "hoy", "solo_disponibles": True})
    inicio = time.time()
    rag.buscar_chunks(cursor, vector, "semantic", 5, filtros)
    ms = (time.time() - inicio) * 1000
    revisar(ms < 1000, "Búsqueda híbrida con filtros + RF-08", f"{ms:.0f} ms")
    # SQL: EXPLAIN muestra el plan de ejecución; si dice "Index Scan" se usó el índice HNSW
    cursor.execute("EXPLAIN SELECT e.id_embedding FROM embeddings_texto AS e "
                   "ORDER BY e.vector_embedding <=> %s::vector LIMIT 5;", (rag.vector_a_texto(vector),))
    plan = " ".join(fila[0] for fila in cursor.fetchall())
    revisar("Index Scan" in plan, "PostgreSQL usa el índice HNSW para ORDER BY <=>", plan[:120], aviso=True)


# =====================================================
# F) El asistente con preguntas tipo profesor
# =====================================================
def guardado_bien(cursor, r):
    """Comprueba que la consulta quedó en consulta, query_embeddings y resultado."""
    # Recibe: el cursor y el resultado de responder(). Devuelve: una tupla con lo guardado.
    # SQL: tipo, estrategia y k de la consulta + cuántos vectores (query_embeddings)
    # y cuántos resultados (resultado) tiene guardados.
    cursor.execute("""
        SELECT c.tipo_consulta, c.estrategia_chunking, c.k,
               (SELECT COUNT(*) FROM query_embeddings AS q WHERE q.id_consulta = c.id_consulta),
               (SELECT COUNT(*) FROM resultado AS res WHERE res.id_consulta = c.id_consulta)
        FROM consulta AS c WHERE c.id_consulta = %s;""", (r["id_consulta"],))
    return cursor.fetchone()


def verificar_rf08(cursor, r):
    """Toda película recomendada (afiche con botón Comprar) tiene función próxima con puestos libres."""
    # Recibe: el cursor y el resultado. Devuelve: (True/False, detalle).
    if not r["filtros"].get("solo_disponibles") or r.get("tabla"):
        return True, "no aplica"
    desde, hasta = rag.rango_de_fechas(r["filtros"])
    malas = []
    for a in r["afiches"]:
        # SQL: funciones de la película en el rango con boletas < asientos (puestos libres)
        libres = uno(cursor, """
            SELECT COUNT(*) FROM funcion AS f
            WHERE f.id_pelicula = %s AND f.fecha_hora >= %s AND f.fecha_hora < %s
              AND (SELECT COUNT(*) FROM boleta AS b WHERE b.id_funcion = f.id_funcion)
                < (SELECT COUNT(*) FROM asiento AS a WHERE a.id_sala = f.id_sala);""",
                     (a["id_pelicula"], desde, hasta))
        if libres == 0:
            malas.append(a["titulo"])
    return not malas, ("recomendó sin función disponible: " + ", ".join(malas)) if malas else "todas disponibles"


def probar_pregunta(cursor, pregunta, esperado, estrategia="semantic", k=5):
    """Hace la pregunta al asistente y revisa lo que debería pasar."""
    # Recibe: cursor, pregunta, lo que se espera y la estrategia. Devuelve: el resultado (o None).
    escribir(f"\n### ❓ {pregunta}" + (f"  _(estrategia {estrategia})_" if estrategia != "semantic" else ""))
    try:
        # Se le hace la pregunta al asistente completo (rag.responder)
        r = rag.responder(pregunta, estrategia=estrategia, k=k)
    except Exception as error:   # noqa: BLE001
        revisar(False, "El asistente respondió", f"ERROR: {error}")
        return None
    consultas_de_prueba.append(r["id_consulta"])
    f = r["filtros"]
    escribir(f"- Filtros: {', '.join(f'{c}={v}' for c, v in f.items() if v not in (None, [], False))}")
    escribir(f"- Respuesta: {r['respuesta'].replace(chr(10), ' ')}")
    if r.get("tabla"):
        escribir(f"- Tabla: {[(t['titulo'], t['boletas_vendidas'], t['calificacion']) for t in r['tabla']]}")
    else:
        escribir(f"- Chunks: {[(c['titulo'], c['tipo'], round(float(c['similitud']), 3)) for c in r['chunks']]}")
    escribir(f"- Afiches: {[a['titulo'] for a in r['afiches']]} · {r['tiempo_ms']} ms")

    # Desde aquí se compara lo que respondió el asistente con lo esperado
    no_sabe = rag.NO_SE in r["respuesta"].lower()
    if esperado.get("no_sabe"):
        revisar(no_sabe, "Pregunta fuera del cine: dice 'no tengo esa información' (no inventa)")
    else:
        revisar(not no_sabe, "Respondió con información (no 'no tengo esa información')")
    if "estadistica" in esperado:
        revisar(f.get("estadistica") == esperado["estadistica"], f"Ruta SQL de ranking '{esperado['estadistica']}'",
                f"detectó {f.get('estadistica')}")
    if "cantidad" in esperado and r.get("tabla") is not None:
        revisar(len(r["tabla"]) == esperado["cantidad"], f"Tabla con {esperado['cantidad']} fila(s)",
                f"tiene {len(r['tabla'])}")
        revisar(len(r["afiches"]) == esperado["cantidad"], f"{esperado['cantidad']} afiche(s)",
                f"muestra {len(r['afiches'])}")
    if "top1" in esperado and r.get("tabla"):
        columna, valor = esperado["top1"]
        revisar(r["tabla"][0][columna] == valor, "El primero del ranking coincide con el SQL independiente",
                f"esperado {columna} = {valor}, salió {r['tabla'][0]['titulo']} con {r['tabla'][0][columna]}")
    if r.get("tabla"):
        revisar(any(fila["titulo"].lower() in r["respuesta"].lower() for fila in r["tabla"]),
                "La respuesta nombra las películas por su título")
    if "pelicula" in esperado:
        revisar(esperado["pelicula"] in f.get("peliculas", []), f"Detectó la película {esperado['pelicula']}",
                str(f.get("peliculas")))
        if r["chunks"]:
            revisar(all(c["titulo"] == esperado["pelicula"] for c in r["chunks"]), "Todos los chunks son de esa película")
    if "genero" in esperado:
        revisar(esperado["genero"] in f.get("generos", []), f"Detectó el género {esperado['genero']}", str(f.get("generos")))
    if "dia" in esperado:
        revisar(f.get("dia") == esperado["dia"], f"Detectó el día '{esperado['dia']}'", str(f.get("dia")))
    if "franja" in esperado:
        revisar(f.get("franja") == esperado["franja"], f"Detectó la franja '{esperado['franja']}'", str(f.get("franja")))
    if "edad" in esperado:
        revisar(f.get("edad_maxima") is not None and f["edad_maxima"] <= esperado["edad"],
                f"Filtro de edad ≤ {esperado['edad']}", str(f.get("edad_maxima")))
    if "tipo_chunk" in esperado and r["chunks"]:
        revisar(any(c["tipo"] == esperado["tipo_chunk"] for c in r["chunks"]),
                f"Recuperó al menos un chunk de tipo {esperado['tipo_chunk']}")
    if "contiene" in esperado:
        revisar(any(p.lower() in r["respuesta"].lower() for p in esperado["contiene"]),
                f"La respuesta menciona {' o '.join(esperado['contiene'])}")
    if "sin_afiches" in esperado:
        revisar(not r["afiches"], "No muestra afiches (no hay nada que recomendar)")
    ok, detalle = verificar_rf08(cursor, r)
    revisar(ok, "RF-08: solo recomienda películas con función próxima y puestos libres", detalle)
    revisar(bool(r.get("consultas_sql")), "Muestra el SQL ejecutado (🔍 Ver consulta SQL)",
            f"{len(r.get('consultas_sql') or [])} consultas")
    # Se revisa que haya quedado guardada en pregunta, consulta, query_embeddings y resultado
    tipo, estrategia_guardada, k_guardado, vectores, resultados = guardado_bien(cursor, r)
    if r.get("tabla"):
        revisar(tipo == "sql" and vectores == 1, "Guardada como consulta tipo 'sql' con su vector")
    else:
        revisar(tipo == "rag" and estrategia_guardada == estrategia and k_guardado == k and vectores == 1
                and resultados == len(r["chunks"]),
                "Guardada en pregunta + consulta (estrategia, k) + query_embeddings + resultado",
                f"{resultados} resultados")
    return r


def seccion_asistente(cursor):
    # Le hace al asistente las preguntas que podría hacer el profesor y revisa cada respuesta.
    escribir("\n## F) Asistente (preguntas que podría hacer el profesor)")
    # Títulos reales de algunas películas (como quedaron guardados en español)
    t = {nombre: titulo_real(cursor, patron) for nombre, patron in {
        "parasitos": "Par%sitos", "caballero": "El caballero oscuro", "interstellar": "Interstellar",
        "padrino": "El padrino%", "coco": "Coco", "titanic": "Titanic", "toy": "Toy Story"}.items()}
    escribir(f"- Títulos usados: {t}")

    # Respuestas "correctas" calculadas con SQL directo, para comparar con lo que dice el asistente
    # (se compara el VALOR y no el título, porque puede haber empates)
    # SQL: mayor número de boletas vendidas por una película (LEFT JOIN para incluir las de 0)
    top_vista = db.consultar("""
        SELECT COUNT(b.id_boleta) AS n FROM pelicula AS p
        LEFT JOIN funcion AS f ON f.id_pelicula = p.id_pelicula
        LEFT JOIN boleta AS b ON b.id_funcion = f.id_funcion
        GROUP BY p.id_pelicula ORDER BY n DESC LIMIT 1;""")[0]["n"]
    # SQL: la peor calificación promedio de reseñas
    peor = db.consultar("""
        SELECT ROUND(AVG(d.calificacion), 1) AS c FROM documento AS d
        WHERE d.tipo = 'resena' GROUP BY d.id_pelicula ORDER BY c ASC LIMIT 1;""")[0]["c"]
    # SQL: director de Interstellar (JOIN director)
    director_interstellar = db.consultar("""
        SELECT d.nombre FROM pelicula AS p JOIN director AS d ON d.id_director = p.id_director
        WHERE p.titulo = %s;""", (t["interstellar"],))[0]["nombre"] if t["interstellar"] else "?"

    # Lista de (pregunta, lo que se espera que pase)
    preguntas = [
        ("Recomiéndame una comedia para ver en familia esta noche",
         {"genero": "Comedia", "dia": "hoy", "franja": "noche", "edad": 7}),
        ("Quiero ver algo de terror el fin de semana", {"genero": "Terror", "dia": "fin de semana"}),
        ("Una película animada para ir con niños pequeños mañana", {"dia": "mañana", "edad": 7}),
        ("Una película de ciencia ficción que haga pensar", {"genero": "Ciencia ficción"}),
        ("Algo emocionante para ver hoy en la tarde", {"dia": "hoy", "franja": "tarde"}),
        (f"¿De qué trata {t['parasitos']}?", {"pelicula": t["parasitos"]}),
        (f"¿Qué dijo la crítica sobre la actuación de Heath Ledger en {t['caballero']}?",
         {"pelicula": t["caballero"], "tipo_chunk": "critica", "contiene": ["Ledger", "Joker", "Guasón"]}),
        (f"¿Qué opinan los clientes de {t['coco']}?", {"pelicula": t["coco"], "tipo_chunk": "resena"}),
        (f"¿Qué dijo la crítica sobre la música de {t['interstellar']}?",
         {"pelicula": t["interstellar"], "contiene": ["Zimmer", "música", "banda sonora"]}),
        (f"¿Quién dirigió {t['interstellar']}?",
         {"pelicula": t["interstellar"], "contiene": [director_interstellar.split()[-1]]}),
        (f"¿Cuánto dura {t['titanic']} y quiénes actúan?", {"pelicula": t["titanic"], "contiene": ["min", "DiCaprio"]}),
        (f"¿Puedo ir a ver {t['padrino']} esta semana?",
         {"contiene": ["no tiene funciones", "no hay funciones", "sin funciones", "no tiene función",
                       "no está disponible", "no está en cartelera", "no se proyecta"]}),
        ("¿Cuál es la película más vista?", {"estadistica": "mas_vistas", "cantidad": 1, "top1": ("boletas_vendidas", top_vista)}),
        ("¿Cuáles son las 3 películas más vistas?", {"estadistica": "mas_vistas", "cantidad": 3}),
        ("¿Cuáles son las películas mejor calificadas?", {"estadistica": "mejor_calificadas", "cantidad": 5}),
        ("¿Cuál es la película más mala?", {"estadistica": "peor_calificadas", "cantidad": 1, "top1": ("calificacion", peor)}),
        ("¿Qué películas tienen menos puestos disponibles?", {"estadistica": "mas_llenas"}),
        ("¿Cuál es la capital de Francia?", {"no_sabe": True}),
    ]
    for pregunta, esperado in preguntas:
        if any(v is None for v in esperado.values()) or "None" in pregunta:
            escribir(f"\n### ⏭️ {pregunta} — se salta (no se encontró la película)")
            continue
        probar_pregunta(cursor, pregunta, esperado)

    # La misma pregunta con las 3 estrategias (como en el experimento)
    for estrategia in ("fixed-size", "sentence-aware"):
        probar_pregunta(cursor, f"¿Qué dijo la crítica sobre la actuación de Heath Ledger en {t['caballero']}?",
                        {"pelicula": t["caballero"], "tipo_chunk": "critica"}, estrategia=estrategia)


# =====================================================
# G) Afiches con CLIP
# =====================================================
def seccion_afiches(cursor):
    # Prueba la búsqueda de afiches con CLIP (texto -> imagen).
    escribir("\n## G) Buscar por afiche (RF-03, CLIP texto → imagen)")
    for descripcion, patron in [("un dinosaurio", "Jurassic"), ("dibujos animados con juguetes", "Toy Story"),
                                ("un barco en el mar", "Titanic"), ("un hombre con una nave espacial", None)]:
        resultados = rag.buscar_afiches(descripcion, k=3)
        titulos = [r["titulo"] for r in resultados]
        if patron:
            revisar(any(patron.lower() in x.lower() for x in titulos), f"'{descripcion}' encuentra {patron} en el top 3",
                    str(titulos), aviso=True)
        else:
            escribir(f"  - '{descripcion}' → {titulos}")
    # SQL: las 4 últimas consultas con su vector CLIP y cuántas imágenes devolvieron
    ultima = db.consultar("""
        SELECT c.id_consulta, c.tipo_consulta, (q.vector_clip IS NOT NULL) AS tiene_clip,
               (SELECT COUNT(*) FROM resultado AS r WHERE r.id_consulta = c.id_consulta AND r.id_imagen IS NOT NULL) AS imagenes
        FROM consulta AS c JOIN query_embeddings AS q ON q.id_consulta = c.id_consulta
        ORDER BY c.id_consulta DESC LIMIT 4;""")
    for fila in ultima:
        consultas_de_prueba.append(fila["id_consulta"])
    revisar(ultima and ultima[0]["tipo_consulta"] == "vectorial" and ultima[0]["tiene_clip"] and ultima[0]["imagenes"] == 3,
            "Se guarda como consulta 'vectorial' con vector CLIP y 3 resultados de imagen")


# =====================================================
# H) Reseña nueva
# =====================================================
def seccion_resena(cursor):
    # Guarda una reseña de prueba y revisa que se vectorice y se pueda encontrar.
    escribir("\n## H) Reseña nueva de un cliente")
    cliente = db.usuarios("cliente")[0]["id_usuario"]
    texto = ("La vi con mis abuelos y nos encantó la escena del tren submarino. "
             "La fotografía es preciosa. Volvería a verla sin dudarlo.")
    id_pelicula = db.lista_peliculas()[0]["id_pelicula"]   # cualquier película que exista
    # INSERT en documento + chunks en embeddings_texto (rag.guardar_resena)
    id_documento, n = rag.guardar_resena(id_pelicula, cliente, 5, texto)
    # SQL: cuántos chunks quedaron por estrategia para ese documento
    cursor.execute("SELECT e.estrategia_chunking, COUNT(*) FROM embeddings_texto AS e "
                   "WHERE e.id_documento = %s GROUP BY 1;", (id_documento,))
    por_estrategia = dict(cursor.fetchall())
    revisar(set(por_estrategia) == set(ESTRATEGIAS), "La reseña se guarda y se vectoriza con las 3 estrategias",
            f"documento #{id_documento}, {n} chunks: {por_estrategia}")
    vector = modelo_texto().encode("escena del tren submarino con los abuelos", normalize_embeddings=True)
    chunks = rag.buscar_chunks(cursor, vector, "semantic", 3,
                               {"peliculas": [], "generos": [], "edad_maxima": None, "solo_disponibles": False})
    revisar(any("tren submarino" in c["chunk_texto"] for c in chunks), "La búsqueda semántica ya la encuentra")
    # SQL: se borra la reseña de prueba; ON DELETE CASCADE borra también sus chunks
    cursor.execute("DELETE FROM documento AS d WHERE d.id_documento = %s;", (id_documento,))   # cascada a chunks
    cursor.connection.commit()
    escribir("  - (reseña de prueba borrada)")


# =====================================================
# Limpieza y programa principal
# =====================================================
def borrar_consultas_de_prueba(cursor):
    # Borra todo lo que la auditoría creó en pregunta, consulta, query_embeddings, resultado y evaluacion.
    if not consultas_de_prueba:
        return
    # SQL: preguntas de esas consultas (para borrarlas al final)
    cursor.execute("SELECT c.id_pregunta FROM consulta AS c WHERE c.id_consulta = ANY(%s);", (consultas_de_prueba,))
    preguntas = [fila[0] for fila in cursor.fetchall()]
    # SQL: se borra primero lo que depende de consulta (hijos) y luego consulta (padre)
    cursor.execute("DELETE FROM resultado AS r WHERE r.id_consulta = ANY(%s);", (consultas_de_prueba,))
    cursor.execute("DELETE FROM evaluacion AS e WHERE e.id_consulta = ANY(%s);", (consultas_de_prueba,))
    cursor.execute("DELETE FROM consulta AS c WHERE c.id_consulta = ANY(%s);", (consultas_de_prueba,))   # cascada a query_embeddings
    # SQL: preguntas libres (sin ground_truth) que ya no tienen consultas
    cursor.execute("""DELETE FROM pregunta AS p WHERE p.id_pregunta = ANY(%s) AND p.ground_truth IS NULL
                      AND NOT EXISTS (SELECT 1 FROM consulta AS c WHERE c.id_pregunta = p.id_pregunta);""", (preguntas,))
    cursor.connection.commit()
    escribir(f"\n_(Se borraron las {len(consultas_de_prueba)} consultas de prueba de la auditoría.)_")


def main():
    # Corre todas las secciones (o las que se pidan) y guarda el reporte.
    escribir(f"# Auditoría de Cinepailas — {db.formato_fecha_hora(db.ahora())}")
    conexion = db.conectar()
    cursor = conexion.cursor()
    secciones = [seccion_esquema, seccion_datos, seccion_integridad, seccion_sql_app, seccion_rendimiento,
                 seccion_asistente, seccion_afiches, seccion_resena]
    if len(sys.argv) > 1:   # por ejemplo: python scripts/auditoria.py asistente
        secciones = [s for s in secciones if any(a in s.__name__ for a in sys.argv[1:])]
    # Cada sección se confirma por separado; si una falla se deshace (rollback) y se sigue
    try:
        for seccion in secciones:
            try:
                seccion(cursor)
                conexion.commit()
            except Exception:   # noqa: BLE001  — una sección que falla no detiene las demás
                conexion.rollback()
                revisar(False, f"La sección {seccion.__name__} terminó sin errores",
                        traceback.format_exc().splitlines()[-1])
                escribir("```\n" + traceback.format_exc() + "```")
    # finally: esto se ejecuta siempre, aunque haya errores
    finally:
        try:
            borrar_consultas_de_prueba(cursor)
        except Exception:   # noqa: BLE001
            conexion.rollback()
        conexion.close()
        escribir(f"\n## Resumen: ✅ {resumen['ok']} · ⚠️ {resumen['aviso']} · ❌ {resumen['falla']}")
        REPORTE.write_text("\n".join(lineas), encoding="utf-8")
        print(f"\nReporte guardado en {REPORTE}")


if __name__ == "__main__":
    main()
