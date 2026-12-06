# =====================================================
# Cinepailas - scripts/cargar_peliculas.py  (Fase 2, paso 1)
# Trae 40 películas desde la API de TMDB y llena:
#   clasificacion, director, genero, actor, pelicula,
#   pelicula_genero, pelicula_actor, imagen y documento (tipo 'sinopsis').
# También descarga los afiches a data/afiches/ (se usan con CLIP en la Fase 3).
#
# Se corre dentro del contenedor con:
#   docker compose exec app python scripts/cargar_peliculas.py
# =====================================================
import json
import os
import sys
from pathlib import Path

import requests

sys.path.append(str(Path(__file__).resolve().parent.parent))
from db import conectar, contar_filas, ahora  # noqa: E402

TMDB_API_KEY = os.getenv("TMDB_API_KEY")
TMDB_URL = "https://api.themoviedb.org/3"
URL_AFICHE = "https://image.tmdb.org/t/p/w500"   # afiche de 500 px de ancho

CARPETA_DATOS = Path(__file__).resolve().parent.parent / "data"
CARPETA_AFICHES = CARPETA_DATOS / "afiches"

# Las 40 películas: (título original para buscar en TMDB, año de estreno).
# Escogimos películas conocidas de varios géneros y con artículo largo en Wikipedia.
PELICULAS = [
    # Animación y familia
    ("Toy Story", 1995), ("Coco", 2017), ("Inside Out", 2015), ("Shrek", 2001),
    ("Finding Nemo", 2003), ("Up", 2009), ("Ratatouille", 2007), ("Encanto", 2021),
    ("Spider-Man: Into the Spider-Verse", 2018), ("Paddington 2", 2017),
    # Comedia
    ("Home Alone", 1990), ("Barbie", 2023),
    # Ciencia ficción y acción
    ("Interstellar", 2014), ("The Matrix", 1999), ("Inception", 2010), ("Avatar", 2009),
    ("Back to the Future", 1985), ("Mad Max: Fury Road", 2015), ("Dune", 2021),
    ("Jurassic Park", 1993), ("The Dark Knight", 2008), ("Avengers: Endgame", 2019),
    # Drama
    ("The Godfather", 1972), ("Forrest Gump", 1994), ("Titanic", 1997),
    ("Parasite", 2019), ("Schindler's List", 1993), ("The Shawshank Redemption", 1994),
    ("La La Land", 2016), ("Whiplash", 2014), ("Oppenheimer", 2023),
    # Terror y suspenso
    ("The Shining", 1980), ("The Silence of the Lambs", 1991), ("Get Out", 2017),
    ("The Conjuring", 2013), ("A Quiet Place", 2018),
    # En español
    ("El laberinto del fauno", 2006), ("Roma", 2018), ("Relatos salvajes", 2014),
    ("El secreto de sus ojos", 2009),
]

# Clasificaciones de edad que usa el cine (nombre, edad mínima)
CLASIFICACIONES = [("Todo público", 0), ("+7", 7), ("+12", 12), ("+15", 15), ("+18", 18)]

# TMDB trae la clasificación de Estados Unidos; la convertimos a la nuestra
EQUIVALENCIA_CLASIFICACION = {"G": "Todo público", "PG": "+7", "PG-13": "+12", "R": "+15", "NC-17": "+18"}

# Código de idioma de TMDB -> nombre en español
IDIOMAS = {"en": "Inglés", "es": "Español", "ko": "Coreano", "fr": "Francés", "ja": "Japonés",
           "it": "Italiano", "de": "Alemán", "pt": "Portugués"}

# País de nacimiento (como lo escribe TMDB, en inglés) -> nacionalidad en español
PAISES = {
    "USA": "Estados Unidos", "U.S.": "Estados Unidos", "US": "Estados Unidos",
    "United States": "Estados Unidos", "UK": "Reino Unido", "England": "Reino Unido",
    "United Kingdom": "Reino Unido", "Scotland": "Reino Unido", "Wales": "Reino Unido",
    "Northern Ireland": "Reino Unido", "Canada": "Canadá", "Mexico": "México",
    "México": "México", "Spain": "España", "España": "España", "Argentina": "Argentina",
    "France": "Francia", "Germany": "Alemania", "West Germany": "Alemania", "Italy": "Italia",
    "Australia": "Australia", "New Zealand": "Nueva Zelanda", "Ireland": "Irlanda",
    "South Korea": "Corea del Sur", "Korea": "Corea del Sur", "Japan": "Japón",
    "Sweden": "Suecia", "Brazil": "Brasil", "Colombia": "Colombia", "Chile": "Chile",
    "China": "China", "India": "India", "Israel": "Israel", "Puerto Rico": "Puerto Rico",
    "Netherlands": "Países Bajos", "Belgium": "Bélgica", "Denmark": "Dinamarca",
    "Norway": "Noruega", "South Africa": "Sudáfrica", "Russia": "Rusia", "Austria": "Austria",
    "Switzerland": "Suiza", "Poland": "Polonia", "Cuba": "Cuba", "Uruguay": "Uruguay",
}

sesion = requests.Session()   # reutiliza la conexión HTTP (más rápido)


def tmdb(ruta, **parametros):
    """Hace una petición GET a la API de TMDB y devuelve el JSON."""
    parametros["api_key"] = TMDB_API_KEY
    respuesta = sesion.get(f"{TMDB_URL}{ruta}", params=parametros, timeout=30)
    respuesta.raise_for_status()
    return respuesta.json()


def nacionalidad(id_persona, cache):
    """Busca dónde nació una persona en TMDB y devuelve su país en español."""
    if id_persona in cache:
        return cache[id_persona]
    lugar = tmdb(f"/person/{id_persona}").get("place_of_birth") or ""
    pais = lugar.split(",")[-1].strip() if lugar else ""   # el país es lo último
    cache[id_persona] = PAISES.get(pais, pais[:50] or None)
    return cache[id_persona]


def clasificacion_de(detalle):
    """Saca la clasificación de EE. UU. de la película y la pasa a la nuestra."""
    for pais in detalle["release_dates"]["results"]:
        if pais["iso_3166_1"] == "US":
            for estreno in pais["release_dates"]:
                if estreno["certification"] in EQUIVALENCIA_CLASIFICACION:
                    return EQUIVALENCIA_CLASIFICACION[estreno["certification"]]
    return "+12"   # si no hay dato, se deja +12


def obtener_o_crear(cursor, tabla, columna_id, nombre, nacionalidad_=None):
    """Devuelve el id de un director, actor o género; si no existe, lo inserta."""
    cursor.execute(f"SELECT t.{columna_id} FROM {tabla} AS t WHERE t.nombre = %s;", (nombre,))
    fila = cursor.fetchone()
    if fila:
        return fila[0]
    if tabla == "genero":
        cursor.execute(f"INSERT INTO genero (nombre) VALUES (%s) RETURNING {columna_id};", (nombre,))
    else:
        cursor.execute(
            f"INSERT INTO {tabla} (nombre, nacionalidad) VALUES (%s, %s) RETURNING {columna_id};",
            (nombre, nacionalidad_),
        )
    return cursor.fetchone()[0]


def main():
    if not TMDB_API_KEY:
        sys.exit("❌ Falta TMDB_API_KEY en el .env")

    conexion = conectar()
    cursor = conexion.cursor()

    # Si ya hay películas no se cargan otra vez (evita duplicados)
    if contar_filas(cursor, "pelicula") > 0:
        sys.exit("ℹ️  Ya hay películas cargadas. Para empezar de cero: "
                 "python scripts/crear_tablas.py --reiniciar")

    CARPETA_AFICHES.mkdir(parents=True, exist_ok=True)

    # 1) Clasificaciones fijas
    for nombre, edad in CLASIFICACIONES:
        cursor.execute("INSERT INTO clasificacion (nombre, edad_minima) VALUES (%s, %s);", (nombre, edad))

    cache_personas = {}   # para no preguntar dos veces por la misma persona
    resumen = []          # se guarda en data/peliculas.json (lo usa el script de críticas)
    hoy = ahora().date()

    # 2) Cada película
    for numero, (titulo_busqueda, anio) in enumerate(PELICULAS, start=1):
        # Buscar la película por título y año
        busqueda = tmdb("/search/movie", query=titulo_busqueda, primary_release_year=anio,
                        language="es-ES")
        # Solo sirven resultados con fecha de estreno de ese año (descarta cortos y especiales)
        candidatos = [r for r in busqueda["results"]
                      if (r.get("release_date") or "").startswith(str(anio))]
        if not candidatos:
            print(f"⚠️  No se encontró '{titulo_busqueda}' ({anio}), se omite")
            continue
        # De los candidatos, el que tiene más votos es la película famosa (no un corto parecido)
        mejor = max(candidatos, key=lambda r: r.get("vote_count", 0))
        id_tmdb = mejor["id"]

        # Detalle completo en español, con reparto, clasificaciones e ids externos
        detalle = tmdb(f"/movie/{id_tmdb}", language="es-ES",
                       append_to_response="credits,release_dates,external_ids")

        titulo = detalle["title"]   # título en español

        # Por si TMDB trae datos incompletos, no insertamos una película sin fecha o sin duración
        if not detalle.get("release_date") or not detalle.get("runtime"):
            print(f"⚠️  '{titulo}' no tiene fecha o duración en TMDB, se omite")
            continue

        sinopsis = detalle["overview"]
        if not sinopsis:   # si no hay sinopsis en España, probamos la de México
            sinopsis = tmdb(f"/movie/{id_tmdb}", language="es-MX")["overview"]

        # Director (en el equipo técnico, el que tiene el cargo "Director")
        director = next((p for p in detalle["credits"]["crew"] if p["job"] == "Director"), None)
        id_director = obtener_o_crear(cursor, "director", "id_director", director["name"],
                                      nacionalidad(director["id"], cache_personas))

        # Clasificación (buscamos su id por nombre)
        cursor.execute("SELECT c.id_clasificacion FROM clasificacion AS c WHERE c.nombre = %s;",
                       (clasificacion_de(detalle),))
        id_clasificacion = cursor.fetchone()[0]

        # Idioma ORIGINAL de la película (en el que se rodó), no el del doblaje
        idioma = IDIOMAS.get(detalle["original_language"], detalle["original_language"])

        # Insertar la película
        cursor.execute("""
            INSERT INTO pelicula (titulo, idioma, fecha_estreno, duracion_min, id_clasificacion, id_director)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id_pelicula;
        """, (titulo, idioma, detalle["release_date"], detalle["runtime"], id_clasificacion, id_director))
        id_pelicula = cursor.fetchone()[0]

        # Géneros (relación N a M)
        for genero in detalle["genres"]:
            id_genero = obtener_o_crear(cursor, "genero", "id_genero", genero["name"])
            cursor.execute("INSERT INTO pelicula_genero (id_pelicula, id_genero) VALUES (%s, %s);",
                           (id_pelicula, id_genero))

        # Los 5 actores principales (relación N a M)
        for actor in detalle["credits"]["cast"][:5]:
            id_actor = obtener_o_crear(cursor, "actor", "id_actor", actor["name"],
                                       nacionalidad(actor["id"], cache_personas))
            cursor.execute(
                "INSERT INTO pelicula_actor (id_pelicula, id_actor) VALUES (%s, %s) ON CONFLICT DO NOTHING;",
                (id_pelicula, id_actor))

        # Afiche: guardamos la URL en la tabla imagen y descargamos el archivo
        url_imagen = URL_AFICHE + detalle["poster_path"]
        cursor.execute("INSERT INTO imagen (id_pelicula, url_imagen) VALUES (%s, %s);",
                       (id_pelicula, url_imagen))
        (CARPETA_AFICHES / f"{id_pelicula}.jpg").write_bytes(sesion.get(url_imagen, timeout=30).content)

        # Sinopsis como documento
        cursor.execute("""
            INSERT INTO documento (id_pelicula, tipo, texto, fuente, fecha)
            VALUES (%s, 'sinopsis', %s, 'TMDB', %s);
        """, (id_pelicula, sinopsis, hoy))

        resumen.append({"id_pelicula": id_pelicula, "id_tmdb": id_tmdb, "titulo": titulo,
                        "anio": anio, "wikidata_id": detalle["external_ids"].get("wikidata_id")})
        print(f"✅ {numero:2}/40 {titulo} ({anio}) - {idioma} - {director['name']}")

    # Todo se confirma junto al final: si algo falla a la mitad, no queda nada a medias
    conexion.commit()
    (CARPETA_DATOS / "peliculas.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2),
                                                  encoding="utf-8")

    print(f"\n🎉 Películas cargadas: {contar_filas(cursor, 'pelicula')}")
    for tabla in ["director", "actor", "genero", "imagen", "documento"]:
        print(f"   {tabla}: {contar_filas(cursor, tabla)} filas")
    cursor.close()
    conexion.close()


if __name__ == "__main__":
    main()
