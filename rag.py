# =====================================================
# Cinepailas - rag.py
# El "cerebro" del asistente. Aquí está:
#   1) extraer_filtros:   el LLM lee la pregunta y saca filtros (género, edad, horario...)
#   2) buscar_chunks:     búsqueda HÍBRIDA = similitud vectorial (<=>) + filtros SQL (WHERE)
#   3) funciones_disponibles: RF-08, funciones próximas con asientos libres
#   4) generar_respuesta: el LLM responde usando SOLO lo recuperado
#   5) guardar_consulta:  todo queda en pregunta, consulta, query_embeddings y resultado
#   6) responder:         une todo lo anterior (lo usa el chat y el experimento)
#   7) buscar_afiches:    búsqueda texto -> imagen con CLIP (RF-03)
#   7b) buscar_afiches_por_imagen: búsqueda imagen -> imagen con CLIP
#   7c) buscar_textos_por_imagen:  búsqueda imagen -> texto con CLIP (sinopsis)
#   (texto -> texto es el RAG de responder/buscar_chunks)
# =====================================================
# json: para leer el JSON de filtros que devuelve el LLM
# re: expresiones regulares (buscar "hoy", "esta noche"...)
# time: para medir cuánto tarda cada respuesta (tiempo_respuesta_ms)
# datetime/timedelta: para calcular rangos de fechas (hoy, mañana, fin de semana)
import json
import re
import time
from datetime import datetime, timedelta

# Funciones propias del proyecto: conexión a la BD, LLM y modelos de embeddings
from db import ahora, conectar, formato_fecha_hora, registrar_sql, texto_sql
from llm import preguntar_llm
from modelos import modelo_clip, modelo_clip_texto, modelo_texto, vector_a_texto


DIAS_POR_DEFECTO = 7   # si la pregunta no dice cuándo, se miran las funciones de los próximos 7 días

# Franjas del día para filtrar funciones (hora de inicio, hora de fin)
FRANJAS = {"tarde": (12, 18), "noche": (18, 24)}


# =====================================================
# 1) Filtros automáticos a partir de la pregunta
# =====================================================
def extraer_filtros(pregunta, generos_disponibles, titulos_disponibles):
    """Le pide al LLM que convierta la pregunta en filtros SQL.

    Devuelve un diccionario como:
      {"peliculas": [], "generos": ["Comedia"], "edad_maxima": 7, "dia": "hoy",
       "franja": "noche", "solo_disponibles": true}

    El filtro de película es importante: los chunks no traen el título escrito
    (una sinopsis no dice "El padrino"), así que si preguntan por una película
    concreta, la búsqueda vectorial sola no sabría cuál es.
    """
    # Recibe: la pregunta, la lista de géneros y la lista de títulos que existen en la BD.
    # Devuelve: un diccionario de filtros. No ejecuta SQL (solo llama al LLM).
    # "mensajes" es la conversación que se manda al LLM: un mensaje "system" (su rol)
    # y un mensaje "user" con la pregunta y las reglas para armar el JSON.
    mensajes = [
        {"role": "system", "content": "Extraes filtros de búsqueda de preguntas sobre películas. "
                                      "Respondes solo con JSON válido."},
        {"role": "user", "content": f"""Pregunta del cliente: "{pregunta}"

Devuelve un JSON con estas claves:
- "peliculas": lista de películas que la pregunta nombra EXPLÍCITAMENTE (aunque sea en inglés o
  con otro nombre), escritas exactamente como en esta lista: {" | ".join(titulos_disponibles)}.
  Si no nombra ninguna, lista vacía.
- "generos": lista de géneros mencionados EXPLÍCITAMENTE, escritos exactamente como en esta lista:
  {", ".join(generos_disponibles)}. Si no menciona ninguno, lista vacía.
- "edad_maxima": edad mínima más alta permitida si pide algo para niños o familia
  (niños pequeños = 0, familia o niños = 7, adolescentes = 12). Si no dice nada, null.
- "dia": "hoy" si dice hoy, esta noche o esta tarde; "mañana" o "fin de semana" si lo menciona;
  si no, null.
- "franja": "tarde" o "noche" si lo menciona ("esta noche" = "noche"); si no, null.
- "solo_disponibles": true si el cliente quiere que le RECOMIENDEN qué ver o ir a ver al cine;
  false si solo pregunta información de una película (de qué trata, qué dijo la crítica, quién actúa).
- "estadistica": si la pregunta pide un DATO NUMÉRICO o un RANKING del cine (no opiniones), una de:
  "mas_vistas" (más vistas, más vendidas, más boletas, más populares en taquilla),
  "mas_llenas" (más ocupadas, menos puestos o salas disponibles, casi agotadas),
  "mejor_calificadas" (mejor calificación, más estrellas, la mejor, la más buena),
  "peor_calificadas" (peor calificación, menos estrellas, la peor, la más mala),
  "menos_vistas" (menos vistas, menos vendidas, menos boletas).
  Si no pide ninguna de esas, null.
- "cantidad": cuántas películas quiere ver en el ranking. 1 si pregunta en SINGULAR
  ("la película más vista", "cuál es la más vendida"); el número si lo dice ("las 3 más vistas");
  5 si pregunta en PLURAL sin número ("las películas más vistas"). Si no es ranking, null."""},
    ]
    # temperatura=0: respuestas estables; formato_json=True: el LLM debe devolver JSON.
    # Si el LLM falla o el JSON viene dañado, se sigue sin filtros (diccionario vacío).
    try:
        filtros = json.loads(preguntar_llm(mensajes, temperatura=0, formato_json=True))
    except (ValueError, RuntimeError):
        filtros = {}
    # Nos aseguramos de que vengan todas las claves y que los géneros existan de verdad
    # Refuerzo sin LLM: si la pregunta dice "hoy", "esta noche" o "esta tarde", es HOY
    # (el LLM a veces deja el día vacío y solo pone la franja)
    texto = pregunta.lower()
    if not filtros.get("dia") and re.search(r"\b(hoy|esta noche|esta tarde|esta misma noche)\b", texto):
        filtros["dia"] = "hoy"

    # Diccionario final: se descartan títulos o géneros que el LLM haya inventado
    # (solo quedan los que existen en la BD) y la estadística debe ser una de las conocidas.
    return {
        "peliculas": [t for t in filtros.get("peliculas") or [] if t in titulos_disponibles],
        "generos": [g for g in filtros.get("generos") or [] if g in generos_disponibles],
        "edad_maxima": filtros.get("edad_maxima"),
        "dia": filtros.get("dia"),
        "franja": filtros.get("franja"),
        "solo_disponibles": bool(filtros.get("solo_disponibles", True)),
        "estadistica": filtros.get("estadistica") if filtros.get("estadistica") in ESTADISTICAS else None,
        "cantidad": cantidad_valida(filtros.get("cantidad")),
    }


def cantidad_valida(valor):
    """Convierte la cantidad pedida en un número entre 1 y 20 (o None si no vino)."""
    # Recibe: lo que dijo el LLM (puede ser texto, número o None).
    # min(max(x, 1), 20) deja el número entre 1 y 20; si no es número, devuelve None.
    try:
        return min(max(int(valor), 1), 20)
    except (TypeError, ValueError):
        return None


def rango_de_fechas(filtros):
    """Convierte el filtro de día en un rango [desde, hasta) de fecha y hora."""
    # Recibe: el diccionario de filtros. Devuelve: (desde, hasta) como datetime.
    # "desde" se incluye y "hasta" no (rango medio abierto).
    momento = ahora()
    hoy = momento.date()
    # "hoy": desde este momento hasta la medianoche
    if filtros.get("dia") == "hoy":
        desde, hasta = momento, datetime.combine(hoy + timedelta(days=1), datetime.min.time())
    # "mañana": desde las 00:00 de mañana hasta las 00:00 de pasado mañana
    elif filtros.get("dia") == "mañana":
        manana = datetime.combine(hoy + timedelta(days=1), datetime.min.time())
        desde, hasta = manana, manana + timedelta(days=1)
    # "fin de semana": sábado y domingo (si ya es fin de semana, desde ahora)
    elif filtros.get("dia") == "fin de semana":
        dias_hasta_sabado = (5 - hoy.weekday()) % 7   # 5 = sábado
        sabado = datetime.combine(hoy + timedelta(days=dias_hasta_sabado), datetime.min.time())
        desde, hasta = max(momento, sabado), sabado + timedelta(days=2)
    # Si no dijo cuándo: los próximos 7 días
    else:
        desde, hasta = momento, momento + timedelta(days=DIAS_POR_DEFECTO)
    return desde, hasta


def condicion_funcion_disponible(filtros, parametros):
    """Arma el pedazo de SQL que exige una función próxima CON asientos libres (RF-08).

    Una función tiene asientos libres si el número de boletas vendidas
    es menor que el número de asientos de su sala.
    Va agregando a 'parametros' los valores que usa (%s).
    """
    # Recibe: los filtros y la lista de parámetros (se le agregan valores).
    # Devuelve: un texto SQL (EXISTS ...) que se pega dentro del WHERE de buscar_chunks.
    # SQL del EXISTS: hay al menos una función de la película (f.id_pelicula = p.id_pelicula)
    #   - dentro del rango de fechas (>= desde y < hasta),
    #   - opcionalmente en la franja (tarde/noche),
    #   - y con boletas vendidas < asientos de la sala (quedan puestos libres).
    desde, hasta = rango_de_fechas(filtros)
    sql = """
        EXISTS (
            SELECT 1
            FROM funcion AS f
            WHERE f.id_pelicula = p.id_pelicula
              AND f.fecha_hora >= %s AND f.fecha_hora < %s
              {franja}
              AND (SELECT COUNT(*) FROM boleta AS b WHERE b.id_funcion = f.id_funcion)
                < (SELECT COUNT(*) FROM asiento AS a WHERE a.id_sala = f.id_sala)
        )"""
    # Los dos %s de fecha_hora se llenan con desde y hasta
    parametros += [desde, hasta]
    franja = ""
    # Si pidió tarde o noche, se agrega la condición de hora.
    # EXTRACT(HOUR FROM ...) saca solo la hora (0 a 23) de la fecha de la función.
    if filtros.get("franja") in FRANJAS:
        hora_inicio, hora_fin = FRANJAS[filtros["franja"]]
        franja = "AND EXTRACT(HOUR FROM f.fecha_hora) >= %s AND EXTRACT(HOUR FROM f.fecha_hora) < %s"
        parametros += [hora_inicio, hora_fin]
    # .format reemplaza {franja} por la condición de hora (o por nada)
    return sql.format(franja=franja)


# =====================================================
# 2) Búsqueda híbrida: vectores + filtros SQL
# =====================================================
def buscar_chunks(cursor, vector, estrategia, k, filtros):
    """Devuelve los k chunks más parecidos a la pregunta, cumpliendo los filtros.

    <=> es la DISTANCIA coseno de pgvector (0 = idénticos, 2 = opuestos).
    Similitud = 1 - distancia.
    """
    # Recibe: el cursor, el vector de la pregunta (384 números), la estrategia de chunking,
    # cuántos resultados (k) y los filtros. Devuelve: lista de chunks con su similitud.
    # El vector se pasa a texto "[0.1, 0.2, ...]" porque así lo recibe pgvector.
    # La primera condición siempre es la estrategia (fixed-size, sentence-aware o semantic).
    vector_sql = vector_a_texto(vector)
    condiciones = ["e.estrategia_chunking = %s"]
    parametros = [vector_sql, estrategia]

    # Filtro por película nombrada en la pregunta
    if filtros.get("peliculas"):
        condiciones.append("p.titulo = ANY(%s)")
        parametros.append(filtros["peliculas"])

    # Filtro por género (tabla puente pelicula_genero, relación N:M)
    if filtros.get("generos"):
        condiciones.append("""
            EXISTS (SELECT 1
                    FROM pelicula_genero AS pg
                    JOIN genero AS g ON g.id_genero = pg.id_genero
                    WHERE pg.id_pelicula = p.id_pelicula AND g.nombre = ANY(%s))""")
        parametros.append(filtros["generos"])

    # Filtro por edad: la clasificación de la película no puede pedir más edad que la permitida
    if filtros.get("edad_maxima") is not None:
        condiciones.append("c.edad_minima <= %s")
        parametros.append(filtros["edad_maxima"])

    # RF-08: solo películas con funciones próximas y puestos libres
    if filtros.get("solo_disponibles"):
        condiciones.append(condicion_funcion_disponible(filtros, parametros))

    # Al final van el vector (para el ORDER BY) y k (para el LIMIT)
    parametros += [vector_sql, k]

    # Con filtros, el índice HNSW podría devolver menos de k filas;
    # "iterative_scan" (pgvector 0.8) le dice que siga buscando hasta completar k.
    cursor.execute("SET hnsw.iterative_scan = strict_order;")
    # SQL de la búsqueda híbrida:
    # - SELECT: el chunk, el tipo y fuente del documento, la película y la similitud.
    # - embeddings_texto -> documento -> pelicula -> clasificacion (JOINs por llaves foráneas).
    # - WHERE: la estrategia + los filtros armados arriba (parte "relacional").
    # - ORDER BY distancia <=>: primero los chunks más parecidos (parte "vectorial", usa el índice HNSW).
    # - LIMIT k: solo los k mejores.
    cursor.execute(f"""
        SELECT e.id_embedding, e.chunk_texto, d.tipo, d.fuente,
               p.id_pelicula, p.titulo,
               1 - (e.vector_embedding <=> %s::vector) AS similitud
        FROM embeddings_texto AS e
        JOIN documento     AS d ON d.id_documento = e.id_documento
        JOIN pelicula      AS p ON p.id_pelicula = d.id_pelicula
        JOIN clasificacion AS c ON c.id_clasificacion = p.id_clasificacion
        WHERE {" AND ".join(condiciones)}
        ORDER BY e.vector_embedding <=> %s::vector
        LIMIT %s;
    """, parametros)

    # Se convierte cada fila en un diccionario con nombres de columna
    columnas = ["id_embedding", "chunk_texto", "tipo", "fuente", "id_pelicula", "titulo", "similitud"]
    return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]


# =====================================================
# 3) RF-08: funciones próximas con asientos libres
# =====================================================
def funciones_disponibles(cursor, ids_peliculas, filtros, maximo_por_pelicula=3):
    """Para cada película, sus próximas funciones con asientos libres.

    Devuelve {id_pelicula: [ {fecha_hora, sala, precio, libres}, ... ]}
    """
    # Recibe: el cursor, los ids de las películas encontradas, los filtros y cuántas funciones
    # mostrar por película. Devuelve un diccionario {id_pelicula: [funciones]}.
    # Si no hay películas, no hace falta consultar nada
    if not ids_peliculas:
        return {}
    # Mismo rango de fechas y franja que en la búsqueda
    desde, hasta = rango_de_fechas(filtros)
    parametros = [list(ids_peliculas), desde, hasta]
    franja = ""
    if filtros.get("franja") in FRANJAS:
        franja = "AND EXTRACT(HOUR FROM f.fecha_hora) >= %s AND EXTRACT(HOUR FROM f.fecha_hora) < %s"
        parametros += list(FRANJAS[filtros["franja"]])

    # SQL:
    # - libres = asientos de la sala - boletas vendidas de esa función (dos subconsultas COUNT).
    # - JOIN sala: nombre de la sala.
    # - WHERE id_pelicula = ANY(lista): funciones de cualquiera de las películas encontradas.
    # - Rango de fechas y franja opcional; ORDER BY fecha_hora: las más cercanas primero.
    cursor.execute(f"""
        SELECT f.id_pelicula, f.id_funcion, f.fecha_hora, s.nombre AS sala, f.precio,
               (SELECT COUNT(*) FROM asiento AS a WHERE a.id_sala = f.id_sala)
             - (SELECT COUNT(*) FROM boleta  AS b WHERE b.id_funcion = f.id_funcion) AS libres
        FROM funcion AS f
        JOIN sala AS s ON s.id_sala = f.id_sala
        WHERE f.id_pelicula = ANY(%s)
          AND f.fecha_hora >= %s AND f.fecha_hora < %s
          {franja}
        ORDER BY f.fecha_hora;
    """, parametros)

    # Se agrupan las funciones por película y se dejan solo las que tienen puestos libres
    # (máximo 3 por película para no llenar el contexto del LLM)
    disponibles = {}
    for id_pelicula, id_funcion, fecha_hora, sala, precio, libres in cursor.fetchall():
        lista = disponibles.setdefault(id_pelicula, [])
        if libres > 0 and len(lista) < maximo_por_pelicula:
            lista.append({"id_funcion": id_funcion, "fecha_hora": fecha_hora, "sala": sala,
                          "precio": float(precio), "libres": libres})
    return disponibles


# =====================================================
# 4) Respuesta del LLM con el contexto recuperado
# =====================================================
NOMBRES_TIPO = {"sinopsis": "Sinopsis", "resena": "Reseña de un cliente", "critica": "Crítica"}


def armar_contexto(chunks, funciones):
    """Arma el texto que se le pasa al LLM: los chunks numerados y las funciones."""
    # Recibe: la lista de chunks y las funciones (o None). Devuelve: un texto largo.
    # Cada chunk se numera [1], [2]... para que el LLM pueda citarlo
    partes = []
    for posicion, chunk in enumerate(chunks, start=1):
        partes.append(f"[{posicion}] {chunk['titulo']} ({NOMBRES_TIPO[chunk['tipo']]}): {chunk['chunk_texto']}")

    # Si se pidió recomendación, se agrega la lista de funciones disponibles de cada película
    if funciones is not None:
        partes.append("\nFUNCIONES DISPONIBLES (próximas, con asientos libres):")
        titulos = {c["id_pelicula"]: c["titulo"] for c in chunks}
        for id_pelicula, titulo in titulos.items():
            lista = funciones.get(id_pelicula, [])
            if lista:
                horarios = "; ".join(f"{formato_fecha_hora(f['fecha_hora'])} en {f['sala']}, "
                                     f"{f['libres']} puestos libres, ${f['precio']:,.0f}" for f in lista)
                partes.append(f"- {titulo}: {horarios}")
            else:
                partes.append(f"- {titulo}: sin funciones disponibles (no tiene funciones próximas "
                              "con puestos libres en ese momento)")
    return "\n".join(partes)


def ficha_peliculas(cursor, titulos):
    """Ficha técnica (datos de las tablas, no de los textos) de las películas que nombra la pregunta.

    Sirve para preguntas como "¿quién dirigió Interstellar?" o "¿cuánto dura Titanic?",
    cuyas respuestas están en pelicula/director/actor y no en las sinopsis o críticas.
    """
    # Recibe: el cursor y la lista de títulos. Devuelve: un texto con la ficha (o "" si no hay).
    # SQL:
    # - EXTRACT(YEAR ...): año de estreno.
    # - JOIN clasificacion y director: nombres en vez de ids.
    # - STRING_AGG de géneros (tabla pelicula_genero) y de actores (tabla pelicula_actor).
    # - AVG de la calificación de las reseñas de clientes.
    # - WHERE titulo = ANY(%s): solo las películas que nombró la pregunta.
    cursor.execute("""
        SELECT p.titulo, EXTRACT(YEAR FROM p.fecha_estreno) AS anio, p.duracion_min, p.idioma,
               c.nombre AS clasificacion, d.nombre AS director,
               (SELECT STRING_AGG(g.nombre, ', ' ORDER BY g.nombre)
                FROM pelicula_genero AS pg JOIN genero AS g ON g.id_genero = pg.id_genero
                WHERE pg.id_pelicula = p.id_pelicula) AS generos,
               (SELECT STRING_AGG(a.nombre, ', ' ORDER BY a.nombre)
                FROM pelicula_actor AS pa JOIN actor AS a ON a.id_actor = pa.id_actor
                WHERE pa.id_pelicula = p.id_pelicula) AS reparto,
               (SELECT ROUND(AVG(doc.calificacion), 1) FROM documento AS doc
                WHERE doc.id_pelicula = p.id_pelicula AND doc.tipo = 'resena') AS calificacion
        FROM pelicula AS p
        JOIN clasificacion AS c ON c.id_clasificacion = p.id_clasificacion
        JOIN director      AS d ON d.id_director = p.id_director
        WHERE p.titulo = ANY(%s);
    """, (list(titulos),))
    # Cada fila del resultado se convierte en una línea de texto para el LLM
    lineas = [f"- {t}: estreno {int(anio)}, {duracion} min, idioma {idioma}, clasificación {clasif}, "
              f"dirigida por {director}, géneros: {generos}, reparto: {reparto}, "
              f"calificación promedio de los clientes: {calif or 'sin reseñas'}/5"
              for t, anio, duracion, idioma, clasif, director, generos, reparto, calif in cursor.fetchall()]
    return "FICHA TÉCNICA [F] (datos del cine):\n" + "\n".join(lineas) if lineas else ""


# Frase exacta que el LLM debe decir cuando no tiene la información
NO_SE = "no tengo esa información"


def generar_respuesta(pregunta, contexto, recomendar, esfuerzo="medium"):
    """Le pide al LLM la respuesta final, usando SOLO el contexto."""
    # Recibe: la pregunta, el contexto, si es recomendación y el "esfuerzo" del LLM.
    # Devuelve: el texto de la respuesta. No ejecuta SQL.
    # Instrucciones (prompt de sistema) con las reglas que debe seguir el LLM:
    instrucciones = (
        "Eres el asistente del cine Cinepailas en Colombia. Respondes en español, de forma breve "
        "y amable (máximo 6 oraciones).\n"
        "Reglas:\n"
        "1. Responde usando los fragmentos del CONTEXTO. Cada fragmento dice de qué película es y "
        "si es una Sinopsis, una Crítica o una Reseña de un cliente.\n"
        "2. Si un fragmento toca el tema de la pregunta, aunque sea de otro tipo de fuente, úsalo y "
        "di de dónde viene. Por ejemplo: si preguntan qué dijo la crítica de la música y solo las "
        "reseñas de clientes hablan de la música, responde 'Las críticas no hablan de la música, "
        "pero los clientes dicen que...'.\n"
        "3. No inventes nada que no esté en el contexto. Solo si NINGÚN fragmento tiene relación "
        f"con la pregunta, responde exactamente: '{NO_SE.capitalize()}.'\n"
        "4. Cita el número del fragmento que usas entre corchetes, por ejemplo [2]. Si usas la "
        "FICHA TÉCNICA (director, duración, reparto, año), cítala como [F].\n"
        "5. Si preguntan si pueden ir a ver una película, revisa FUNCIONES DISPONIBLES: si dice "
        "'sin funciones disponibles', responde claramente que por ahora no tiene funciones (esto no necesita cita)."
    )
    # Si el cliente pide recomendación, se agrega una regla más
    if recomendar:
        instrucciones += (
            "\n6. Recomienda SOLO películas que aparezcan con funciones disponibles, y di su próxima "
            "función (día, hora y sala) y cuántos puestos quedan. Nunca recomiendes una película "
            "'sin funciones disponibles'."
        )
    # Se arma la conversación: reglas (system) + contexto y pregunta (user)
    mensajes = [
        {"role": "system", "content": instrucciones},
        {"role": "user", "content": f"CONTEXTO:\n{contexto}\n\nPREGUNTA: {pregunta}"},
    ]
    respuesta = preguntar_llm(mensajes, temperatura=0, esfuerzo=esfuerzo)

    # Segundo intento: si el modelo dijo que no sabe pero SÍ hay fragmentos,
    # le pedimos directamente que resuma lo que dicen sobre el tema.
    if NO_SE in respuesta.lower() and contexto:
        mensajes.append({"role": "assistant", "content": respuesta})
        mensajes.append({"role": "user", "content":
                         "Revisa otra vez los fragmentos: ¿alguno menciona el tema de la pregunta, "
                         "aunque sea una reseña de un cliente? Si es así, responde con lo que dicen "
                         "y cita el número. Si de verdad ninguno lo menciona, repite tu respuesta."})
        respuesta = preguntar_llm(mensajes, temperatura=0, esfuerzo=esfuerzo)

    # Algunos modelos citan con corchetes chinos 【1】; los cambiamos por [1]
    return respuesta.replace("【", "[").replace("】", "]")


# =====================================================
# 5) Guardar la consulta (auditoría y repetición de la búsqueda)
# =====================================================
def guardar_consulta(cursor, pregunta, id_pregunta, tipo_consulta, estrategia, k, respuesta,
                     vector_texto=None, vector_clip=None, chunks=(), imagenes=()):
    """Guarda una ejecución completa en las 4 tablas del asistente y devuelve id_consulta."""
    # Recibe: datos de la ejecución (pregunta, tipo, estrategia, k, respuesta, vectores,
    # chunks o imágenes recuperados). Devuelve: el id_consulta creado.
    # Este es el flujo de auditoría: pregunta -> consulta -> query_embeddings -> resultado.
    # Pregunta: si es del experimento ya existe (trae id_pregunta); si es libre, se crea
    if id_pregunta is None:
        # SQL: INSERT de la pregunta; RETURNING devuelve el id que se generó
        cursor.execute("INSERT INTO pregunta (texto) VALUES (%s) RETURNING id_pregunta;", (pregunta,))
        id_pregunta = cursor.fetchone()[0]

    # Consulta: una ejecución de la pregunta con su estrategia, k y respuesta
    # SQL: INSERT en consulta (FK a pregunta). fecha_hora = hora de Colombia.
    cursor.execute("""
        INSERT INTO consulta (id_pregunta, tipo_consulta, estrategia_chunking, k, respuesta, fecha_hora)
        VALUES (%s, %s, %s, %s, %s, %s)
        RETURNING id_consulta;
    """, (id_pregunta, tipo_consulta, estrategia, k, respuesta, ahora()))
    id_consulta = cursor.fetchone()[0]

    # Vector de la pregunta (para poder repetir la búsqueda después)
    # SQL: INSERT en query_embeddings (relación 1:1 con consulta).
    # ::vector convierte el texto "[...]" al tipo vector de pgvector; si no hay vector va NULL.
    cursor.execute("""
        INSERT INTO query_embeddings (id_consulta, vector_texto, vector_clip)
        VALUES (%s, %s::vector, %s::vector);
    """, (id_consulta,
          vector_a_texto(vector_texto) if vector_texto is not None else None,
          vector_a_texto(vector_clip) if vector_clip is not None else None))

    # Resultados: cada chunk (o imagen) recuperado, en orden, con su similitud
    # SQL: un INSERT en resultado por cada chunk (id_embedding) en su posición del ranking
    for posicion, chunk in enumerate(chunks, start=1):
        cursor.execute("""
            INSERT INTO resultado (id_consulta, id_embedding, posicion, similitud)
            VALUES (%s, %s, %s, %s);
        """, (id_consulta, chunk["id_embedding"], posicion, round(float(chunk["similitud"]), 5)))
    # ... o por cada imagen (id_imagen), en las búsquedas de afiches.
    # El CHECK de resultado exige que venga UNO de los dos (chunk o imagen), no ambos.
    for posicion, imagen in enumerate(imagenes, start=1):
        cursor.execute("""
            INSERT INTO resultado (id_consulta, id_imagen, posicion, similitud)
            VALUES (%s, %s, %s, %s);
        """, (id_consulta, imagen["id_imagen"], posicion, round(float(imagen["similitud"]), 5)))
    return id_consulta


# =====================================================
# 5b) Ruta analítica: preguntas de cifras con SQL (tipo_consulta = 'sql')
# =====================================================
# Cada estadística es la misma consulta con distinto ORDER BY (texto fijo, no lo escribe el LLM)
# clave -> (cómo ordenar en el ORDER BY, título de la tabla que se muestra)
ESTADISTICAS = {
    "mas_vistas": ("boletas_vendidas DESC", "Películas más vistas (boletas vendidas)"),
    "mas_llenas": ("ocupacion_pct DESC", "Películas con menos puestos disponibles (ocupación de sus funciones próximas)"),
    "mejor_calificadas": ("calificacion DESC NULLS LAST", "Películas mejor calificadas por los clientes"),
    "peor_calificadas": ("calificacion ASC NULLS LAST", "Películas peor calificadas por los clientes"),
    "menos_vistas": ("boletas_vendidas ASC", "Películas menos vistas (boletas vendidas)"),
}


def tabla_estadistica(cursor, estadistica, filtros, limite):
    """Ranking de películas con sus cifras de taquilla, ordenado según la estadística pedida."""
    # Recibe: el cursor, qué estadística, los filtros y cuántas filas (limite).
    # Devuelve: lista de películas con boletas, funciones, puestos libres, ocupación y calificación.
    # El ORDER BY sale del diccionario ESTADISTICAS (texto fijo y seguro, no lo escribe el LLM).
    # "momento" se repite 4 veces porque 4 subconsultas comparan con la hora actual
    orden = ESTADISTICAS[estadistica][0]
    momento = ahora()
    condiciones, parametros = [], [momento, momento, momento, momento]
    # Filtro opcional por género (igual que en la cartelera)
    if filtros.get("generos"):
        condiciones.append("""EXISTS (SELECT 1 FROM pelicula_genero AS pg
                                      JOIN genero AS g ON g.id_genero = pg.id_genero
                                      WHERE pg.id_pelicula = p.id_pelicula AND g.nombre = ANY(%s))""")
        parametros.append(filtros["generos"])
    if estadistica == "mas_llenas":
        # Solo tiene sentido para películas que todavía tienen funciones
        condiciones.append("EXISTS (SELECT 1 FROM funcion AS f WHERE f.id_pelicula = p.id_pelicula "
                           "AND f.fecha_hora >= %s)")
        parametros.append(momento)
    # Une las condiciones con AND; el último parámetro es el LIMIT
    where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
    parametros.append(limite)
    # SQL del ranking: una fila por película con 6 cálculos hechos con subconsultas
    # (los comentarios con -- dentro del SQL explican cada una).
    # COALESCE(x, 0): si no hay funciones, pone 0 en vez de NULL.
    # NULLIF(x, 0): evita dividir entre cero al calcular el porcentaje.
    cursor.execute(f"""
        SELECT p.id_pelicula, p.titulo,
               -- total de boletas vendidas de la película (todas sus funciones)
               (SELECT COUNT(*) FROM boleta AS b JOIN funcion AS f ON f.id_funcion = b.id_funcion
                WHERE f.id_pelicula = p.id_pelicula) AS boletas_vendidas,
               -- funciones que todavía no han empezado
               (SELECT COUNT(*) FROM funcion AS f
                WHERE f.id_pelicula = p.id_pelicula AND f.fecha_hora >= %s) AS funciones_proximas,
               -- puestos libres sumando todas sus funciones próximas
               (SELECT COALESCE(SUM((SELECT COUNT(*) FROM asiento AS a WHERE a.id_sala = f.id_sala)
                                  - (SELECT COUNT(*) FROM boleta AS b WHERE b.id_funcion = f.id_funcion)), 0)
                FROM funcion AS f
                WHERE f.id_pelicula = p.id_pelicula AND f.fecha_hora >= %s) AS puestos_libres,
               -- porcentaje de ocupación de sus funciones próximas
               (SELECT ROUND(100.0 * SUM((SELECT COUNT(*) FROM boleta AS b WHERE b.id_funcion = f.id_funcion))
                             / NULLIF(SUM((SELECT COUNT(*) FROM asiento AS a WHERE a.id_sala = f.id_sala)), 0), 1)
                FROM funcion AS f
                WHERE f.id_pelicula = p.id_pelicula AND f.fecha_hora >= %s) AS ocupacion_pct,
               -- funciones próximas que ya están agotadas
               (SELECT COUNT(*) FROM funcion AS f
                WHERE f.id_pelicula = p.id_pelicula AND f.fecha_hora >= %s
                  AND (SELECT COUNT(*) FROM boleta AS b WHERE b.id_funcion = f.id_funcion)
                    = (SELECT COUNT(*) FROM asiento AS a WHERE a.id_sala = f.id_sala)) AS funciones_agotadas,
               (SELECT ROUND(AVG(d.calificacion), 1) FROM documento AS d
                WHERE d.id_pelicula = p.id_pelicula AND d.tipo = 'resena') AS calificacion
        FROM pelicula AS p
        {where}
        ORDER BY {orden}, p.titulo   -- si hay empate, por orden alfabético
        LIMIT %s;
    """, parametros)
    # Se convierte cada fila en diccionario usando los nombres de columna del resultado
    columnas = [c.name for c in cursor.description]
    return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]


def sql_verificacion(id_consulta):
    """SQL para comprobar en Neon (SQL Editor) lo que quedó guardado de una consulta."""
    # Recibe: el id de la consulta. Devuelve: un texto SQL (NO lo ejecuta, solo se muestra).
    # Ese SQL une consulta, pregunta, query_embeddings, resultado y embeddings_texto
    # con LEFT JOIN, para ver todo lo que se guardó de esa consulta.
    return f"""-- Pegar en el SQL Editor de Neon para ver lo que quedó guardado
SELECT c.id_consulta, c.tipo_consulta, c.estrategia_chunking, c.k, c.fecha_hora,
       pr.texto AS pregunta,
       (q.vector_texto IS NOT NULL) AS tiene_vector_texto,
       r.posicion, r.similitud, e.estrategia_chunking AS estrategia_del_chunk,
       LEFT(e.chunk_texto, 80) AS chunk
FROM consulta AS c
JOIN pregunta AS pr ON pr.id_pregunta = c.id_pregunta
LEFT JOIN query_embeddings AS q ON q.id_consulta = c.id_consulta
LEFT JOIN resultado AS r ON r.id_consulta = c.id_consulta
LEFT JOIN embeddings_texto AS e ON e.id_embedding = r.id_embedding
WHERE c.id_consulta = {id_consulta}
ORDER BY r.posicion;"""


def responder_estadistica(cursor, pregunta, id_pregunta, filtros, vector, k, inicio):
    """Responde con una consulta SQL fija y le pide al LLM que la explique en una frase."""
    # Recibe: cursor, pregunta, filtros, vector, k y la hora de inicio.
    # Devuelve: el mismo diccionario que responder(), pero con "tabla" llena.
    # Cuántas filas mostrar: lo que pidió la pregunta ("la más vista" = 1, "las 3 más" = 3);
    # si el LLM no lo dijo, 5 por defecto
    limite = filtros.get("cantidad") or 5
    tabla = tabla_estadistica(cursor, filtros["estadistica"], filtros, limite)
    # Se guarda el SQL exacto para mostrarlo en pantalla
    consultas_sql = [("Ranking de taquilla", texto_sql(cursor))]
    titulo_tabla = ESTADISTICAS[filtros["estadistica"]][1]

    # Empates: si se pidió "la mejor/peor calificada" y otras películas tienen la misma
    # calificación, se le avisa al LLM para que no diga que es la única.
    nota_empate = ""
    if filtros["estadistica"] in ("mejor_calificadas", "peor_calificadas") and tabla and tabla[-1]["calificacion"]:
        # SQL de empates: cuenta cuántas películas tienen el mismo promedio de reseñas.
        # GROUP BY película + HAVING (filtro sobre el promedio ya calculado).
        cursor.execute("""
            SELECT COUNT(*) FROM (
                SELECT d.id_pelicula FROM documento AS d WHERE d.tipo = 'resena'
                GROUP BY d.id_pelicula HAVING ROUND(AVG(d.calificacion), 1) = %s) AS empatadas;
        """, (tabla[-1]["calificacion"],))
        otras = cursor.fetchone()[0] - sum(1 for f in tabla if f["calificacion"] == tabla[-1]["calificacion"])
        if otras > 0:
            nota_empate = (f"\nNOTA: otras {otras} películas tienen la misma calificación "
                           f"({tabla[-1]['calificacion']}); dilo en la respuesta.")

    # Cada fila de la tabla se pasa a una línea de texto para el LLM
    lineas = [f"{i}. {f['titulo']}: {f['boletas_vendidas']} boletas vendidas, "
              f"{f['funciones_proximas']} funciones próximas ({f['funciones_agotadas']} agotadas), "
              f"{f['puestos_libres']} puestos libres, ocupación {f['ocupacion_pct'] or 0}%, "
              f"calificación {f['calificacion'] or '-'}" for i, f in enumerate(tabla, start=1)]
    # Se le pide al LLM que explique la tabla en máximo 4 oraciones
    mensajes = [
        {"role": "system", "content": "Eres el asistente del cine Cinepailas. Respondes en español, en máximo "
                                      "4 oraciones, usando una tabla de datos de taquilla. Usa SOLO los números de "
                                      "la tabla y nombra SIEMPRE cada película por su TÍTULO (nunca 'la película 1'). "
                                      "NO dibujes tablas: la app ya muestra la tabla debajo."},
        {"role": "user", "content": f"TABLA: {titulo_tabla}\n" + "\n".join(lineas) + nota_empate
                                    + f"\n\nPREGUNTA: {pregunta}"},
    ]
    respuesta = preguntar_llm(mensajes, temperatura=0, esfuerzo="medium")
    # Si aun así dibujó una tabla en Markdown (líneas que empiezan con "|"), se quita
    respuesta = "\n".join(linea for linea in respuesta.splitlines() if not linea.strip().startswith("|")).strip()
    # Seguro: si el LLM no nombró ninguna película, se pone una frase armada con los datos
    if tabla and not any(f["titulo"].lower() in respuesta.lower() for f in tabla):
        respuesta = ("Según la tabla: " + "; ".join(f"{f['titulo']} ({f['boletas_vendidas']} boletas, "
                     f"calificación {f['calificacion'] or '-'})" for f in tabla) + ". " + respuesta)

    # SQL: los afiches (tabla imagen) de las películas del ranking
    cursor.execute("""
        SELECT p.id_pelicula, p.titulo, i.url_imagen
        FROM pelicula AS p JOIN imagen AS i ON i.id_pelicula = p.id_pelicula
        WHERE p.id_pelicula = ANY(%s);
    """, ([f["id_pelicula"] for f in tabla],))
    # Diccionario id -> afiche, y luego la lista en el mismo orden del ranking
    por_id = {fila[0]: {"id_pelicula": fila[0], "titulo": fila[1], "url_imagen": fila[2]} for fila in cursor.fetchall()}
    afiches = [por_id[f["id_pelicula"]] for f in tabla if f["id_pelicula"] in por_id]

    # Tiempo total en milisegundos
    tiempo_ms = int((time.time() - inicio) * 1000)
    # Se guarda como consulta 'sql' (sin estrategia de chunking: no se buscó en los textos)
    id_consulta = guardar_consulta(cursor, pregunta, id_pregunta, "sql", None, limite, respuesta,
                                   vector_texto=vector)
    consultas_sql.append(("Lo que quedó guardado (consulta)", sql_verificacion(id_consulta)))
    return {"id_consulta": id_consulta, "respuesta": respuesta, "chunks": [], "filtros": filtros,
            "funciones": None, "afiches": afiches, "contexto": "", "tiempo_ms": tiempo_ms,
            "tabla": tabla, "titulo_tabla": titulo_tabla, "consultas_sql": consultas_sql}


# =====================================================
# 6) Todo junto: pregunta -> respuesta (chat y experimento)
# =====================================================
def responder(pregunta, estrategia="semantic", k=5, filtros=None, id_pregunta=None,
              con_ficha=True, esfuerzo="medium"):
    """Hace el RAG completo y devuelve un diccionario con todo lo necesario para mostrarlo.

    filtros: si es None, se sacan automáticamente de la pregunta con el LLM.
    id_pregunta: se pasa en el experimento (la pregunta ya existe con su ground_truth).
    con_ficha: agrega la ficha técnica y las funciones de las películas nombradas.
               El experimento la apaga, para que la respuesta salga SOLO de los chunks
               (RAGAS mide la fidelidad contra los chunks recuperados).
    esfuerzo: cuánto "piensa" el LLM; el experimento usa "low" para gastar menos cupo de Groq.
    """
    # Se toma la hora de inicio para medir el tiempo de respuesta
    inicio = time.time()
    with conectar() as conexion, conexion.cursor() as cursor:
        # a) Filtros
        if filtros is None:
            # SQL: lista de géneros y de títulos, para que el LLM solo use nombres que existen
            cursor.execute("SELECT g.nombre FROM genero AS g ORDER BY g.nombre;")
            generos = [fila[0] for fila in cursor.fetchall()]
            cursor.execute("SELECT p.titulo FROM pelicula AS p ORDER BY p.titulo;")
            titulos = [fila[0] for fila in cursor.fetchall()]
            filtros = extraer_filtros(pregunta, generos, titulos)

        # b) Vector de la pregunta con el MISMO modelo de los chunks
        # normalize_embeddings=True: el vector queda de largo 1 (necesario para el coseno)
        vector = modelo_texto().encode(pregunta, normalize_embeddings=True)

        # Ruta analítica: preguntas de cifras (más vistas, más llenas...) se responden con SQL,
        # porque esos datos están en boleta/funcion/sala, no en los textos.
        if filtros.get("estadistica"):
            return responder_estadistica(cursor, pregunta, id_pregunta, filtros, vector, k, inicio)

        # c) Búsqueda híbrida
        chunks = buscar_chunks(cursor, vector, estrategia, k, filtros)
        consultas_sql = [("Búsqueda híbrida (vector + filtros)", texto_sql(cursor))]

        # d) RF-08: funciones con asientos libres de las películas encontradas
        # dict.fromkeys quita repetidos y mantiene el orden del ranking
        ids_peliculas = list(dict.fromkeys(c["id_pelicula"] for c in chunks))   # sin repetir, en orden
        funciones = funciones_disponibles(cursor, ids_peliculas, filtros) if filtros["solo_disponibles"] else None
        if funciones is not None and ids_peliculas:
            consultas_sql.append(("RF-08: funciones con asientos libres", texto_sql(cursor)))

        # Si la pregunta nombra películas, se agrega su ficha técnica (director, duración, reparto...)
        ficha = ficha_peliculas(cursor, filtros["peliculas"]) if con_ficha and filtros.get("peliculas") else ""
        if ficha:
            consultas_sql.append(("Ficha técnica de las películas nombradas", texto_sql(cursor)))

        # Si nombró películas pero no pidió recomendación (por ejemplo "¿puedo ver El padrino?"),
        # igual se le pasan al LLM sus funciones disponibles, para que pueda decir si hay o no.
        funciones_contexto = funciones
        if con_ficha and funciones is None and filtros.get("peliculas") and ids_peliculas:
            funciones_contexto = funciones_disponibles(cursor, ids_peliculas, filtros)
            consultas_sql.append(("Funciones disponibles de las películas nombradas", texto_sql(cursor)))

        # e) Respuesta del LLM
        if chunks:
            contexto = armar_contexto(chunks, funciones_contexto) + ("\n\n" + ficha if ficha else "")
            respuesta = generar_respuesta(pregunta, contexto, filtros["solo_disponibles"], esfuerzo)
        elif filtros.get("peliculas"):
            # Nombró una película pero no tiene funciones con puestos libres (RF-08)
            contexto = ficha
            respuesta = (f"Lo siento: {', '.join(filtros['peliculas'])} no tiene funciones con puestos "
                         "libres para ese momento, así que no la puedo recomendar para ir a verla. "
                         "Puedes revisar su ficha en la página Detalle de película.")
        else:
            contexto = ""
            respuesta = ("No encontré películas con funciones disponibles que cumplan lo que pides. "
                         "Prueba con otro día u horario.")

        # f) Afiches recomendados (películas encontradas; si es recomendación, solo las disponibles).
        #    Si el asistente dijo que no sabe, no se muestran afiches (sería contradictorio).
        # Ids de películas para los afiches: si hay recomendación, solo las que tienen funciones
        ids_afiches = [i for i in ids_peliculas if funciones is None or funciones.get(i)]
        if NO_SE in respuesta.lower():
            ids_afiches = []
        afiches = []
        if ids_afiches:
            # SQL: el afiche de cada película (JOIN imagen) entre los ids elegidos
            cursor.execute("""
                SELECT p.id_pelicula, p.titulo, i.url_imagen
                FROM pelicula AS p
                JOIN imagen AS i ON i.id_pelicula = p.id_pelicula
                WHERE p.id_pelicula = ANY(%s);
            """, (ids_afiches,))
            por_id = {fila[0]: {"id_pelicula": fila[0], "titulo": fila[1], "url_imagen": fila[2]}
                      for fila in cursor.fetchall()}
            afiches = [por_id[i] for i in ids_afiches if i in por_id]
            # Los afiches deben coincidir con lo que dice el texto: si la respuesta nombra
            # algunas de estas películas, solo se muestran esas
            nombradas = [a for a in afiches if a["titulo"].lower() in respuesta.lower()]
            if nombradas:
                afiches = nombradas
            # Y nunca más de las que pidió la pregunta ("la más..." = 1)
            if filtros.get("cantidad"):
                afiches = afiches[:filtros["cantidad"]]

        tiempo_ms = int((time.time() - inicio) * 1000)

        # g) Guardar todo
        id_consulta = guardar_consulta(cursor, pregunta, id_pregunta, "rag", estrategia, k, respuesta,
                                       vector_texto=vector, chunks=chunks)
        consultas_sql.append(("Lo que quedó guardado (consulta + resultados)", sql_verificacion(id_consulta)))

    # Se devuelve todo lo que la página del asistente necesita mostrar
    return {"id_consulta": id_consulta, "respuesta": respuesta, "chunks": chunks, "filtros": filtros,
            "funciones": funciones, "afiches": afiches, "contexto": contexto, "tiempo_ms": tiempo_ms,
            "tabla": None, "consultas_sql": consultas_sql}


# =====================================================
# 7) Buscar afiches con una descripción en texto (RF-03)
# =====================================================
def buscar_afiches(descripcion, k=6):
    """Convierte la descripción en vector de CLIP y busca los afiches más parecidos."""
    # Recibe: una descripción en texto y k. Devuelve: lista de afiches con su similitud.
    # 1) El lector de TEXTO de CLIP convierte la frase en un vector de 512 números
    vector = modelo_clip_texto().encode(descripcion, normalize_embeddings=True)
    vector_sql = vector_a_texto(vector)
    # 2) SQL: compara el vector con los vectores de los afiches (embeddings_imagen).
    #    <=> = distancia coseno; 1 - distancia = similitud. JOIN imagen y pelicula para el título y URL.
    #    ORDER BY distancia + LIMIT k = los k afiches más parecidos.
    with conectar() as conexion, conexion.cursor() as cursor:
        cursor.execute("""
            SELECT i.id_imagen, p.id_pelicula, p.titulo, i.url_imagen,
                   1 - (ei.vector_embedding <=> %s::vector) AS similitud
            FROM embeddings_imagen AS ei
            JOIN imagen   AS i ON i.id_imagen = ei.id_imagen
            JOIN pelicula AS p ON p.id_pelicula = i.id_pelicula
            ORDER BY ei.vector_embedding <=> %s::vector
            LIMIT %s;
        """, (vector_sql, vector_sql, k))
        registrar_sql("Búsqueda de afiches con CLIP (texto -> imagen)", cursor)
        # 3) Cada fila se pasa a diccionario
        columnas = ["id_imagen", "id_pelicula", "titulo", "url_imagen", "similitud"]
        imagenes = [dict(zip(columnas, fila)) for fila in cursor.fetchall()]

        # Se guarda como consulta 'vectorial' (sin estrategia de chunking: no hay texto que cortar)
        guardar_consulta(cursor, descripcion, None, "vectorial", None, k, None,
                         vector_clip=vector, imagenes=imagenes)
    return imagenes


# =====================================================
# 7b) Buscar afiches parecidos a una IMAGEN subida (imagen -> imagen)
# =====================================================
def vector_de_imagen(imagen):
    """Convierte una imagen (PIL) en el vector de 512 números de CLIP, normalizado.

    Es el MISMO modelo (clip-ViT-B-32) con el que se guardaron los 40 afiches en
    embeddings_imagen, así que la imagen subida y los afiches quedan comparables."""
    # Recibe: una imagen de PIL. Devuelve: un vector numpy de 512 números.
    # convert("RGB") asegura 3 canales de color (por si es PNG con transparencia)
    return modelo_clip().encode([imagen.convert("RGB")], normalize_embeddings=True)[0]


def buscar_afiches_por_imagen(imagen, nombre_archivo="imagen subida", k=6):
    """Busca en embeddings_imagen los afiches más parecidos a la imagen subida.

    Igual que buscar_afiches, pero el vector sale de los píxeles de una imagen
    y no de una frase: se compara imagen contra imagen con el operador <=>."""
    # Recibe: la imagen subida, su nombre y k. Devuelve: lista de afiches con similitud.
    vector = vector_de_imagen(imagen)
    vector_sql = vector_a_texto(vector)
    with conectar() as conexion, conexion.cursor() as cursor:
        # SQL: el mismo de buscar_afiches; solo cambia de dónde sale el vector
        cursor.execute("""
            SELECT i.id_imagen, p.id_pelicula, p.titulo, i.url_imagen,
                   1 - (ei.vector_embedding <=> %s::vector) AS similitud
            FROM embeddings_imagen AS ei
            JOIN imagen   AS i ON i.id_imagen = ei.id_imagen
            JOIN pelicula AS p ON p.id_pelicula = i.id_pelicula
            ORDER BY ei.vector_embedding <=> %s::vector
            LIMIT %s;
        """, (vector_sql, vector_sql, k))
        registrar_sql("Búsqueda de afiches parecidos con CLIP (imagen -> imagen)", cursor)
        columnas = ["id_imagen", "id_pelicula", "titulo", "url_imagen", "similitud"]
        imagenes = [dict(zip(columnas, fila)) for fila in cursor.fetchall()]

        # Se guarda igual que las demás: consulta 'vectorial' + vector_clip (ahora de la imagen)
        # + los afiches devueltos en resultado. El texto de la pregunta dice qué se subió.
        guardar_consulta(cursor, f"[imagen -> imagen] {nombre_archivo}", None, "vectorial", None, k, None,
                         vector_clip=vector, imagenes=imagenes)
    return imagenes


# =====================================================
# 7c) Buscar TEXTOS parecidos a una imagen subida (imagen -> texto)
# =====================================================
# Idea: CLIP pone imágenes y textos en el mismo espacio de 512 números.
# Se toman los chunks de las SINOPSIS (estrategia sentence-aware, 3 oraciones),
# se les antepone el título ("Película Toy Story: ...") y se pasan por el lector
# de texto de CLIP. Luego se comparan con el vector de la imagen subida.
#
# ¿Por qué no se guardan en la base? embeddings_texto tiene vectores de 384 (MiniLM)
# y no se cambia el esquema; son pocos textos (~40 sinopsis), así que se calculan
# en memoria la primera vez y se reutilizan (_VECTORES_CLIP_SINOPSIS).
# El resultado SÍ queda en la base: cada chunk devuelto se guarda en resultado
# con su id_embedding, como en el RAG.
ESTRATEGIA_IMAGEN_TEXTO = "sentence-aware"
_VECTORES_CLIP_SINOPSIS = {}   # id_embedding -> vector CLIP de 512 (caché en memoria)


def chunks_de_sinopsis(cursor):
    """Trae los chunks de las sinopsis (sentence-aware) con el título de su película."""
    # Recibe: el cursor. Devuelve: lista de chunks de sinopsis con título y afiche.
    # SQL: embeddings_texto -> documento -> pelicula (+ LEFT JOIN imagen para el afiche),
    # solo documentos tipo 'sinopsis' y la estrategia sentence-aware.
    cursor.execute("""
        SELECT et.id_embedding, p.id_pelicula, p.titulo, i.url_imagen, et.chunk_texto
        FROM embeddings_texto AS et
        JOIN documento AS d ON d.id_documento = et.id_documento
        JOIN pelicula  AS p ON p.id_pelicula = d.id_pelicula
        LEFT JOIN imagen AS i ON i.id_pelicula = p.id_pelicula
        WHERE d.tipo = 'sinopsis' AND et.estrategia_chunking = %s
        ORDER BY et.id_embedding;
    """, (ESTRATEGIA_IMAGEN_TEXTO,))
    registrar_sql("Chunks de sinopsis que se comparan con la imagen (imagen -> texto)", cursor)
    columnas = ["id_embedding", "id_pelicula", "titulo", "url_imagen", "chunk_texto"]
    return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]


def buscar_textos_por_imagen(imagen, nombre_archivo="imagen subida", k=5):
    """Devuelve las k películas cuya sinopsis está más cerca de la imagen (una por película)."""
    # Recibe: la imagen subida, su nombre y k. Devuelve: los k mejores chunks (uno por película).
    import numpy as np   # viene con sentence-transformers

    # 1) Vector CLIP de la imagen
    vector = vector_de_imagen(imagen)
    with conectar() as conexion, conexion.cursor() as cursor:
        # 2) Chunks de sinopsis desde la BD
        chunks = chunks_de_sinopsis(cursor)

        # Vectores CLIP de los chunks que aún no están en la caché
        faltan = [c for c in chunks if c["id_embedding"] not in _VECTORES_CLIP_SINOPSIS]
        if faltan:
            textos = [f"Película {c['titulo']}: {c['chunk_texto']}" for c in faltan]
            vectores = modelo_clip_texto().encode(textos, normalize_embeddings=True, batch_size=16)
            for c, v in zip(faltan, vectores):
                _VECTORES_CLIP_SINOPSIS[c["id_embedding"]] = v

        # Similitud coseno = producto punto, porque todos los vectores están normalizados
        # (es lo mismo que calcula 1 - (a <=> b) en pgvector)
        for c in chunks:
            c["similitud"] = float(np.dot(vector, _VECTORES_CLIP_SINOPSIS[c["id_embedding"]]))

        # De mayor a menor similitud, y solo el mejor chunk de cada película
        mejores, vistas = [], set()
        for c in sorted(chunks, key=lambda c: c["similitud"], reverse=True):
            if c["id_pelicula"] not in vistas:
                vistas.add(c["id_pelicula"])
                mejores.append(c)
            if len(mejores) == k:
                break

        # Se guarda: consulta 'vectorial' con la estrategia de los chunks, el vector de la
        # imagen en vector_clip, y cada chunk devuelto en resultado (id_embedding + similitud)
        guardar_consulta(cursor, f"[imagen -> texto] {nombre_archivo}", None, "vectorial",
                         ESTRATEGIA_IMAGEN_TEXTO, k, None, vector_clip=vector, chunks=mejores)
    return mejores


# =====================================================
# 8) Reseña nueva de un cliente (queda buscable de inmediato)
# =====================================================
def guardar_resena(id_pelicula, id_usuario, calificacion, texto):
    """Guarda la reseña en documento y crea sus chunks con las 3 estrategias.

    Así el asistente puede usarla en la siguiente pregunta, igual que las reseñas cargadas.
    Todo va en una sola transacción: si algo falla, no queda nada a medias.
    """
    from chunking import ESTRATEGIAS, hacer_chunks   # se importa aquí para no cargar NLTK al inicio

    # Recibe: película, cliente, estrellas (1-5) y texto. Devuelve: (id_documento, cantidad de chunks).
    with conectar() as conexion, conexion.cursor() as cursor:
        # El CHECK de documento exige usuario y calificación (1 a 5) cuando tipo = 'resena'
        # SQL 1: INSERT en documento con tipo 'resena'; RETURNING da el id nuevo
        cursor.execute("""
            INSERT INTO documento (id_pelicula, id_usuario, tipo, texto, calificacion, fuente, fecha)
            VALUES (%s, %s, 'resena', %s, %s, 'Cliente Cinepailas', %s)
            RETURNING id_documento;
        """, (id_pelicula, id_usuario, texto, calificacion, ahora().date()))
        registrar_sql("Guardar reseña (INSERT documento)", cursor)
        id_documento = cursor.fetchone()[0]

        # SQL 2: por cada estrategia (fixed-size, sentence-aware, semantic) se corta el texto,
        # se calcula el vector de cada pedazo y se hace un INSERT en embeddings_texto.
        total_chunks = 0
        for estrategia in ESTRATEGIAS:
            chunks = [c for c in hacer_chunks(texto, estrategia) if c.strip()]
            vectores = modelo_texto().encode(chunks, normalize_embeddings=True)
            for chunk_id, (chunk, vector) in enumerate(zip(chunks, vectores)):
                cursor.execute("""
                    INSERT INTO embeddings_texto
                        (id_documento, chunk_id, estrategia_chunking, chunk_texto, vector_embedding)
                    VALUES (%s, %s, %s, %s, %s::vector);
                """, (id_documento, chunk_id, estrategia, chunk, vector_a_texto(vector)))
                total_chunks += 1
        registrar_sql("Guardar chunks de la reseña (INSERT embeddings_texto, último)", cursor)
    return id_documento, total_chunks
