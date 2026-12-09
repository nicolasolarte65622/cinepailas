# =====================================================
# Cinepailas - scripts/cargar_criticas.py  (Fase 2, paso 2)
# Trae de Wikipedia en español un texto largo (800 a 1.500 palabras) por película
# y lo guarda en documento con tipo = 'critica'.
# Son los textos largos que hacen que las 3 estrategias de chunking se diferencien.
#
# Requiere haber corrido antes scripts/cargar_peliculas.py
# Se corre dentro del contenedor con:
#   docker compose exec app python scripts/cargar_criticas.py
# Para quitar marcas como "[cita requerida]" de las críticas ya guardadas:
#   docker compose exec app python scripts/cargar_criticas.py --limpiar
# =====================================================
# json: leer data/peliculas.json; re: expresiones regulares para limpiar texto
# time: pausas entre peticiones; requests: peticiones HTTP a Wikipedia/Wikidata
import json
import re
import sys
import time
from pathlib import Path

import requests

# Agrega la carpeta del proyecto a la ruta para poder importar db.py
sys.path.append(str(Path(__file__).resolve().parent.parent))
from db import conectar, contar_filas, ahora  # noqa: E402

CARPETA_DATOS = Path(__file__).resolve().parent.parent / "data"
CARPETA_CRITICAS = CARPETA_DATOS / "criticas"   # copia de cada texto, para revisarlo a mano

# Direcciones de las APIs de Wikipedia en español y de Wikidata
WIKIPEDIA_API = "https://es.wikipedia.org/w/api.php"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"

# Tamaño buscado de cada crítica (en palabras)
MIN_PALABRAS = 800
MAX_PALABRAS = 1500

# Wikipedia pide que cada programa se identifique con un "User-Agent"
sesion = requests.Session()
sesion.headers["User-Agent"] = ("Cinepailas/1.0 (proyecto universitario de bases de datos; "
                                "https://github.com/nicolasolarte65622/cinepailas) python-requests")

# Recibe: la URL, los parámetros y cuántos intentos. Devuelve: el JSON o None.
def pedir_json(url, parametros, intentos=4):
    """Hace una petición GET y devuelve el JSON, reintentando si el servidor falla.

    A veces Wikipedia/Wikidata responden "demasiadas peticiones" (código 429)
    o una página de error en vez de JSON. En ese caso esperamos y probamos otra vez.
    Si después de varios intentos sigue fallando, devuelve None.
    """
    for intento in range(1, intentos + 1):
        try:
            respuesta = sesion.get(url, params=parametros, timeout=30)
            if respuesta.status_code == 200:
                return respuesta.json()
            print(f"   (el servidor respondió {respuesta.status_code}, reintentando...)")
        except (requests.RequestException, ValueError):
            print("   (respuesta inválida, reintentando...)")
        time.sleep(3 * intento)   # espera cada vez más: 3, 6, 9... segundos
    return None


# Secciones que NO sirven como crítica (listas, enlaces, referencias)
SECCIONES_EXCLUIDAS = ["referencias", "enlaces externos", "véase también", "notas", "bibliografía",
                       "reparto", "elenco", "premios", "nominaciones", "banda sonora", "taquilla",
                       "doblaje", "lanzamiento en video", "formato doméstico", "fuentes"]

# Orden preferido: primero la recepción y la crítica, luego el argumento y la producción
SECCIONES_PREFERIDAS = ["recepción", "crítica", "temas", "análisis", "argumento", "sinopsis",
                        "trama", "producción", "legado"]


def titulo_en_wikipedia(pelicula):
    """Encuentra el nombre exacto del artículo en Wikipedia en español.

    1) Con el id de Wikidata que trae TMDB (es lo más exacto).
    2) Si no hay, buscando "título película año" en Wikipedia.
    """
    # Recibe: el diccionario de la película (título, año, wikidata_id). Devuelve: el título del artículo o None.
    # Opción 1: preguntar a Wikidata por el enlace a la Wikipedia en español (eswiki)
    if pelicula.get("wikidata_id"):
        datos = pedir_json(WIKIDATA_API, {
            "action": "wbgetentities", "ids": pelicula["wikidata_id"], "props": "sitelinks",
            "sitefilter": "eswiki", "format": "json"})
        enlaces = datos["entities"][pelicula["wikidata_id"]].get("sitelinks", {}) if datos else {}
        if "eswiki" in enlaces:
            return enlaces["eswiki"]["title"]

    # Opción 2: búsqueda normal en Wikipedia; se toma el primer resultado
    datos = pedir_json(WIKIPEDIA_API, {
        "action": "query", "list": "search", "srsearch": f"{pelicula['titulo']} película {pelicula['anio']}",
        "format": "json"})
    resultados = datos["query"]["search"] if datos else []
    return resultados[0]["title"] if resultados else None


def texto_del_articulo(titulo):
    """Descarga el artículo de Wikipedia como texto plano (sin HTML)."""
    # Recibe: el título del artículo. Devuelve: el texto plano (o "" si falla).
    # explaintext=1 pide texto sin HTML; redirects=1 sigue redirecciones
    datos = pedir_json(WIKIPEDIA_API, {
        "action": "query", "prop": "extracts", "explaintext": 1, "redirects": 1,
        "titles": titulo, "format": "json"})
    if not datos:
        return ""
    # La respuesta trae un diccionario de páginas; se toma la primera (y única)
    pagina = next(iter(datos["query"]["pages"].values()))
    return pagina.get("extract", "")


def limpiar_marcas(texto):
    """Quita las marcas de Wikipedia que no aportan nada al texto, por ejemplo
    "[cita requerida]", "[1]" o "[n. 2]" (cualquier cosa corta entre corchetes)."""
    # Recibe: un texto. Devuelve: el texto limpio.
    # Quita cualquier cosa de hasta 25 letras entre corchetes: [1], [cita requerida]...
    texto = re.sub(r"\[[^\]\n]{0,25}\]", "", texto)
    texto = re.sub(r"[ \t]{2,}", " ", texto)          # espacios dobles que quedan
    texto = re.sub(r" +([.,;:])", r"\1", texto)      # espacio antes de un signo
    texto = re.sub(r"\n{3,}", "\n\n", texto)         # líneas vacías de más
    return texto.strip()


def armar_critica(texto):
    """Arma un texto de 800 a 1.500 palabras con las mejores secciones del artículo."""
    # El texto viene con títulos así: "== Recepción ==" o "=== Crítica ===".
    # Lo partimos en secciones: [(titulo, contenido), ...]
    # Recibe: el texto del artículo. Devuelve: (texto de la crítica, número de palabras).
    texto = limpiar_marcas(texto)
    # re.split con un grupo ( ) devuelve: [intro, título1, contenido1, título2, contenido2, ...]
    partes = re.split(r"\n=+\s*(.*?)\s*=+\n", "\n" + texto)
    secciones = [("introducción", partes[0])]
    for i in range(1, len(partes) - 1, 2):
        secciones.append((partes[i].lower(), partes[i + 1]))

    def limpiar(contenido):
        # Quitamos líneas muy cortas (normalmente son listas de nombres o datos sueltos)
        lineas = [linea.strip() for linea in contenido.split("\n")]
        return "\n".join(linea for linea in lineas if len(linea.split()) >= 8)

    # Nos quedamos con las secciones útiles
    # Se quitan las secciones excluidas y las que quedaron vacías
    utiles = [(t, limpiar(c)) for t, c in secciones
              if not any(excluida in t for excluida in SECCIONES_EXCLUIDAS)]
    utiles = [(t, c) for t, c in utiles if c]

    # Ordenamos: la introducción primero y luego las secciones preferidas
    def prioridad(seccion):
        titulo = seccion[0]
        if titulo == "introducción":
            return -1
        for posicion, palabra in enumerate(SECCIONES_PREFERIDAS):
            if palabra in titulo:
                return posicion
        return len(SECCIONES_PREFERIDAS)
    utiles.sort(key=prioridad)

    # Vamos juntando párrafos en dos pasadas:
    #  1) hasta 400 palabras de cada sección, para que el texto mezcle temas
    #     (argumento, producción, recepción...), lo que le da sentido al chunking semántico;
    #  2) si todavía falta para llegar a 800, se agrega el resto de los párrafos.
    parrafos_por_seccion = [contenido.split("\n") for _, contenido in utiles]
    cuantos = [0] * len(utiles)   # cuántos párrafos se toman de cada sección
    total = 0
    for pasada in (1, 2):
        for i, parrafos in enumerate(parrafos_por_seccion):
            while cuantos[i] < len(parrafos):
                palabras_seccion = sum(len(p.split()) for p in parrafos[:cuantos[i]])
                if pasada == 1 and palabras_seccion >= 400:
                    break
                if pasada == 2 and total >= MIN_PALABRAS:
                    break
                total += len(parrafos[cuantos[i]].split())
                cuantos[i] += 1

    # Unimos los párrafos elegidos (en el orden de las secciones)
    # y recortamos a 1.500 palabras sin partir una oración por la mitad
    # Se toman de cada sección los primeros "cuantos[i]" párrafos
    elegidos = [p for i, parrafos in enumerate(parrafos_por_seccion) for p in parrafos[:cuantos[i]]]
    resultado, total = [], 0
    for parrafo in elegidos:
        palabras = len(parrafo.split())
        if total + palabras <= MAX_PALABRAS:
            resultado.append(parrafo)
            total += palabras
            continue
        recorte = []
        # El último párrafo que no cabe se corta por oraciones (se separa después de . ! ?)
        for oracion in re.split(r"(?<=[.!?])\s+", parrafo):
            if total + len(oracion.split()) > MAX_PALABRAS:
                break
            recorte.append(oracion)
            total += len(oracion.split())
        if recorte:
            resultado.append(" ".join(recorte))
        break
    return "\n\n".join(resultado), total


def limpiar_criticas_guardadas(conexion, cursor):
    """Opción --limpiar: quita las marcas de Wikipedia de las críticas que ya están en la base."""
    # Recibe: la conexión y el cursor. No devuelve nada.
    # SQL 1: id y texto de todas las críticas
    cursor.execute("SELECT d.id_documento, d.texto FROM documento AS d WHERE d.tipo = 'critica';")
    cambiadas = 0
    for id_documento, texto in cursor.fetchall():
        limpio = limpiar_marcas(texto)
        if limpio != texto:
            # SQL 2: UPDATE solo de las críticas que cambiaron al limpiarlas
            cursor.execute("UPDATE documento SET texto = %s WHERE id_documento = %s;", (limpio, id_documento))
            cambiadas += 1
    conexion.commit()
    print(f"🧹 Críticas limpiadas: {cambiadas} de 40")
    print("   Ahora vuelve a generar los embeddings: python scripts/generar_embeddings.py --reiniciar")


def main():
    # Una sola conexión para toda la carga
    conexion = conectar()
    cursor = conexion.cursor()

    if "--limpiar" in sys.argv:
        limpiar_criticas_guardadas(conexion, cursor)
        return

    # SQL: cuántas críticas hay; si ya hay, no se cargan otra vez
    cursor.execute("SELECT COUNT(*) FROM documento AS d WHERE d.tipo = 'critica';")
    if cursor.fetchone()[0] > 0:
        sys.exit("ℹ️  Ya hay críticas cargadas.")

    # Lista de películas que dejó cargar_peliculas.py
    archivo = CARPETA_DATOS / "peliculas.json"
    if not archivo.exists():
        sys.exit("❌ Primero corre scripts/cargar_peliculas.py")
    peliculas = json.loads(archivo.read_text(encoding="utf-8"))

    CARPETA_CRITICAS.mkdir(parents=True, exist_ok=True)
    hoy = ahora().date()
    cortas = []

    for pelicula in peliculas:
        titulo_wiki = titulo_en_wikipedia(pelicula)
        if not titulo_wiki:
            print(f"⚠️  {pelicula['titulo']}: no se encontró en Wikipedia")
            continue

        critica, palabras = armar_critica(texto_del_articulo(titulo_wiki))
        if palabras == 0:
            print(f"⚠️  {pelicula['titulo']}: no se pudo descargar el artículo, se omite")
            continue
        if palabras < MIN_PALABRAS:
            cortas.append(pelicula["titulo"])

        # SQL: INSERT en documento con tipo 'critica'. [:100] porque fuente es VARCHAR(100)
        cursor.execute("""
            INSERT INTO documento (id_pelicula, tipo, texto, fuente, fecha)
            VALUES (%s, 'critica', %s, %s, %s);
        """, (pelicula["id_pelicula"], critica, f"Wikipedia: {titulo_wiki}"[:100], hoy))

        # Copia en texto para poder leerla desde Windows (data/criticas/<id>.txt)
        (CARPETA_CRITICAS / f"{pelicula['id_pelicula']}.txt").write_text(critica, encoding="utf-8")
        marca = "✅" if palabras >= MIN_PALABRAS else "⚠️ "
        print(f"{marca} {pelicula['titulo']}: {palabras} palabras ({titulo_wiki})")
        time.sleep(1)   # pausa de 1 segundo para no saturar a Wikipedia

    # Se confirman todas las críticas juntas
    conexion.commit()
    print()
    # SQL de resumen: cantidad de críticas y promedio de palabras.
    # regexp_split_to_array parte el texto por espacios; array_length cuenta las palabras.
    cursor.execute("SELECT COUNT(*), ROUND(AVG(array_length(regexp_split_to_array(d.texto, '\\s+'), 1)))"
                   " FROM documento AS d WHERE d.tipo = 'critica';")
    cantidad, promedio = cursor.fetchone()
    print(f"🎉 Críticas cargadas: {cantidad} (promedio de {promedio} palabras)")
    if cortas:
        print(f"⚠️  Quedaron con menos de {MIN_PALABRAS} palabras: {', '.join(cortas)}")
    cursor.close()
    conexion.close()


if __name__ == "__main__":
    main()
