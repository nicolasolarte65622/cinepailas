# =====================================================
# Cinepailas - db.py
# Aquí está todo lo relacionado con la conexión a la base de datos (Neon).
# Los demás archivos importan estas funciones en vez de repetir el código.
# =====================================================
# --- Librerías que usa este archivo ---
# os: para leer variables de entorno (DATABASE_URL)
# re: expresiones regulares (para recortar vectores largos al mostrar el SQL)
# sys: para saber el nombre de la función que pidió una consulta
# threading: para que cada usuario tenga su propia lista de SQL ejecutado
# datetime/ZoneInfo: para calcular la fecha y hora de Colombia
import os
import re
import sys
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

# psycopg2: el "conector" que deja a Python hablar con PostgreSQL
# load_dotenv: lee el archivo .env con las claves
import psycopg2
from dotenv import load_dotenv

# Lee el archivo .env (si existe) y carga sus variables.
# Dentro de Docker no hace falta, porque docker-compose ya las pasa,
# pero así el código también funciona si alguien lo corre sin Docker.
load_dotenv()

# Las funciones del cine se guardan en hora de Colombia
ZONA_HORARIA = ZoneInfo("America/Bogota")


def conectar():
    """Abre y devuelve una conexión nueva a la base de datos de Neon.

    La dirección (usuario, clave, servidor y base) está en DATABASE_URL, en el .env.
    """
    # Recibe: nada. Devuelve: un objeto conexión de psycopg2 abierto.
    # 1) Se lee la dirección de la base de datos desde las variables de entorno
    url = os.getenv("DATABASE_URL")
    # 2) Si no existe, se detiene el programa con un mensaje claro
    if not url:
        raise RuntimeError("Falta DATABASE_URL en el archivo .env")
    # keepalives: cada 30 s se manda una "señal de vida" para que Neon
    # no cierre la conexión mientras el programa está ocupado calculando
    return psycopg2.connect(url, keepalives=1, keepalives_idle=30,
                            keepalives_interval=10, keepalives_count=5)


def ahora():
    """Fecha y hora actual de Colombia (sin zona horaria, igual que la columna TIMESTAMP).

    Neon trabaja en hora UTC; por eso calculamos la hora local en Python
    y se la pasamos a las consultas en vez de usar NOW().
    """
    # Se toma la hora de Bogotá y se le quita la zona y los microsegundos
    return datetime.now(ZONA_HORARIA).replace(tzinfo=None, microsecond=0)


def contar_filas(cursor, tabla):
    """Devuelve cuántas filas tiene una tabla (sirve para saber si ya se cargó)."""
    # Recibe: un cursor abierto y el nombre de la tabla. Devuelve: un número entero.
    # SQL: SELECT COUNT(*) cuenta todas las filas de la tabla.
    cursor.execute(f"SELECT COUNT(*) FROM {tabla};")
    # fetchone() trae la única fila del resultado; [0] es su primera (y única) columna
    return cursor.fetchone()[0]


# Nombres en español para mostrar fechas (Docker no trae el idioma español instalado)
DIAS_SEMANA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def formato_fecha_hora(fecha_hora):
    """Ejemplo: datetime(2026, 12, 9, 19, 30) -> 'miércoles 09/12, 7:30 p. m.'"""
    # Recibe: un datetime. Devuelve: un texto bonito para mostrar en pantalla.
    # Pasa la hora de 24 h a 12 h (las 0 se muestran como 12)
    hora12 = fecha_hora.hour % 12 or 12
    # Antes de las 12 es "a. m.", desde las 12 es "p. m."
    sufijo = "a. m." if fecha_hora.hour < 12 else "p. m."
    # weekday() da 0 = lunes ... 6 = domingo, y con eso se busca el nombre del día
    return f"{DIAS_SEMANA[fecha_hora.weekday()]} {fecha_hora:%d/%m}, {hora12}:{fecha_hora:%M} {sufijo}"


# =====================================================
# Registro del SQL ejecutado (para mostrarlo en pantalla en la sustentación)
# Cada vez que se abre una página se empieza una lista vacía, y cada consulta
# que se ejecuta se agrega a la lista con sus parámetros ya puestos.
# threading.local: cada usuario de Streamlit corre en su propio hilo,
# así cada uno tiene su propia lista y no se mezclan.
# =====================================================
_registro = threading.local()


def empezar_registro_sql():
    """Vacía la lista de consultas (se llama al empezar a dibujar cada página)."""
    _registro.consultas = []


def texto_sql(cursor):
    """El SQL EXACTO que el cursor acaba de mandar a PostgreSQL, con los parámetros puestos.

    psycopg2 lo guarda en cursor.query. Los vectores (384 o 512 números) se recortan
    para que se pueda leer en pantalla.
    """
    # cursor.query trae el SQL en bytes; se pasa a texto normal
    texto = cursor.query.decode("utf-8") if cursor.query else ""
    # La expresión regular busca listas de muchos números (vectores) y deja solo los 2 primeros
    return re.sub(r"'\[([-0-9.e]+),([-0-9.e]+),[-0-9.e,]{100,}\]'",
                  r"'[\1, \2, ... (vector recortado)]'", texto).strip()


def registrar_sql(nombre, cursor):
    """Agrega a la lista el último SQL que ejecutó el cursor."""
    # Solo se guarda si ya se llamó a empezar_registro_sql() (si existe la lista)
    if hasattr(_registro, "consultas"):
        _registro.consultas.append((nombre, texto_sql(cursor)))


def sql_registradas():
    """Devuelve la lista [(nombre, sql), ...] de lo que se ejecutó en esta página."""
    return getattr(_registro, "consultas", [])


# =====================================================
# Consultas SQL que usa la interfaz (páginas de Streamlit)
# Cada función abre una conexión, ejecuta su SQL y devuelve los datos.
# =====================================================
def consultar(sql, parametros=()):
    """Ejecuta un SELECT y devuelve una lista de diccionarios (una fila = un diccionario)."""
    # Recibe: el texto SQL y sus parámetros. Devuelve: lista de diccionarios.
    # "with" abre la conexión y el cursor y los cierra solos al terminar.
    with conectar() as conexion, conexion.cursor() as cursor:
        # Ejecuta el SQL. Los %s se reemplazan por los parámetros de forma segura
        # (psycopg2 los escapa, así se evita la inyección SQL)
        cursor.execute(sql, parametros)
        # Se guarda el SQL con el nombre de la función que lo pidió (por ejemplo "cartelera")
        registrar_sql(sys._getframe(1).f_code.co_name, cursor)
        # cursor.description tiene el nombre de cada columna del resultado
        columnas = [c.name for c in cursor.description]
        # zip une cada nombre de columna con su valor -> {"titulo": "...", "idioma": "..."}
        return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]


def opciones_filtros():
    """Listas para los filtros de la cartelera: géneros, clasificaciones e idiomas."""
    # Recibe: nada. Devuelve: 3 listas (géneros, clasificaciones, idiomas).
    # SQL 1: todos los nombres de la tabla genero ordenados alfabéticamente
    generos = [f["nombre"] for f in consultar("SELECT g.nombre FROM genero AS g ORDER BY g.nombre;")]
    # SQL 2: nombre y edad mínima de cada clasificación, de menor a mayor edad
    clasificaciones = consultar("""
        SELECT c.nombre, c.edad_minima FROM clasificacion AS c ORDER BY c.edad_minima;
    """)
    # SQL 3: idiomas distintos (DISTINCT quita repetidos) de las películas
    idiomas = [f["idioma"] for f in consultar("SELECT DISTINCT p.idioma FROM pelicula AS p ORDER BY p.idioma;")]
    return generos, clasificaciones, idiomas


def cartelera(generos=(), clasificacion=None, idioma=None, estreno_desde=None, estreno_hasta=None,
              dia_funcion=None):
    """RF-01 (y filtros extra): películas con sus datos, géneros y número de funciones próximas.

    dia_funcion: si se da una fecha, solo salen películas con función ese día.
    """
    # Recibe: los filtros que eligió el usuario (todos opcionales).
    # Devuelve: lista de películas (diccionarios) que cumplen los filtros.
    # Se arma el WHERE poco a poco: cada filtro usado agrega una condición y un parámetro.
    # El primer parámetro es la hora actual (se usa abajo para contar funciones próximas).
    condiciones, parametros = [], [ahora()]
    # Filtro por género: EXISTS es verdadero si la película tiene al menos un género
    # de la lista. pelicula_genero es la tabla puente de la relación N:M película-género.
    # "= ANY(%s)" compara contra cada elemento de la lista.
    if generos:
        condiciones.append("""EXISTS (SELECT 1 FROM pelicula_genero AS pg2
                                      JOIN genero AS g2 ON g2.id_genero = pg2.id_genero
                                      WHERE pg2.id_pelicula = p.id_pelicula AND g2.nombre = ANY(%s))""")
        parametros.append(list(generos))
    # Filtro por clasificación (por ejemplo "+12")
    if clasificacion:
        condiciones.append("c.nombre = %s")
        parametros.append(clasificacion)
    # Filtro por idioma original
    if idioma:
        condiciones.append("p.idioma = %s")
        parametros.append(idioma)
    # Filtro por rango de fecha de estreno (desde / hasta)
    if estreno_desde:
        condiciones.append("p.fecha_estreno >= %s")
        parametros.append(estreno_desde)
    if estreno_hasta:
        condiciones.append("p.fecha_estreno <= %s")
        parametros.append(estreno_hasta)
    # Filtro por día: solo películas con alguna función ese día.
    # CAST(... AS DATE) quita la hora y deja solo la fecha para compararla.
    if dia_funcion:
        condiciones.append("""EXISTS (SELECT 1 FROM funcion AS f2
                                      WHERE f2.id_pelicula = p.id_pelicula
                                        AND CAST(f2.fecha_hora AS DATE) = %s)""")
        parametros.append(dia_funcion)

    # Si hay condiciones se unen con AND; si no, no hay WHERE y salen todas
    where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
    # SQL principal de la cartelera:
    # - SELECT: datos de la película + nombre de la clasificación + URL del afiche.
    # - Subconsulta 1: STRING_AGG junta los géneros en un solo texto "Acción, Drama".
    # - Subconsulta 2: COUNT(*) de funciones desde ahora en adelante.
    # - JOIN clasificacion: toda película tiene clasificación (FK obligatoria).
    # - LEFT JOIN imagen: la película sale aunque no tenga afiche (queda NULL).
    # - {where}: los filtros armados arriba.
    # - ORDER BY fecha_estreno DESC: primero las más nuevas.
    return consultar(f"""
        SELECT p.id_pelicula, p.titulo, p.idioma, p.fecha_estreno, p.duracion_min,
               c.nombre AS clasificacion, i.url_imagen,
               (SELECT STRING_AGG(g.nombre, ', ' ORDER BY g.nombre)
                FROM pelicula_genero AS pg JOIN genero AS g ON g.id_genero = pg.id_genero
                WHERE pg.id_pelicula = p.id_pelicula) AS generos,
               (SELECT COUNT(*) FROM funcion AS f
                WHERE f.id_pelicula = p.id_pelicula AND f.fecha_hora >= %s) AS funciones_proximas
        FROM pelicula AS p
        JOIN clasificacion AS c ON c.id_clasificacion = p.id_clasificacion
        LEFT JOIN imagen   AS i ON i.id_pelicula = p.id_pelicula
        {where}
        ORDER BY p.fecha_estreno DESC;
    """, parametros)


def lista_peliculas():
    """Títulos e ids de todas las películas (para los selectores)."""
    # SQL: id y título de todas las películas, en orden alfabético
    return consultar("SELECT p.id_pelicula, p.titulo FROM pelicula AS p ORDER BY p.titulo;")


def detalle_pelicula(id_pelicula):
    """Datos completos de una película: director, clasificación, géneros, reparto y calificación."""
    # Recibe: el id de la película. Devuelve: un diccionario con sus datos (o None).
    # SQL:
    # - JOIN clasificacion y JOIN director: traen el nombre en vez del id (llaves foráneas).
    # - LEFT JOIN imagen: el afiche, si existe.
    # - Subconsulta STRING_AGG: los géneros en un solo texto.
    # - Subconsulta AVG: promedio de calificación SOLO de las reseñas de clientes
    #   (tipo = 'resena'), redondeado a 1 decimal.
    # - WHERE p.id_pelicula = %s: solo la película pedida.
    filas = consultar("""
        SELECT p.id_pelicula, p.titulo, p.idioma, p.fecha_estreno, p.duracion_min,
               c.nombre AS clasificacion, c.edad_minima,
               dir.nombre AS director, dir.nacionalidad AS nacionalidad_director,
               i.url_imagen,
               (SELECT STRING_AGG(g.nombre, ', ' ORDER BY g.nombre)
                FROM pelicula_genero AS pg JOIN genero AS g ON g.id_genero = pg.id_genero
                WHERE pg.id_pelicula = p.id_pelicula) AS generos,
               (SELECT ROUND(AVG(d.calificacion), 1) FROM documento AS d
                WHERE d.id_pelicula = p.id_pelicula AND d.tipo = 'resena') AS calificacion_promedio
        FROM pelicula AS p
        JOIN clasificacion AS c   ON c.id_clasificacion = p.id_clasificacion
        JOIN director      AS dir ON dir.id_director = p.id_director
        LEFT JOIN imagen   AS i   ON i.id_pelicula = p.id_pelicula
        WHERE p.id_pelicula = %s;
    """, (id_pelicula,))
    # Como el id es único, hay 0 o 1 fila; se devuelve la fila o None
    return filas[0] if filas else None


def reparto(id_pelicula):
    """Actores de una película."""
    # Recibe: el id de la película. Devuelve: lista de actores (nombre y nacionalidad).
    # SQL: pelicula_actor es la tabla puente N:M; con JOIN actor se saca el nombre.
    return consultar("""
        SELECT a.nombre, a.nacionalidad
        FROM pelicula_actor AS pa
        JOIN actor AS a ON a.id_actor = pa.id_actor
        WHERE pa.id_pelicula = %s
        ORDER BY a.nombre;
    """, (id_pelicula,))


def documentos(id_pelicula, tipo):
    """Sinopsis, reseñas o críticas de una película (las reseñas traen el nombre del cliente)."""
    # Recibe: id de la película y tipo ('sinopsis', 'resena' o 'critica').
    # Devuelve: lista de textos con calificación, fuente, fecha y autor.
    # SQL: LEFT JOIN usuario porque solo las reseñas tienen cliente;
    # las sinopsis y críticas tienen id_usuario NULL y aun así deben salir.
    # ORDER BY fecha DESC: primero las más recientes.
    return consultar("""
        SELECT d.texto, d.calificacion, d.fuente, d.fecha, u.nombre AS autor
        FROM documento AS d
        LEFT JOIN usuario AS u ON u.id_usuario = d.id_usuario
        WHERE d.id_pelicula = %s AND d.tipo = %s
        ORDER BY d.fecha DESC;
    """, (id_pelicula, tipo))


def funciones_proximas(id_pelicula):
    """RF-07: funciones futuras de una película con sus asientos libres."""
    # Recibe: el id de la película. Devuelve: lista de funciones futuras.
    # SQL:
    # - JOIN sala: nombre de la sala de cada función.
    # - Subconsulta capacidad: cuántos asientos tiene esa sala.
    # - Subconsulta vendidas: cuántas boletas ya se vendieron para esa función.
    #   (libres = capacidad - vendidas, se calcula en la página)
    # - WHERE fecha_hora >= ahora: solo funciones que no han pasado.
    return consultar("""
        SELECT f.id_funcion, f.fecha_hora, s.nombre AS sala, f.precio,
               (SELECT COUNT(*) FROM asiento AS a WHERE a.id_sala = f.id_sala) AS capacidad,
               (SELECT COUNT(*) FROM boleta  AS b WHERE b.id_funcion = f.id_funcion) AS vendidas
        FROM funcion AS f
        JOIN sala AS s ON s.id_sala = f.id_sala
        WHERE f.id_pelicula = %s AND f.fecha_hora >= %s
        ORDER BY f.fecha_hora;
    """, (id_pelicula, ahora()))


def datos_funcion(id_funcion):
    """Película, sala, hora y precio de una función."""
    # Recibe: el id de la función. Devuelve: un diccionario con sus datos (o None).
    # SQL: función + JOIN sala (nombre) + JOIN pelicula (título).
    filas = consultar("""
        SELECT f.id_funcion, f.id_sala, f.fecha_hora, f.precio, s.nombre AS sala,
               p.id_pelicula, p.titulo
        FROM funcion AS f
        JOIN sala     AS s ON s.id_sala = f.id_sala
        JOIN pelicula AS p ON p.id_pelicula = f.id_pelicula
        WHERE f.id_funcion = %s;
    """, (id_funcion,))
    return filas[0] if filas else None


def mapa_asientos(id_funcion):
    """RF-07: todos los asientos de la sala de la función, marcando cuáles ya están vendidos."""
    # Recibe: el id de la función. Devuelve: lista de asientos con ocupado = True/False.
    # SQL:
    # - JOIN asiento por id_sala: todos los asientos de la sala donde es la función.
    # - EXISTS: verdadero si ya hay una boleta para ese asiento en esa función.
    # - ORDER BY fila, numero: para dibujar el mapa en orden.
    return consultar("""
        SELECT a.id_asiento, a.fila, a.numero,
               EXISTS (SELECT 1 FROM boleta AS b
                       WHERE b.id_funcion = f.id_funcion AND b.id_asiento = a.id_asiento) AS ocupado
        FROM funcion AS f
        JOIN asiento AS a ON a.id_sala = f.id_sala
        WHERE f.id_funcion = %s
        ORDER BY a.fila, a.numero;
    """, (id_funcion,))


def usuarios(rol):
    """Clientes o personal de taquilla (para el formulario de compra)."""
    # Recibe: el rol ('cliente' o 'taquilla'). Devuelve: lista de usuarios con ese rol.
    # SQL: filtra la tabla usuario por la columna rol.
    return consultar("""
        SELECT u.id_usuario, u.nombre, u.correo FROM usuario AS u WHERE u.rol = %s ORDER BY u.nombre;
    """, (rol,))


# Devuelve los métodos de pago (efectivo, tarjeta...) para el formulario de compra.
# SQL: todos los registros de la tabla metodo_pago, ordenados por su id.
def metodos_pago():
    return consultar("SELECT m.id_metodo_pago, m.nombre FROM metodo_pago AS m ORDER BY m.id_metodo_pago;")


def vender_boletas(id_funcion, ids_asientos, id_cliente, id_taquilla, id_metodo_pago):
    """RF-07: registra una boleta por cada asiento elegido, todas en una sola transacción.

    Si alguien ya compró uno de esos asientos, la restricción UNIQUE (id_funcion, id_asiento)
    lanza un error y NO se guarda ninguna boleta (todo o nada).
    """
    # Recibe: la función, la lista de asientos elegidos, el cliente, el taquillero y el método de pago.
    # Devuelve: la lista de ids de las boletas creadas.
    # Todo va dentro de UN solo "with conectar()": psycopg2 hace COMMIT al final si todo
    # salió bien, o ROLLBACK si hubo un error (por eso es todo o nada).
    with conectar() as conexion, conexion.cursor() as cursor:
        # SQL 1: se busca la sala y el precio actual de la función
        cursor.execute("SELECT f.id_sala, f.precio FROM funcion AS f WHERE f.id_funcion = %s;", (id_funcion,))
        id_sala, precio = cursor.fetchone()
        ids_boletas = []
        for id_asiento in ids_asientos:
            # valor = precio de la función en este momento (precio histórico de la venta)
            # SQL 2: INSERT de una boleta por asiento.
            # RETURNING id_boleta: PostgreSQL devuelve el id que generó (SERIAL) sin otra consulta.
            # Se guardan id_funcion e id_sala juntos porque la FK compuesta (id_sala, id_asiento)
            # garantiza que el asiento pertenezca a la sala de la función.
            cursor.execute("""
                INSERT INTO boleta (id_funcion, id_sala, id_asiento, id_usuario_cliente,
                                    id_usuario_taquilla, id_metodo_pago, fecha_compra, valor)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id_boleta;
            """, (id_funcion, id_sala, id_asiento, id_cliente, id_taquilla, id_metodo_pago, ahora(), precio))
            registrar_sql("vender_boletas (INSERT)", cursor)
            ids_boletas.append(cursor.fetchone()[0])
    return ids_boletas


def metricas_por_estrategia():
    """RF-06: promedio de las métricas RAGAS por estrategia (consulta de la Entrega 1, sección 7.3)."""
    # Recibe: nada. Devuelve: una fila por estrategia de chunking con sus promedios.
    # SQL:
    # - evaluacion JOIN consulta JOIN pregunta: une la métrica con la consulta y la pregunta.
    # - WHERE ground_truth IS NOT NULL: solo preguntas del experimento (las que tienen respuesta esperada).
    # - GROUP BY estrategia: un grupo por estrategia (fixed, sentence, semantic).
    # - AVG + ROUND: promedio de cada métrica con 3 decimales.
    # - ORDER BY context_recall DESC: la mejor estrategia primero.
    return consultar("""
        SELECT c.estrategia_chunking,
               COUNT(*)                                AS consultas,
               ROUND(AVG(e.faithfulness), 3)           AS faithfulness,
               ROUND(AVG(e.answer_relevancy), 3)       AS answer_relevancy,
               ROUND(AVG(e.context_recall), 3)         AS context_recall,
               ROUND(AVG(e.tiempo_respuesta_ms))       AS tiempo_ms
        FROM evaluacion AS e
        JOIN consulta AS c ON c.id_consulta = e.id_consulta
        JOIN pregunta AS p ON p.id_pregunta = c.id_pregunta
        WHERE p.ground_truth IS NOT NULL
        GROUP BY c.estrategia_chunking
        ORDER BY context_recall DESC;
    """)


def chunks_por_estrategia():
    """Cuántos chunks produjo cada estrategia por tipo de documento (resultado de la Fase 3)."""
    # Recibe: nada. Devuelve: chunks por estrategia y tipo de documento.
    # SQL:
    # - embeddings_texto JOIN documento: para saber el tipo de cada chunk.
    # - COUNT(*): total de chunks; dividido entre documentos distintos = promedio por documento.
    #   (::numeric convierte a decimal para que la división no sea entera)
    # - AVG(LENGTH(chunk_texto)): tamaño promedio de cada chunk en caracteres.
    return consultar("""
        SELECT e.estrategia_chunking, d.tipo,
               COUNT(*) AS chunks,
               ROUND(COUNT(*)::numeric / COUNT(DISTINCT d.id_documento), 1) AS chunks_por_documento,
               ROUND(AVG(LENGTH(e.chunk_texto))) AS caracteres_promedio
        FROM embeddings_texto AS e
        JOIN documento AS d ON d.id_documento = e.id_documento
        GROUP BY e.estrategia_chunking, d.tipo
        ORDER BY d.tipo, e.estrategia_chunking;
    """)


def resumen_consultas():
    """Cuántas consultas se han hecho al asistente, por tipo."""
    # Recibe: nada. Devuelve: cantidad de consultas por tipo (filtro, semantica, hibrida...).
    # SQL: GROUP BY tipo_consulta con COUNT(*), de mayor a menor.
    return consultar("""
        SELECT c.tipo_consulta, COUNT(*) AS cantidad
        FROM consulta AS c
        GROUP BY c.tipo_consulta
        ORDER BY cantidad DESC;
    """)


def metricas_por_pregunta():
    """RF-06: métricas RAGAS de cada consulta del experimento (pregunta + estrategia)."""
    # Recibe: nada. Devuelve: una fila por pregunta y estrategia con sus 3 métricas y el tiempo.
    # SQL: igual que metricas_por_estrategia pero sin agrupar (detalle de cada consulta).
    return consultar("""
        SELECT p.texto, c.estrategia_chunking,
               e.faithfulness, e.answer_relevancy, e.context_recall, e.tiempo_respuesta_ms
        FROM evaluacion AS e
        JOIN consulta AS c ON c.id_consulta = e.id_consulta
        JOIN pregunta AS p ON p.id_pregunta = c.id_pregunta
        WHERE p.ground_truth IS NOT NULL
        ORDER BY p.id_pregunta, c.estrategia_chunking;
    """)
