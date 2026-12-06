# =====================================================
# Cinepailas - db.py
# Aquí está todo lo relacionado con la conexión a la base de datos (Neon).
# Los demás archivos importan estas funciones en vez de repetir el código.
# =====================================================
import os
import re
import sys
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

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
    url = os.getenv("DATABASE_URL")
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
    return datetime.now(ZONA_HORARIA).replace(tzinfo=None, microsecond=0)


def contar_filas(cursor, tabla):
    """Devuelve cuántas filas tiene una tabla (sirve para saber si ya se cargó)."""
    cursor.execute(f"SELECT COUNT(*) FROM {tabla};")
    return cursor.fetchone()[0]


# Nombres en español para mostrar fechas (Docker no trae el idioma español instalado)
DIAS_SEMANA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def formato_fecha_hora(fecha_hora):
    """Ejemplo: datetime(2026, 12, 9, 19, 30) -> 'miércoles 09/12, 7:30 p. m.'"""
    hora12 = fecha_hora.hour % 12 or 12
    sufijo = "a. m." if fecha_hora.hour < 12 else "p. m."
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
    texto = cursor.query.decode("utf-8") if cursor.query else ""
    return re.sub(r"'\[([-0-9.e]+),([-0-9.e]+),[-0-9.e,]{100,}\]'",
                  r"'[\1, \2, ... (vector recortado)]'", texto).strip()


def registrar_sql(nombre, cursor):
    """Agrega a la lista el último SQL que ejecutó el cursor."""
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
    with conectar() as conexion, conexion.cursor() as cursor:
        cursor.execute(sql, parametros)
        # Se guarda el SQL con el nombre de la función que lo pidió (por ejemplo "cartelera")
        registrar_sql(sys._getframe(1).f_code.co_name, cursor)
        columnas = [c.name for c in cursor.description]
        return [dict(zip(columnas, fila)) for fila in cursor.fetchall()]


def opciones_filtros():
    """Listas para los filtros de la cartelera: géneros, clasificaciones e idiomas."""
    generos = [f["nombre"] for f in consultar("SELECT g.nombre FROM genero AS g ORDER BY g.nombre;")]
    clasificaciones = consultar("""
        SELECT c.nombre, c.edad_minima FROM clasificacion AS c ORDER BY c.edad_minima;
    """)
    idiomas = [f["idioma"] for f in consultar("SELECT DISTINCT p.idioma FROM pelicula AS p ORDER BY p.idioma;")]
    return generos, clasificaciones, idiomas


def cartelera(generos=(), clasificacion=None, idioma=None, estreno_desde=None, estreno_hasta=None,
              dia_funcion=None):
    """RF-01 (y filtros extra): películas con sus datos, géneros y número de funciones próximas.

    dia_funcion: si se da una fecha, solo salen películas con función ese día.
    """
    condiciones, parametros = [], [ahora()]
    if generos:
        condiciones.append("""EXISTS (SELECT 1 FROM pelicula_genero AS pg2
                                      JOIN genero AS g2 ON g2.id_genero = pg2.id_genero
                                      WHERE pg2.id_pelicula = p.id_pelicula AND g2.nombre = ANY(%s))""")
        parametros.append(list(generos))
    if clasificacion:
        condiciones.append("c.nombre = %s")
        parametros.append(clasificacion)
    if idioma:
        condiciones.append("p.idioma = %s")
        parametros.append(idioma)
    if estreno_desde:
        condiciones.append("p.fecha_estreno >= %s")
        parametros.append(estreno_desde)
    if estreno_hasta:
        condiciones.append("p.fecha_estreno <= %s")
        parametros.append(estreno_hasta)
    if dia_funcion:
        condiciones.append("""EXISTS (SELECT 1 FROM funcion AS f2
                                      WHERE f2.id_pelicula = p.id_pelicula
                                        AND CAST(f2.fecha_hora AS DATE) = %s)""")
        parametros.append(dia_funcion)

    where = ("WHERE " + " AND ".join(condiciones)) if condiciones else ""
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
    return consultar("SELECT p.id_pelicula, p.titulo FROM pelicula AS p ORDER BY p.titulo;")


def detalle_pelicula(id_pelicula):
    """Datos completos de una película: director, clasificación, géneros, reparto y calificación."""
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
    return filas[0] if filas else None


def reparto(id_pelicula):
    """Actores de una película."""
    return consultar("""
        SELECT a.nombre, a.nacionalidad
        FROM pelicula_actor AS pa
        JOIN actor AS a ON a.id_actor = pa.id_actor
        WHERE pa.id_pelicula = %s
        ORDER BY a.nombre;
    """, (id_pelicula,))


def documentos(id_pelicula, tipo):
    """Sinopsis, reseñas o críticas de una película (las reseñas traen el nombre del cliente)."""
    return consultar("""
        SELECT d.texto, d.calificacion, d.fuente, d.fecha, u.nombre AS autor
        FROM documento AS d
        LEFT JOIN usuario AS u ON u.id_usuario = d.id_usuario
        WHERE d.id_pelicula = %s AND d.tipo = %s
        ORDER BY d.fecha DESC;
    """, (id_pelicula, tipo))


def funciones_proximas(id_pelicula):
    """RF-07: funciones futuras de una película con sus asientos libres."""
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
    return consultar("""
        SELECT u.id_usuario, u.nombre, u.correo FROM usuario AS u WHERE u.rol = %s ORDER BY u.nombre;
    """, (rol,))


def metodos_pago():
    return consultar("SELECT m.id_metodo_pago, m.nombre FROM metodo_pago AS m ORDER BY m.id_metodo_pago;")


def vender_boletas(id_funcion, ids_asientos, id_cliente, id_taquilla, id_metodo_pago):
    """RF-07: registra una boleta por cada asiento elegido, todas en una sola transacción.

    Si alguien ya compró uno de esos asientos, la restricción UNIQUE (id_funcion, id_asiento)
    lanza un error y NO se guarda ninguna boleta (todo o nada).
    """
    with conectar() as conexion, conexion.cursor() as cursor:
        cursor.execute("SELECT f.id_sala, f.precio FROM funcion AS f WHERE f.id_funcion = %s;", (id_funcion,))
        id_sala, precio = cursor.fetchone()
        ids_boletas = []
        for id_asiento in ids_asientos:
            # valor = precio de la función en este momento (precio histórico de la venta)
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
    return consultar("""
        SELECT c.tipo_consulta, COUNT(*) AS cantidad
        FROM consulta AS c
        GROUP BY c.tipo_consulta
        ORDER BY cantidad DESC;
    """)


def metricas_por_pregunta():
    """RF-06: métricas RAGAS de cada consulta del experimento (pregunta + estrategia)."""
    return consultar("""
        SELECT p.texto, c.estrategia_chunking,
               e.faithfulness, e.answer_relevancy, e.context_recall, e.tiempo_respuesta_ms
        FROM evaluacion AS e
        JOIN consulta AS c ON c.id_consulta = e.id_consulta
        JOIN pregunta AS p ON p.id_pregunta = c.id_pregunta
        WHERE p.ground_truth IS NOT NULL
        ORDER BY p.id_pregunta, c.estrategia_chunking;
    """)
