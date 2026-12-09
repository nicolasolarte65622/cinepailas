# =====================================================
# Cinepailas - scripts/cargar_datos_ejemplo.py  (Fase 2, paso 3)
# Crea los datos de ejemplo del cine:
#   metodo_pago, usuario (100 clientes + 5 taquilla), sala, asiento,
#   funcion (próximos 10 días), boleta (asientos vendidos) y
#   documento tipo 'resena' (200 reseñas cortas escritas con el LLM).
#
# Para poder mostrar el RF-08 en la presentación:
#   * 6 películas quedan SIN funciones (las más antiguas, "fuera de cartelera").
#   * Algunas funciones quedan LLENAS (sin asientos libres).
#
# Requiere haber corrido antes scripts/cargar_peliculas.py
# Se corre dentro del contenedor con:
#   docker compose exec app python scripts/cargar_datos_ejemplo.py
# Si solo quieres volver a crear las funciones y boletas (por ejemplo, porque
# ya pasaron las fechas), usa:
#   docker compose exec app python scripts/cargar_datos_ejemplo.py --solo-funciones
# =====================================================
# json: guardar/leer reseñas; random: datos al azar; time: pausas
# datetime/timedelta/hora: armar fechas y horarios de funciones
import json
import random
import sys
import time
from datetime import datetime, timedelta, time as hora
from pathlib import Path

# execute_values: inserta muchas filas en un solo INSERT (más rápido)
from psycopg2.extras import execute_values

# Agrega la carpeta del proyecto a la ruta para importar db.py y llm.py
sys.path.append(str(Path(__file__).resolve().parent.parent))
from db import conectar, contar_filas, ahora  # noqa: E402
from llm import preguntar_llm  # noqa: E402

random.seed(42)   # semilla fija: cada vez que se corre, salen los mismos datos

CARPETA_DATOS = Path(__file__).resolve().parent.parent / "data"
ARCHIVO_RESENAS = CARPETA_DATOS / "resenas.json"   # copia de las reseñas del LLM

# Datos fijos para inventar métodos de pago y nombres de clientes
METODOS_PAGO = ["Efectivo", "Tarjeta débito", "Tarjeta crédito", "Nequi", "Daviplata"]

NOMBRES = ["Santiago", "Valentina", "Mateo", "Isabella", "Samuel", "Mariana", "Sebastián", "Sofía",
           "Nicolás", "Gabriela", "Alejandro", "Daniela", "Juan José", "Laura", "Tomás", "Camila",
           "Emilio", "Sara", "Andrés", "Paula", "David", "Manuela", "Felipe", "Juliana", "Martín"]
APELLIDOS = ["García", "Rodríguez", "Martínez", "López", "Gómez", "Hernández", "Díaz", "Restrepo",
             "Moreno", "Álvarez", "Romero", "Torres", "Ramírez", "Vargas", "Castro", "Ospina",
             "Jiménez", "Rojas", "Muñoz", "Cardona", "Zapata", "Quintero", "Betancur", "Mejía"]

# Salas: (nombre, filas, asientos por fila, precio base)
SALAS = [
    ("Sala 1", "ABCDEFGH", 12, 14000),
    ("Sala 2", "ABCDEFGH", 12, 14000),
    ("Sala 3", "ABCDEFGH", 12, 14000),
    ("Sala 4 VIP", "ABCDE", 8, 25000),
    ("Sala 5 IMAX", "ABCDEFGHIJ", 14, 22000),
]
# Horarios de las funciones y reglas de la cartelera
HORARIOS = [hora(14, 0), hora(16, 45), hora(19, 30), hora(22, 0)]
DIAS_DE_FUNCIONES = 10
PELICULAS_SIN_FUNCION = 6
RECARGO_FIN_DE_SEMANA = 3000


def sin_tildes(texto):
    """Quita tildes y espacios para armar correos (García -> garcia)."""
    # maketrans arma una tabla de reemplazo letra por letra (á->a, espacio->punto)
    reemplazos = str.maketrans("áéíóúñÁÉÍÓÚÑ ", "aeiounAEIOUN.")
    return texto.translate(reemplazos).lower()


def cargar_catalogos(cursor):
    """Métodos de pago, usuarios, salas y asientos."""
    # Recibe: el cursor. Llena metodo_pago, usuario, sala y asiento.
    # SQL: un INSERT por método de pago
    for nombre in METODOS_PAGO:
        cursor.execute("INSERT INTO metodo_pago (nombre) VALUES (%s);", (nombre,))

    # 100 clientes con nombres colombianos inventados
    for i in range(1, 101):
        nombre = random.choice(NOMBRES)
        apellido = random.choice(APELLIDOS)
        correo = f"{sin_tildes(nombre)}.{sin_tildes(apellido)}{i}@correo.com"
        # SQL: INSERT del cliente (el correo es UNIQUE, por eso lleva el número i)
        cursor.execute("INSERT INTO usuario (nombre, correo, rol) VALUES (%s, %s, 'cliente');",
                       (f"{nombre} {apellido}", correo))
    # 5 usuarios de taquilla
    for i in range(1, 6):
        cursor.execute("INSERT INTO usuario (nombre, correo, rol) VALUES (%s, %s, 'taquilla');",
                       (f"Taquilla {i}", f"taquilla{i}@cinepailas.com"))

    # Salas y sus asientos (fila + número)
    for nombre, filas, por_fila, _ in SALAS:
        # SQL: INSERT de la sala; RETURNING da su id para crear sus asientos
        cursor.execute("INSERT INTO sala (nombre) VALUES (%s) RETURNING id_sala;", (nombre,))
        id_sala = cursor.fetchone()[0]
        # Lista de (id_sala, fila, número) para todos los asientos de la sala
        asientos = [(id_sala, fila, numero) for fila in filas for numero in range(1, por_fila + 1)]
        # SQL: INSERT masivo de los asientos de la sala
        execute_values(cursor, "INSERT INTO asiento (id_sala, fila, numero) VALUES %s;", asientos)
    print("✅ Métodos de pago, 105 usuarios, 5 salas y sus asientos")


def cargar_funciones_y_boletas(cursor):
    """Funciones de los próximos días y boletas vendidas para esas funciones."""
    # Películas en cartelera: todas menos las 6 más antiguas
    # SQL: películas de la más nueva a la más antigua
    cursor.execute("""
        SELECT p.id_pelicula, p.titulo
        FROM pelicula AS p
        ORDER BY p.fecha_estreno DESC;
    """)
    peliculas = cursor.fetchall()
    # Las últimas 6 (las más antiguas) quedan sin función, para probar el RF-08
    en_cartelera = [p[0] for p in peliculas[:-PELICULAS_SIN_FUNCION]]
    sin_funcion = [p[1] for p in peliculas[-PELICULAS_SIN_FUNCION:]]

    # SQL: id y nombre de cada sala
    cursor.execute("SELECT s.id_sala, s.nombre FROM sala AS s ORDER BY s.id_sala;")
    salas = cursor.fetchall()
    precio_base = {nombre: precio for nombre, _, _, precio in SALAS}

    # Asientos de cada sala: {id_sala: [id_asiento, ...]}
    # SQL: todos los asientos (id_sala, id_asiento)
    cursor.execute("SELECT a.id_sala, a.id_asiento FROM asiento AS a;")
    asientos_sala = {}
    for id_sala, id_asiento in cursor.fetchall():
        asientos_sala.setdefault(id_sala, []).append(id_asiento)

    # Crear las funciones: cada sala, cada día, cada horario.
    # Las películas se van rotando para que todas tengan varias funciones.
    hoy = ahora().date()
    funciones = []
    turno = 0
    for dia in range(DIAS_DE_FUNCIONES):
        fecha = hoy + timedelta(days=dia)
        fin_de_semana = fecha.weekday() >= 5   # 5 = sábado, 6 = domingo
        for id_sala, nombre_sala in salas:
            for horario in HORARIOS:
                # % (módulo) hace que el turno vuelva a empezar: las películas se rotan
                id_pelicula = en_cartelera[turno % len(en_cartelera)]
                turno += 1
                # Precio = precio de la sala + recargo si es sábado o domingo
                precio = precio_base[nombre_sala] + (RECARGO_FIN_DE_SEMANA if fin_de_semana else 0)
                funciones.append((id_pelicula, id_sala, datetime.combine(fecha, horario), precio))

    # SQL: INSERT masivo de las funciones. RETURNING + fetch=True devuelve
    # los ids creados (se necesitan para crear las boletas)
    resultado = execute_values(cursor, """
        INSERT INTO funcion (id_pelicula, id_sala, fecha_hora, precio) VALUES %s
        RETURNING id_funcion, id_sala, fecha_hora, precio;
    """, funciones, fetch=True)

    # Clientes, taquilla y métodos de pago (para armar boletas al azar)
    # SQL: ids de clientes, de taquilleros y de métodos de pago
    cursor.execute("SELECT u.id_usuario FROM usuario AS u WHERE u.rol = 'cliente';")
    clientes = [f[0] for f in cursor.fetchall()]
    cursor.execute("SELECT u.id_usuario FROM usuario AS u WHERE u.rol = 'taquilla';")
    taquilla = [f[0] for f in cursor.fetchall()]
    cursor.execute("SELECT m.id_metodo_pago FROM metodo_pago AS m;")
    metodos = [f[0] for f in cursor.fetchall()]

    # Elegimos algunas funciones de los 2 primeros días (que aún no hayan empezado) para dejarlas llenas
    momento_actual = ahora()
    proximas = [f for f in resultado
                if momento_actual < f[2] and f[2].date() <= hoy + timedelta(days=1)]
    # random.sample escoge hasta 6 funciones distintas al azar
    llenas = {f[0] for f in random.sample(proximas, k=min(6, len(proximas)))}

    # Vender boletas: cada función tiene entre 5 % y 70 % de ocupación (las llenas, 100 %)
    boletas = []
    for id_funcion, id_sala, fecha_hora, precio in resultado:
        asientos = asientos_sala[id_sala]
        ocupacion = 1.0 if id_funcion in llenas else random.uniform(0.05, 0.70)
        # Se escogen al azar los asientos vendidos (sin repetir)
        vendidos = random.sample(asientos, k=int(len(asientos) * ocupacion))
        for id_asiento in vendidos:
            # La compra se hizo antes de la función (y antes de "ahora")
            compra = min(momento_actual, fecha_hora) - timedelta(hours=random.randint(1, 72))
            boletas.append((id_funcion, id_sala, id_asiento, random.choice(clientes),
                            random.choice(taquilla), random.choice(metodos), compra, precio))

    # execute_values inserta muchas filas en una sola orden (mucho más rápido)
    # SQL: INSERT masivo de boletas, de a 1000 filas por envío
    execute_values(cursor, """
        INSERT INTO boleta (id_funcion, id_sala, id_asiento, id_usuario_cliente,
                            id_usuario_taquilla, id_metodo_pago, fecha_compra, valor)
        VALUES %s;
    """, boletas, page_size=1000)

    print(f"✅ {len(resultado)} funciones ({DIAS_DE_FUNCIONES} días desde {hoy}) "
          f"y {len(boletas)} boletas ({len(llenas)} funciones llenas)")
    print(f"   Películas sin función (para probar el RF-08): {', '.join(sin_funcion)}")


def resenas_con_llm(titulo, generos, sinopsis):
    """Le pide al LLM 5 reseñas cortas y variadas de una película."""
    # Recibe: título, géneros y sinopsis. Devuelve: lista de 5 reseñas {texto, calificacion}.
    mensajes = [
        {"role": "system", "content": "Eres un generador de datos de prueba para un cine en Colombia. "
                                      "Respondes solo con JSON válido."},
        {"role": "user", "content": f"""Escribe 5 reseñas cortas (de 1 a 3 oraciones) que dejarían
espectadores colombianos en la página de un cine sobre la película "{titulo}" ({generos}).
Sinopsis: {sinopsis}

Reglas:
- En español natural, cada una con un estilo distinto.
- Mencionen cosas concretas: la historia, la actuación, la música, los efectos, si da miedo,
  si es para ver en familia o con niños, si es larga, si hace llorar o reír.
- Varía las opiniones: unas muy positivas, otras regulares y alguna negativa.
- La calificación (1 a 5) debe ser coherente con el texto.

Formato: {{"resenas": [{{"texto": "...", "calificacion": 4}}, ...]}}"""},
    ]
    # temperatura 0.9: más variedad en las reseñas; formato_json: debe devolver JSON
    respuesta = preguntar_llm(mensajes, temperatura=0.9, formato_json=True)
    return json.loads(respuesta)["resenas"][:5]


def cargar_resenas(cursor):
    """200 reseñas: 5 por película, escritas por el LLM a partir de la sinopsis."""
    # Recibe: el cursor. Llena documento con las reseñas (tipo 'resena').
    # Si ya se habían generado antes, se reutilizan (no se gasta el LLM otra vez)
    guardadas = json.loads(ARCHIVO_RESENAS.read_text(encoding="utf-8")) if ARCHIVO_RESENAS.exists() else {}

    # SQL: cada película con su sinopsis y sus géneros.
    # JOIN documento con d.tipo = 'sinopsis' dentro del ON; JOIN pelicula_genero y genero.
    # GROUP BY película + STRING_AGG: junta los géneros en un solo texto.
    cursor.execute("""
        SELECT p.id_pelicula, p.titulo, p.fecha_estreno, d.texto,
               STRING_AGG(g.nombre, ', ') AS generos
        FROM pelicula AS p
        JOIN documento AS d ON d.id_pelicula = p.id_pelicula AND d.tipo = 'sinopsis'
        JOIN pelicula_genero AS pg ON pg.id_pelicula = p.id_pelicula
        JOIN genero AS g ON g.id_genero = pg.id_genero
        GROUP BY p.id_pelicula, p.titulo, p.fecha_estreno, d.texto
        ORDER BY p.id_pelicula;
    """)
    peliculas = cursor.fetchall()

    # SQL: ids de todos los clientes (para asignar autores al azar)
    cursor.execute("SELECT u.id_usuario FROM usuario AS u WHERE u.rol = 'cliente';")
    clientes = [f[0] for f in cursor.fetchall()]
    hoy = ahora().date()

    total = 0
    for id_pelicula, titulo, estreno, sinopsis, generos in peliculas:
        clave = str(id_pelicula)
        # Solo se le pide al LLM si esa película no tenía reseñas guardadas en el JSON
        if clave not in guardadas:
            guardadas[clave] = resenas_con_llm(titulo, generos, sinopsis)
            ARCHIVO_RESENAS.write_text(json.dumps(guardadas, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"   reseñas de {titulo} ✓")
            time.sleep(3)   # pausa para no pasar el límite por minuto del plan gratis de Groq

        for resena in guardadas[clave]:
            calificacion = min(5, max(1, int(resena["calificacion"])))   # asegura 1..5
            fecha = hoy - timedelta(days=random.randint(1, 90))           # en los últimos 3 meses
            # SQL: INSERT de la reseña en documento (con cliente y calificación, como exige el CHECK)
            cursor.execute("""
                INSERT INTO documento (id_pelicula, id_usuario, tipo, texto, calificacion, fuente, fecha)
                VALUES (%s, %s, 'resena', %s, %s, 'Cliente Cinepailas', %s);
            """, (id_pelicula, random.choice(clientes), resena["texto"], calificacion, fecha))
            total += 1
    print(f"✅ {total} reseñas cortas")


def main():
    # Una sola conexión; todo se confirma al final con commit
    conexion = conectar()
    cursor = conexion.cursor()

    # Sin películas no se puede crear nada (las funciones necesitan id_pelicula)
    if contar_filas(cursor, "pelicula") == 0:
        sys.exit("❌ Primero corre scripts/cargar_peliculas.py")

    if "--solo-funciones" in sys.argv:
        # Borra solo boletas y funciones (en ese orden, por las llaves foráneas) y las crea de nuevo
        # SQL: DELETE de todas las boletas y luego de todas las funciones
        cursor.execute("DELETE FROM boleta;")
        cursor.execute("DELETE FROM funcion;")
        cargar_funciones_y_boletas(cursor)
    else:
        # Si ya hay usuarios, los datos ya se cargaron antes
        if contar_filas(cursor, "usuario") > 0:
            sys.exit("ℹ️  Los datos de ejemplo ya estaban cargados. Usa --solo-funciones "
                     "para renovar funciones y boletas.")
        CARPETA_DATOS.mkdir(exist_ok=True)
        cargar_catalogos(cursor)
        cargar_funciones_y_boletas(cursor)
        cargar_resenas(cursor)

    conexion.commit()   # se guarda todo junto al final
    print("\n🎉 Listo. Filas por tabla:")
    # SQL: COUNT(*) de cada tabla para mostrar el resultado
    for tabla in ["metodo_pago", "usuario", "sala", "asiento", "funcion", "boleta", "documento"]:
        print(f"   {tabla}: {contar_filas(cursor, tabla)}")
    cursor.close()
    conexion.close()


if __name__ == "__main__":
    main()
