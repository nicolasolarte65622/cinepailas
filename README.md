# 🎬 Cinepailas

Sistema híbrido **relacional-vectorial** para RAG sobre un cine.
Proyecto de Bases de Datos Relacionales: Nicolás Olarte, Santiago Betancur y Estith Jakobo Álvarez Quintero.

- Los datos del cine (películas, funciones, salas, asientos y boletas) viven en **tablas relacionales**.
- Las sinopsis, las reseñas y las críticas largas viven como **embeddings** en la misma base: **PostgreSQL + pgvector en Neon**.
- Un **asistente con IA** responde preguntas en lenguaje natural ("una comedia para ver en familia esta noche") combinando búsqueda semántica con filtros SQL.
- **Aporte diferenciador (RF-08):** el asistente solo recomienda películas que se pueden ver de verdad, es decir, con una función próxima y asientos libres.

---

## Qué hay en la app (http://localhost:8501)

| Página | Qué hace | Requisito |
|---|---|---|
| 🤖 **Asistente IA** | Chat con RAG. Muestra la respuesta con citas [n], los chunks usados como fuentes, los afiches recomendados con su próxima función y el **SQL exacto** que se ejecutó. Permite elegir la estrategia de chunking y el k. | RF-02, RF-04, RF-05, RF-08 |
| 🎬 **Cartelera** | Afiches con filtros de género, clasificación, idioma, fecha de estreno y día de función. | RF-01 |
| 🎞️ **Detalle de película** | Sinopsis, ficha, reparto, funciones con su ocupación, reseñas (y formulario para escribir una nueva) y la crítica extensa. | RF-07 |
| 🎟️ **Comprar boleta** | Mapa de asientos (libres y ocupados) y registro de la venta en `boleta`. | RF-07 |
| 🖼️ **Buscar por afiche** | Tres búsquedas con CLIP en pestañas: **texto → imagen** (describes el afiche), **imagen → imagen** (subes una imagen y salen los afiches parecidos) e **imagen → texto** (subes una imagen y salen las sinopsis más cercanas). | RF-03 |
| 📊 **Experimento** | Métricas RAGAS por estrategia de chunking (tabla y gráfica), resultados por tipo de pregunta y las 30 preguntas con su ground_truth. | RF-06 |

Al final de cada página hay un botón **"🔍 Ver consultas SQL de esta página"** con el SQL que se ejecutó, con los valores ya puestos.

### Las 4 búsquedas multimodales

| Búsqueda | Dónde | Cómo funciona | Qué se guarda |
|---|---|---|---|
| **Texto → texto** | 🤖 Asistente IA (`rag.responder`) | La pregunta se convierte en vector MiniLM (384) y se busca con `<=>` en `embeddings_texto`, junto con los filtros SQL (búsqueda híbrida). El LLM responde con esos chunks. | `consulta` tipo `rag`, `vector_texto`, los chunks en `resultado` |
| **Texto → imagen** | 🖼️ Buscar por afiche, pestaña 1 (`rag.buscar_afiches`) | La frase pasa por el lector de texto multilingüe de CLIP (512) y se busca con `<=>` en `embeddings_imagen`. | `consulta` tipo `vectorial`, `vector_clip` de la frase, los afiches en `resultado` |
| **Imagen → imagen** | 🖼️ Buscar por afiche, pestaña 2 (`rag.buscar_afiches_por_imagen`) | La imagen subida pasa por `clip-ViT-B-32` (el mismo modelo con el que se guardaron los afiches) y se busca con `<=>` en `embeddings_imagen`. | `consulta` tipo `vectorial`, `vector_clip` de la imagen, los afiches en `resultado` |
| **Imagen → texto** | 🖼️ Buscar por afiche, pestaña 3 (`rag.buscar_textos_por_imagen`) | La imagen se compara con los chunks de las sinopsis (estrategia sentence-aware, con el título delante) leídos por el lector de texto de CLIP. Se muestra la mejor sinopsis de cada película. | `consulta` tipo `vectorial` con estrategia `sentence-aware`, `vector_clip` de la imagen, los chunks en `resultado` (`id_embedding`) |

En las pestañas de imagen se puede subir un archivo o escoger un afiche del catálogo. Si se escoge uno del catálogo, en imagen → imagen el primer resultado es él mismo (similitud ≈ 1), lo que sirve para comprobar que funciona.

Cada pregunta al asistente queda guardada en `pregunta`, `consulta` (con su estrategia y su k), `query_embeddings` (el vector de la pregunta) y `resultado` (cada chunk recuperado, con su posición y su similitud).

---

## Tecnología

| Parte | Qué se usa |
|---|---|
| Base de datos | Neon (PostgreSQL 16 + pgvector 0.8). Esquema en `docs/schema.sql` (22 tablas), índices HNSW con distancia coseno |
| App | Streamlit 1.66 (Python 3.11), SQL escrito a mano con psycopg2 (sin ORM) |
| Embeddings de texto | `paraphrase-multilingual-MiniLM-L12-v2` (384 dimensiones, multilingüe) |
| Embeddings de afiches | CLIP `clip-ViT-B-32` (512 dimensiones) sobre los píxeles; `clip-ViT-B-32-multilingual-v1` para las descripciones en español |
| Chunking | fixed-size (128 tokens, overlap 16) · sentence-aware (3 oraciones, overlap 1, NLTK en español) · semantic (coseno ≥ 0.80, tope de 128 tokens) |
| LLM | Groq (gratis, compatible con OpenAI): `openai/gpt-oss-120b` para responder; `openai/gpt-oss-20b` como juez de RAGAS |
| Evaluación | RAGAS 0.4.4: faithfulness, answer_relevancy y context_recall |
| Entorno | Docker + docker compose |

---

## Cómo correrlo desde cero

### 0. Lo que se necesita

1. **Docker Desktop** instalado y abierto.
2. Una base de datos en **Neon** (gratis). Se copia la *connection string* desde Dashboard → Connect.
3. Una clave de **Groq** (gratis), en https://console.groq.com/keys.
4. Una clave de **TMDB** (gratis), en https://www.themoviedb.org → Configuración → API.

### 1. Descargar el proyecto y poner las claves

```powershell
git clone https://github.com/nicolasolarte65622/cinepailas.git
cd cinepailas
copy .env.example .env
```

Abre el archivo `.env` y llena `DATABASE_URL`, `LLM_API_KEY` y `TMDB_API_KEY`.
El `.env` **no se sube a GitHub** porque está en `.gitignore`.

### 2. Construir y arrancar el contenedor

```powershell
docker compose up -d --build
```

La primera vez tarda varios minutos, porque instala PyTorch, sentence-transformers, RAGAS, etc.

### 3. Crear las tablas y cargar los datos (en este orden)

```powershell
docker compose exec app python scripts/crear_tablas.py           # las 22 tablas de docs/schema.sql
docker compose exec app python scripts/cargar_peliculas.py       # 40 películas, sinopsis y afiches (TMDB)
docker compose exec app python scripts/cargar_criticas.py        # 40 críticas extensas (Wikipedia en español)
docker compose exec app python scripts/cargar_datos_ejemplo.py   # salas, asientos, usuarios, funciones, boletas, 200 reseñas
docker compose exec app python scripts/generar_embeddings.py     # chunks de las 3 estrategias + vectores CLIP
```

`generar_embeddings.py` descarga los modelos la primera vez (unos 1 GB). Quedan guardados en el volumen `modelos`.

### 4. Abrir la app

http://localhost:8501

### 5. Correr el experimento (Fase 6)

```powershell
docker compose exec app python scripts/experimento.py
```

El script hace lo siguiente:

1. Guarda las 30 preguntas de `docs/preguntas_experimento.json` en `pregunta`, con su `ground_truth`. Son 10 de sinopsis y reseñas, 10 de críticas y 10 híbridas.
2. Corre cada pregunta con las 3 estrategias y k = 5, lo que da **90 consultas**.
3. Las evalúa con **RAGAS** y guarda las métricas en `evaluacion`.

Tarda alrededor de 1 a 2 horas por los límites gratis de Groq (8.000 tokens por minuto y 200.000 por día por modelo). Si se interrumpe o se acaba el cupo diario, basta con volver a correrlo: sigue donde quedó.

Para dejarlo corriendo en segundo plano con un registro:

```powershell
docker compose exec -d app sh -c "python -u scripts/experimento.py > data/log_fase6.txt 2>&1"
Get-Content data\log_fase6.txt -Wait -Tail 20     # para ver cómo va (Ctrl+C solo deja de mirar)
```

### Resultados del experimento (90 de 90 consultas evaluadas)

| Estrategia | faithfulness | answer_relevancy | context_recall |
|---|---|---|---|
| fixed-size | 0,680 | **0,539** | **0,706** |
| sentence-aware | **0,685** | 0,532 | 0,672 |
| semantic | 0,622 | 0,500 | 0,683 |

context_recall por tipo de pregunta: en críticas extensas gana fixed-size (0,717), en sinopsis y reseñas gana sentence-aware (0,567) y en las preguntas híbridas gana semantic (0,917). Por eso el asistente usa semantic por defecto. La interpretación completa está en el informe final (`docs/E2_Relacionales_Olarte_Betancur_Alvarez.pdf`).

---

## Documentos de la entrega

| Archivo | Qué es |
|---|---|
| `docs/E2_Relacionales_Olarte_Betancur_Alvarez.pdf` / `.docx` | **Informe final** (máximo 12 páginas): arquitectura, resultados de las consultas híbridas y del experimento de chunking. |
| `docs/Anexo_documentacion_completa_Cinepailas.pdf` / `.docx` | Anexo: bitácora de correcciones de la Entrega 1, diseño completo (universo del discurso, ERD, 3FN), implementación, verificación y `schema.sql`. |
| `docs/Guia_estudio_Cinepailas.docx` | Guía de estudio del grupo para la sustentación. |

---

## Mantenimiento y comprobaciones

| Comando | Para qué |
|---|---|
| `docker compose exec app python scripts/cargar_datos_ejemplo.py --solo-funciones` | Renueva las funciones (10 días desde hoy). Hazlo si ya pasaron las fechas. |
| `docker compose exec app python scripts/auditoria.py` | Revisa todo el sistema (unas 200 comprobaciones) y deja el reporte en `data/auditoria.md`. |
| `docker compose exec app python scripts/probar_rag.py "tu pregunta"` | Prueba el asistente desde la consola. |
| `docker compose restart` | Reinicia la app (necesario después de cambiar `rag.py` o `db.py`). |
| `docker compose logs -f app` | Ver los mensajes de la app. |
| `docker compose down` | Apagar el contenedor. |

---

## Estructura del código

```
app.py              menú de páginas y SQL visible al pie de cada página
db.py               conexión a Neon y todas las consultas SQL de las páginas
rag.py              búsqueda híbrida, RF-08, rankings SQL, LLM, búsquedas con CLIP y guardado de cada consulta
chunking.py         las 3 estrategias de chunking
modelos.py          carga de los modelos MiniLM y CLIP
llm.py              llamada al LLM (Groq) con reintentos
estilos.py          estilo visual de cine (CSS)
pages/              una página de Streamlit por archivo
scripts/            creación de tablas, carga de datos, embeddings, experimento y auditoría
docs/               informe final (máx. 12 páginas), anexo con la documentación completa, schema.sql,
                    Entrega 1 corregida, revisión de la Entrega 1, ERD, guía de estudio y preguntas del experimento
```

---

## Decisiones y limitaciones conocidas (para la sustentación)

- **Groq en vez de gpt-4o-mini.** La Entrega 1 decía gpt-4o-mini. Se usó Groq porque es gratis. `llama-3.3-70b-versatile` fue retirado en agosto de 2026, así que se usa `openai/gpt-oss-120b`. El juez de RAGAS es un modelo distinto (`gpt-oss-20b`), por el cupo diario de Groq y para que el modelo no se califique a sí mismo. Las 3 estrategias de una misma pregunta siempre las califica el mismo juez.
- **En el experimento, los filtros de cada pregunta son fijos** (en el JSON) y no incluyen el RF-08. Las funciones cambian cada día, y el ground_truth no puede depender de la fecha en que se corre el experimento. El RF-08 se demuestra en vivo en el asistente.
- **Límite de 128 tokens.** El modelo multilingüe lee como máximo 128 tokens. Algunos chunks lo pasan: en fixed-size, por 1 token, porque el tokenizador no es exactamente reversible; en sentence-aware, cuando 3 oraciones de Wikipedia son largas; en semantic, cuando una sola oración es muy larga. En esos casos el modelo ignora lo que sobra. Es parte de lo que mide el experimento.
- **Imagen → texto sin tabla nueva.** `embeddings_texto` guarda vectores MiniLM de 384 y CLIP usa 512, así que no se pueden mezclar en la misma columna. Para no cambiar el esquema, los vectores CLIP de las sinopsis (unos pocos chunks, ~40 películas) se calculan en memoria la primera vez que se usa la pestaña y se reutilizan. La similitud es el producto punto de vectores normalizados, que es lo mismo que `1 - (a <=> b)`. El resultado sí queda en la base, con el `id_embedding` de cada chunk. Con más películas convendría una columna `VECTOR(512)` aparte.
- **Paddington 2** tiene una crítica de 529 palabras, porque Wikipedia en español no tiene más texto sobre ella. Las otras 39 tienen entre 800 y 1.500.
- **Las reseñas** las generó un LLM a partir de la sinopsis, con calificaciones del 1 al 5, así que muchas películas quedan con un promedio parecido.
