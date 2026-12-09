# =====================================================
# Cinepailas - scripts/experimento.py  (Fase 6)
# Experimento de chunking con RAGAS (Entrega 1, sección 7.3):
#
#   1) Guarda las 30 preguntas de docs/preguntas_experimento.json en la tabla
#      pregunta, cada una con su ground_truth (respuesta correcta escrita por el grupo).
#   2) Corre cada pregunta con las 3 estrategias de chunking (k = 5):
#      30 x 3 = 90 consultas, guardadas en consulta, query_embeddings y resultado.
#   3) Evalúa cada consulta con RAGAS y guarda las 3 métricas en evaluacion:
#        - faithfulness:     ¿lo que dice la respuesta está en los chunks recuperados?
#        - answer_relevancy: ¿la respuesta contesta lo que se preguntó?
#        - context_recall:   ¿los chunks recuperados traen lo que dice el ground_truth?
#   4) Muestra el promedio por estrategia (la consulta SQL de la sección 7.3).
#
# Se puede interrumpir y volver a correr: lo que ya está hecho se salta.
# Groq gratis tiene un cupo diario; si se acaba, el script se detiene y
# al otro día se vuelve a correr y sigue donde quedó.
#
# Se corre dentro del contenedor con:
#   docker compose exec app python scripts/experimento.py
# Solo la parte 2 o solo la parte 3:
#   docker compose exec app python scripts/experimento.py --solo-consultas
#   docker compose exec app python scripts/experimento.py --solo-evaluar
# =====================================================
# asyncio: RAGAS trabaja con funciones asíncronas (async); math: detectar NaN
# json/os/sys/time/Path: archivos, variables de entorno, argumentos y tiempos
import asyncio
import json
import math
import os
import sys
import time
from pathlib import Path

# Agrega la carpeta del proyecto a la ruta para importar db, rag, chunking y modelos
sys.path.append(str(Path(__file__).resolve().parent.parent))
import db  # noqa: E402
import rag  # noqa: E402
from chunking import ESTRATEGIAS  # noqa: E402
from modelos import NOMBRE_MODELO_TEXTO  # noqa: E402

os.environ.setdefault("RAGAS_DO_NOT_TRACK", "true")   # que RAGAS no mande estadísticas de uso

RAIZ = Path(__file__).resolve().parent.parent
# En el experimento TODAS las respuestas deben salir del mismo modelo (gpt-oss-120b):
# se apaga el modelo de respaldo de llm.py; si se acaba el cupo, el script se pausa.
os.environ["LLM_FALLBACK_MODEL"] = "none"
ARCHIVO_PREGUNTAS = RAIZ / "docs" / "preguntas_experimento.json"
ARCHIVO_TIEMPOS = RAIZ / "data" / "experimento_tiempos.json"   # ms que tardó cada consulta
CARPETA_CACHE = RAIZ / "data" / "ragas_cache"                   # respuestas de RAGAS ya calculadas
K = 5

# LLM que hace de "juez" en RAGAS. Se usa uno distinto al que genera las respuestas
# (gpt-oss-120b) por dos razones: Groq da un cupo diario POR MODELO, y así el modelo
# no se califica a sí mismo. Si el cupo diario del primer juez se acaba, se pasa al
# siguiente de la lista. Las 3 estrategias de una misma pregunta SIEMPRE las califica
# el mismo juez, para que la comparación entre estrategias sea justa.
# Se puede cambiar en el .env con EVAL_MODELS (separados por comas).
# (qwen/qwen3.8-27b se quitó: en el plan gratis solo deja 1.000 tokens de salida por minuto
# y RAGAS necesita más, así que fallaba con "Request too large").
JUECES = os.getenv("EVAL_MODELS", "openai/gpt-oss-20b,openai/gpt-oss-120b").split(",")
ARCHIVO_JUECES = RAIZ / "data" / "experimento_jueces.json"   # qué juez calificó cada consulta


# Excepción propia para detener el script de forma ordenada cuando se acaba el cupo
class CupoAgotado(Exception):
    """Se acabó el cupo diario de Groq: hay que seguir mañana."""


# =====================================================
# 1) Preguntas
# =====================================================
def cargar_preguntas(cursor):
    """Lee el JSON, revisa los filtros y guarda las preguntas en la tabla pregunta.

    Devuelve la lista de preguntas con su id_pregunta y sus filtros completos.
    """
    # Recibe: el cursor. Devuelve: la lista de preguntas (con id_pregunta).
    # Se lee el archivo JSON con las 30 preguntas
    preguntas = json.loads(ARCHIVO_PREGUNTAS.read_text(encoding="utf-8"))
    # SQL: todos los títulos y todos los géneros (para revisar que los filtros existan)
    cursor.execute("SELECT p.titulo FROM pelicula AS p;")
    titulos = {fila[0] for fila in cursor.fetchall()}
    cursor.execute("SELECT g.nombre FROM genero AS g;")
    generos = {fila[0] for fila in cursor.fetchall()}

    for p in preguntas:
        f = p["filtros"]
        # Si un título o género no existe tal cual en la base, se avisa (el filtro no serviría)
        for titulo in f.get("peliculas", []):
            if titulo not in titulos:
                print(f"⚠️  La película '{titulo}' no existe en la base (pregunta: {p['texto']})")
        for genero in f.get("generos", []):
            if genero not in generos:
                print(f"⚠️  El género '{genero}' no existe en la base (pregunta: {p['texto']})")
        # Filtros completos y FIJOS: así las 3 estrategias buscan exactamente con lo mismo.
        # solo_disponibles = False: las funciones cambian cada día, y el ground_truth no puede
        # depender de la fecha en que se corre el experimento.
        p["filtros"] = {
            "peliculas": [t for t in f.get("peliculas", []) if t in titulos],
            "generos": [g for g in f.get("generos", []) if g in generos],
            "edad_maxima": f.get("edad_maxima"),
            "dia": None, "franja": None, "solo_disponibles": False,
            "estadistica": None, "cantidad": None,
        }
        # Se guarda la pregunta una sola vez (si ya existe con el mismo texto, se reutiliza)
        # SQL: ¿ya existe esa pregunta del experimento (con ground_truth)?
        cursor.execute("""
            SELECT pr.id_pregunta FROM pregunta AS pr
            WHERE pr.texto = %s AND pr.ground_truth IS NOT NULL;
        """, (p["texto"],))
        fila = cursor.fetchone()
        if fila:
            p["id_pregunta"] = fila[0]
            # SQL: si existe, UPDATE de su ground_truth (por si se corrigió en el JSON)
            cursor.execute("UPDATE pregunta SET ground_truth = %s WHERE id_pregunta = %s;",
                           (p["ground_truth"], fila[0]))
        else:
            # SQL: si no existe, INSERT de la pregunta con su ground_truth; RETURNING da el id
            cursor.execute("INSERT INTO pregunta (texto, ground_truth) VALUES (%s, %s) RETURNING id_pregunta;",
                           (p["texto"], p["ground_truth"]))
            p["id_pregunta"] = cursor.fetchone()[0]
    # commit: confirma los INSERT/UPDATE en la base
    cursor.connection.commit()
    print(f"✅ {len(preguntas)} preguntas con ground_truth en la tabla pregunta")
    return preguntas


# =====================================================
# 2) Las 90 consultas
# =====================================================
def leer_tiempos():
    # Lee data/experimento_tiempos.json; si no existe o está dañado, devuelve {}
    try:
        return json.loads(ARCHIVO_TIEMPOS.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def correr_consultas(cursor, preguntas):
    """Cada pregunta con las 3 estrategias. Si la consulta ya existe, se salta."""
    # Recibe: el cursor y las preguntas. Corre las 90 consultas (30 × 3 estrategias).
    tiempos = leer_tiempos()
    total = len(preguntas) * len(ESTRATEGIAS)
    hechas = 0
    for numero, p in enumerate(preguntas, start=1):
        for estrategia in ESTRATEGIAS:
            # SQL: ¿ya existe una consulta 'rag' de esa pregunta con esa estrategia? Si sí, se salta
            cursor.execute("""
                SELECT c.id_consulta FROM consulta AS c
                WHERE c.id_pregunta = %s AND c.estrategia_chunking = %s AND c.tipo_consulta = 'rag';
            """, (p["id_pregunta"], estrategia))
            if cursor.fetchone():
                hechas += 1
                continue
            try:
                # Mismo RAG de la app, con filtros fijos, sin ficha técnica (solo chunks)
                # y con esfuerzo "low" para gastar menos cupo de Groq
                r = rag.responder(p["texto"], estrategia=estrategia, k=K, filtros=dict(p["filtros"]),
                                  id_pregunta=p["id_pregunta"], con_ficha=False, esfuerzo="low")
            except RuntimeError as error:
                if "CUPO DIARIO" in str(error):
                    raise CupoAgotado(str(error)) from error
                raise
            # Se guarda el tiempo de respuesta en un archivo (luego va a evaluacion.tiempo_respuesta_ms)
            tiempos[str(r["id_consulta"])] = r["tiempo_ms"]
            ARCHIVO_TIEMPOS.write_text(json.dumps(tiempos), encoding="utf-8")
            hechas += 1
            print(f"[{hechas}/{total}] P{numero} {estrategia}: {r['tiempo_ms']} ms · "
                  f"{r['respuesta'][:90].replace(chr(10), ' ')}...")
    print(f"✅ {hechas} consultas del experimento listas")


# =====================================================
# 3) Evaluación con RAGAS
# =====================================================
def preparar_ragas(modelo_juez):
    """Crea el LLM juez y las 3 métricas de RAGAS."""
    # Recibe: el nombre del modelo juez. Devuelve: un diccionario con las 3 métricas listas.
    # Los imports van aquí adentro para que RAGAS solo se cargue cuando se evalúa
    from openai import AsyncOpenAI
    from ragas.cache import DiskCacheBackend
    from ragas.embeddings import HuggingFaceEmbeddings
    from ragas.llms import llm_factory
    from ragas.metrics.collections import AnswerRelevancy, ContextRecall, Faithfulness

    # Groq es "compatible con OpenAI": se usa el cliente de OpenAI con la dirección de Groq.
    # max_retries: si Groq dice "espera" (límite por minuto), el cliente espera y reintenta.
    cliente = AsyncOpenAI(api_key=os.getenv("LLM_API_KEY"),
                          base_url=os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1"),
                          max_retries=10)
    # La caché en disco guarda cada respuesta del juez: si el script se corta,
    # al volver a correrlo no se repiten las llamadas que ya se hicieron.
    # Una carpeta de caché POR JUEZ: la caché de RAGAS no distingue el modelo, y sin esto
    # un juez podía "reusar" las respuestas guardadas de otro juez.
    cache = DiskCacheBackend(cache_dir=str(CARPETA_CACHE / modelo_juez.replace("/", "_")))
    # Los modelos gpt-oss "piensan" antes de responder: con esfuerzo bajo gastan menos cupo
    extra = {"reasoning_effort": "low"} if "gpt-oss" in modelo_juez else {}
    juez = llm_factory(modelo_juez, client=cliente, cache=cache, temperature=0, max_tokens=2048, **extra)
    # Para answer_relevancy RAGAS compara vectores de preguntas: usamos el MISMO modelo
    # multilingüe del proyecto (corre local, no gasta cupo).
    embeddings = HuggingFaceEmbeddings(model=NOMBRE_MODELO_TEXTO)
    return {
        "faithfulness": Faithfulness(llm=juez),
        # strictness=1: con temperatura 0 las 3 preguntas que genera por defecto saldrían iguales
        "answer_relevancy": AnswerRelevancy(llm=juez, embeddings=embeddings, strictness=1),
        "context_recall": ContextRecall(llm=juez),
    }


async def evaluar_una(metricas, pregunta, respuesta, contextos, ground_truth):
    """Calcula las 3 métricas de una consulta. Devuelve un diccionario con los valores."""
    # Recibe: las métricas, la pregunta, la respuesta, los chunks y el ground_truth.
    # "await" espera a que el juez responda cada métrica
    f = await metricas["faithfulness"].ascore(user_input=pregunta, response=respuesta, retrieved_contexts=contextos)
    a = await metricas["answer_relevancy"].ascore(user_input=pregunta, response=respuesta)
    c = await metricas["context_recall"].ascore(user_input=pregunta, retrieved_contexts=contextos,
                                                reference=ground_truth)
    return {"faithfulness": f.value, "answer_relevancy": a.value, "context_recall": c.value}


def valor_valido(valor):
    """RAGAS devuelve NaN cuando no puede calcular (por ejemplo, si la respuesta no tiene
    afirmaciones). La tabla evaluacion exige un número entre 0 y 1, así que NaN cuenta como 0."""
    # Recibe: el valor de RAGAS. Devuelve: un número entre 0 y 1 con 3 decimales.
    if valor is None or (isinstance(valor, float) and math.isnan(valor)):
        return 0.0
    return round(min(max(float(valor), 0.0), 1.0), 3)


def leer_jueces():
    # Lee data/experimento_jueces.json (qué juez calificó cada consulta)
    try:
        return json.loads(ARCHIVO_JUECES.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def evaluar(cursor):
    """Evalúa, pregunta por pregunta, las consultas que todavía no están en evaluacion."""
    # Recibe: el cursor. Guarda las métricas en la tabla evaluacion.
    # SQL: consultas 'rag' de preguntas del experimento que AÚN no tienen evaluación.
    # NOT EXISTS (subconsulta en evaluacion) = "todavía no evaluada".
    cursor.execute("""
        SELECT c.id_pregunta, c.id_consulta, c.estrategia_chunking, pr.texto, pr.ground_truth, c.respuesta
        FROM consulta AS c
        JOIN pregunta AS pr ON pr.id_pregunta = c.id_pregunta
        WHERE pr.ground_truth IS NOT NULL AND c.tipo_consulta = 'rag'
          AND NOT EXISTS (SELECT 1 FROM evaluacion AS e WHERE e.id_consulta = c.id_consulta)
        ORDER BY c.id_pregunta, c.id_consulta;
    """)
    # Se agrupan las consultas por pregunta: {id_pregunta: [[id_consulta, estrategia, ...], ...]}
    por_pregunta = {}
    for id_pregunta, *resto in cursor.fetchall():
        por_pregunta.setdefault(id_pregunta, []).append(resto)
    if not por_pregunta:
        print("✅ Todas las consultas del experimento ya están evaluadas")
        return
    total = sum(len(v) for v in por_pregunta.values())
    tiempos, jueces = leer_tiempos(), leer_jueces()
    numero_juez = 0
    print(f"Evaluando {total} consultas con RAGAS (juez: {JUECES[numero_juez]})...")
    metricas = preparar_ragas(JUECES[numero_juez])
    hechas = fallidas = 0
    # UN SOLO "event loop" para toda la evaluación. El cliente de Groq (AsyncOpenAI) queda
    # amarrado al loop donde hizo su primera llamada; con asyncio.run() se creaba y se
    # cerraba un loop por consulta, y desde la 2.ª llamada salía "Event loop is closed".
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    for consultas in por_pregunta.values():
        while True:   # se repite la pregunta si hubo que cambiar de juez
            try:
                filas = []
                for id_consulta, estrategia, pregunta, ground_truth, respuesta in consultas:
                    # Los contextos son los chunks que recuperó ESA consulta, en su orden (tabla resultado)
                    # SQL: resultado JOIN embeddings_texto = texto de los chunks recuperados, en su posición
                    cursor.execute("""
                        SELECT e.chunk_texto FROM resultado AS r
                        JOIN embeddings_texto AS e ON e.id_embedding = r.id_embedding
                        WHERE r.id_consulta = %s ORDER BY r.posicion;
                    """, (id_consulta,))
                    contextos = [fila[0] for fila in cursor.fetchall()]
                    if not contextos or not respuesta:
                        print(f"   ⚠️  consulta #{id_consulta} sin chunks o sin respuesta, se salta")
                        continue
                    inicio = time.time()
                    # Se corre la función asíncrona dentro del loop y se espera su resultado
                    valores = loop.run_until_complete(evaluar_una(metricas, pregunta, respuesta, contextos, ground_truth))
                    filas.append((id_consulta, estrategia, valores, time.time() - inicio))
                break
            except Exception as error:   # noqa: BLE001
                texto = str(error)
                if "per day" not in texto:
                    fallidas += len(consultas)
                    filas = []
                    print(f"   ❌ pregunta '{consultas[0][2][:50]}': {type(error).__name__}: {texto[:300]}")
                    break
                # Se acabó el cupo diario de este juez: se pasa al siguiente y se repite la pregunta
                numero_juez += 1
                if numero_juez >= len(JUECES):
                    raise CupoAgotado(texto) from error
                print(f"   🔁 cupo diario de {JUECES[numero_juez - 1]} agotado; sigo con {JUECES[numero_juez]}")
                metricas = preparar_ragas(JUECES[numero_juez])

        # Las 3 estrategias de la pregunta se guardan juntas (todas con el mismo juez)
        for id_consulta, estrategia, valores, segundos in filas:
            # SQL: INSERT de las 3 métricas y el tiempo en evaluacion (relación 1:1 con consulta).
            # ON CONFLICT (id_consulta) DO NOTHING: si ya existía, no se repite ni da error.
            cursor.execute("""
                INSERT INTO evaluacion (id_consulta, faithfulness, answer_relevancy, context_recall,
                                        tiempo_respuesta_ms)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (id_consulta) DO NOTHING;   -- por si otra corrida ya la guardó
            """, (id_consulta, valor_valido(valores["faithfulness"]), valor_valido(valores["answer_relevancy"]),
                  valor_valido(valores["context_recall"]), tiempos.get(str(id_consulta))))
            jueces[str(id_consulta)] = JUECES[numero_juez]
            hechas += 1
            print(f"[{hechas}/{total}] #{id_consulta} {estrategia}: "
                  f"F={valor_valido(valores['faithfulness'])} AR={valor_valido(valores['answer_relevancy'])} "
                  f"CR={valor_valido(valores['context_recall'])} ({segundos:.0f} s)")
        # commit después de cada pregunta: si el script se corta, lo hecho queda guardado
        cursor.connection.commit()
        ARCHIVO_JUECES.write_text(json.dumps(jueces), encoding="utf-8")
    loop.close()
    if fallidas:
        print(f"⚠️  {fallidas} consultas no se pudieron evaluar; vuelve a correr el script para reintentarlas")


# =====================================================
# 4) Resultados
# =====================================================
def mostrar_resultados(preguntas):
    # Recibe: las preguntas (para saber su categoría). Imprime los promedios en consola.
    print("\n📊 Promedio por estrategia (consulta de la sección 7.3):")
    print(f"{'estrategia':16} {'consultas':>9} {'faithfulness':>13} {'answer_rel.':>12} {'context_rec.':>13} {'ms':>7}")
    # SQL (db.metricas_por_estrategia): AVG de las métricas agrupado por estrategia
    for f in db.metricas_por_estrategia():
        print(f"{f['estrategia_chunking']:16} {f['consultas']:>9} {f['faithfulness']:>13} "
              f"{f['answer_relevancy']:>12} {f['context_recall']:>13} {f['tiempo_ms'] or '-':>7}")

    # Por tipo de pregunta (para revisar la hipótesis: semantic gana en las críticas)
    categoria_de = {p["texto"]: p["categoria"] for p in preguntas}
    # SQL: context_recall de cada consulta evaluada (evaluacion -> consulta -> pregunta)
    filas = db.consultar("""
        SELECT pr.texto, c.estrategia_chunking, e.context_recall
        FROM evaluacion AS e
        JOIN consulta AS c ON c.id_consulta = e.id_consulta
        JOIN pregunta AS pr ON pr.id_pregunta = c.id_pregunta
        WHERE pr.ground_truth IS NOT NULL;
    """)
    # Se agrupan los valores por (categoría, estrategia) para sacar el promedio en Python
    suma = {}
    for fila in filas:
        clave = (categoria_de.get(fila["texto"], "otra"), fila["estrategia_chunking"])
        suma.setdefault(clave, []).append(float(fila["context_recall"]))
    print("\n📊 context_recall promedio por tipo de pregunta:")
    for (categoria, estrategia), valores in sorted(suma.items()):
        print(f"   {categoria:18} {estrategia:16} {sum(valores) / len(valores):.3f}  ({len(valores)} consultas)")


def borrar_juez(cursor, modelo):
    """Borra las evaluaciones que hizo un juez (según data/experimento_jueces.json),
    para que se vuelvan a calificar con otro juez."""
    # Recibe: el cursor y el nombre del modelo juez.
    jueces = leer_jueces()
    ids = [int(id_consulta) for id_consulta, juez in jueces.items() if juez == modelo]
    if ids:
        # SQL: DELETE de las evaluaciones cuyo id_consulta está en la lista (= ANY)
        cursor.execute("DELETE FROM evaluacion WHERE id_consulta = ANY(%s);", (ids,))
        cursor.connection.commit()
        for id_consulta in ids:
            jueces.pop(str(id_consulta))
        ARCHIVO_JUECES.write_text(json.dumps(jueces), encoding="utf-8")
    print(f"🗑️  {len(ids)} evaluaciones hechas por {modelo} borradas; se vuelven a calificar")


def main():
    # Una conexión para todo; los argumentos (--solo-evaluar, etc.) deciden qué partes correr
    with db.conectar() as conexion, conexion.cursor() as cursor:
        if "--borrar-juez" in sys.argv:
            borrar_juez(cursor, sys.argv[sys.argv.index("--borrar-juez") + 1])
        preguntas = cargar_preguntas(cursor)
        pausado = False
        try:
            if "--solo-evaluar" not in sys.argv:
                correr_consultas(cursor, preguntas)
        except CupoAgotado as error:
            pausado = True
            print(f"\n⏸️  Se acabó el cupo diario de Groq para generar respuestas ({str(error)[:200]}).\n"
                  "   Se evalúa lo que ya está hecho.")
        try:
            if "--solo-consultas" not in sys.argv:
                evaluar(cursor)
        except CupoAgotado as error:
            pausado = True
            print(f"\n⏸️  Se acabó el cupo diario de todos los jueces ({str(error)[:200]}).")
        if pausado:
            print("   Lo hecho ya quedó guardado. Vuelve a correr este mismo comando mañana "
                  "y seguirá donde quedó.")
    mostrar_resultados(preguntas)
    print("\n🎉 Experimento terminado. Mira la página 'Experimento' de la app.")


if __name__ == "__main__":
    main()
