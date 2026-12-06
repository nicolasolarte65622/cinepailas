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
import json
import random
import sys
import time
from datetime import datetime, timedelta, time as hora
from pathlib import Path

from psycopg2.extras import execute_values

sys.path.append(str(Path(__file__).resolve().parent.parent))
from db import conectar, contar_filas, ahora  # noqa: E402
from llm import preguntar_llm  # noqa: E402

random.seed(42)   # semilla fija: cada vez que se corre, salen los mismos datos

CARPETA_DATOS = Path(__file__).resolve().parent.parent / "data"
ARCHIVO_RESENAS = CARPETA_DATOS / "resenas.json"   # copia de las reseñas del LLM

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
HORARIOS = [hora(14, 0), hora(16, 45), hora(19, 30), hora(22, 0)]
DIAS_DE_FUNCIONES = 10
PELICULAS_SIN_FUNCION = 6
RECARGO_FIN_DE_SEMANA = 3000


def sin_tildes(texto):
    """Quita tildes y espacios para armar correos (García -> garcia)."""
    reemplazos = str.maketrans("áéíóúñÁÉÍÓÚÑ ", "aeiounAEIOUN.")
    return texto.translate(reemplazos).lower()


def cargar_catalogos(cursor):
    """Métodos de pago, usuarios, salas y asientos."""
    for nombre in METODOS_PAGO:
        cursor.execute("INSERT INTO metodo_pago (nombre) VALUES (%s);", (nombre,))

    # 100 clientes con nombres colombianos inventados
    for i in range(1, 101):
        nombre = random.choice(NOMBRES)
        apellido = random.choice(APELLIDOS)
        correo = f"{sin_tildes(nombre)}.{sin_tildes(apellido)}{i}@correo.com"
        cursor.execute("INSERT INTO usuario (nombre, correo, rol) VALUES (%s, %s, 'cliente');",
                       (f"{nombre} {apellido}", correo))
    # 5 usuarios de taquilla
    for i in range(1, 6):
        cursor.execute("INSERT INTO usuario (nombre, correo, rol) VALUES (%s, %s, 'taquilla');",
                       (f"Taquilla {i}", f"taquilla{i}@cinepailas.com"))

    # Salas y sus asientos (fila + número)
    for nombre, filas, por_fila, _ in SALAS:
        cursor.execute("INSERT INTO sala (nombre) VALUES (%s) RETURNING id_sala;", (nombre,))
        id_sala = cursor.fetchone()[0]
        asientos = [(id_sala, fila, numero) for fila in filas for numero in range(1, por_fila + 1)]
        execute_values(cursor, "INSERT INTO asiento (id_sala, fila, numero) VALUES %s;", asientos)
    print("✅ Métodos de pago, 105 usuarios, 5 salas y sus asientos")


def cargar_funciones_y_boletas(cursor):
    """Funciones de los próximos días y boletas vendidas para esas funciones."""
    # Películas en cartelera: todas menos las 6 más antiguas
    cursor.execute("""
        SELECT p.id_pelicula, p.titulo
        FROM pelicula AS p
        ORDER BY p.fecha_estreno DESC;
    """)
    peliculas = cursor.fetchall()
    en_cartelera = [p[0] for p in peliculas[:-PELICULAS_SIN_FUNCION]]
    sin_funcion = [p[1] for p in peliculas[-PELICULAS_SIN_FUNCION:]]

    cursor.execute("SELECT s.id_sala, s.nombre FROM sala AS s ORDER BY s.id_sala;")
    salas = cursor.fetchall()
    precio_base = {nombre: precio for nombre, _, _, precio in SALAS}

    # Asientos de cada sala: {id_sala: [id_asiento, ...]}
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
                id_pelicula = en_cartelera[turno % len(en_cartelera)]
                turno += 1
                precio = precio_base[nombre_sala] + (RECARGO_FIN_DE_SEMANA if fin_de_semana else 0)
                funciones.append((id_pelicula, id_sala, datetime.combine(fecha, horario), precio))

    resultado = execute_values(cursor, """
        INSERT INTO funcion (id_pelicula, id_sala, fecha_hora, precio) VALUES %s
        RETURNING id_funcion, id_sala, fecha_hora, precio;
    """, funciones, fetch=True)

    # Clientes, taquilla y métodos de pago (para armar boletas al azar)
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
    llenas = {f[0] for f in random.sample(proximas, k=min(6, len(proximas)))}

    # Vender boletas: cada función tiene entre 5 % y 70 % de ocupación (las llenas, 100 %)
    boletas = []
    for id_funcion, id_sala, fecha_hora, precio in resultado:
        asientos = asientos_sala[id_sala]
        ocupacion = 1.0 if id_funcion in llenas else random.uniform(0.05, 0.70)
        vendidos = random.sample(asientos, k=int(len(asientos) * ocupacion))
        for id_asiento in vendidos:
            # La compra se hizo antes de la función (y antes de "ahora")
            compra = min(momento_actual, fecha_hora) - timedelta(hours=random.randint(1, 72))
            boletas.append((id_funcion, id_sala, id_asiento, random.choice(clientes),
                            random.choice(taquilla), random.choice(metodos), compra, precio))

    # execute_values inserta muchas filas en una sola orden (mucho más rápido)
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
    respuesta = preguntar_llm(mensajes, temperatura=0.9, formato_json=True)
    return json.loads(respuesta)["resenas"][:5]


def cargar_resenas(cursor):
    """200 reseñas: 5 por película, escritas por el LLM a partir de la sinopsis."""
    # Si ya se habían generado antes, se reutilizan (no se gasta el LLM otra vez)
    guardadas = json.loads(ARCHIVO_RESENAS.read_text(encoding="utf-8")) if ARCHIVO_RESENAS.exists() else {}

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

    cursor.execute("SELECT u.id_usuario FROM usuario AS u WHERE u.rol = 'cliente';")
    clientes = [f[0] for f in cursor.fetchall()]
    hoy = ahora().date()

    total = 0
    for id_pelicula, titulo, estreno, sinopsis, generos in peliculas:
        clave = str(id_pelicula)
        if clave not in guardadas:
            guardadas[clave] = resenas_con_llm(titulo, generos, sinopsis)
            ARCHIVO_RESENAS.write_text(json.dumps(guardadas, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"   reseñas de {titulo} ✓")
            time.sleep(3)   # pausa para no pasar el límite por minuto del plan gratis de Groq

        for resena in guardadas[clave]:
            calificacion = min(5, max(1, int(resena["calificacion"])))   # asegura 1..5
            fecha = hoy - timedelta(days=random.randint(1, 90))           # en los últimos 3 meses
            cursor.execute("""
                INSERT INTO documento (id_pelicula, id_usuario, tipo, texto, calificacion, fuente, fecha)
                VALUES (%s, %s, 'resena', %s, %s, 'Cliente Cinepailas', %s);
            """, (id_pelicula, random.choice(clientes), resena["texto"], calificacion, fecha))
            total += 1
    print(f"✅ {total} reseñas cortas")


def main():
    conexion = conectar()
    cursor = conexion.cursor()

    if contar_filas(cursor, "pelicula") == 0:
        sys.exit("❌ Primero corre scripts/cargar_peliculas.py")

    if "--solo-funciones" in sys.argv:
        # Borra solo boletas y funciones (en ese orden, por las llaves foráneas) y las crea de nuevo
        cursor.execute("DELETE FROM boleta;")
        cursor.execute("DELETE FROM funcion;")
        cargar_funciones_y_boletas(cursor)
    else:
        if contar_filas(cursor, "usuario") > 0:
            sys.exit("ℹ️  Los datos de ejemplo ya estaban cargados. Usa --solo-funciones "
                     "para renovar funciones y boletas.")
        CARPETA_DATOS.mkdir(exist_ok=True)
        cargar_catalogos(cursor)
        cargar_funciones_y_boletas(cursor)
        cargar_resenas(cursor)

    conexion.commit()   # se guarda todo junto al final
    print("\n🎉 Listo. Filas por tabla:")
    for tabla in ["metodo_pago", "usuario", "sala", "asiento", "funcion", "boleta", "documento"]:
        print(f"   {tabla}: {contar_filas(cursor, tabla)}")
    cursor.close()
    conexion.close()


if __name__ == "__main__":
    main()
