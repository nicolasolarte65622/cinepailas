-- =====================================================
-- Cinepailas - Esquema SQL (PostgreSQL + pgvector)
-- Entrega final (versión corregida de la Entrega 1)
-- Se ejecuta sobre una base de datos vacía (Neon)
-- =====================================================

-- Activa pgvector: agrega el tipo VECTOR(n) y el operador <=> (distancia coseno)
CREATE EXTENSION IF NOT EXISTS vector;

-- Glosario rápido:
--   SERIAL PRIMARY KEY = id numérico que PostgreSQL genera solo (1, 2, 3...) y no se repite
--   NOT NULL = el dato es obligatorio
--   UNIQUE = el valor no se puede repetir en la tabla
--   CHECK (...) = regla que cada fila debe cumplir o el INSERT falla
--   REFERENCES tabla(col) = llave foránea (FK): el valor debe existir en esa otra tabla
--   ON DELETE CASCADE = si se borra el padre, se borran también estas filas hijas
-- ---------- Tablas sin dependencias ----------

-- USUARIO: clientes que compran y reseñan, y personal de taquilla que registra las ventas.
-- rol solo puede ser 'cliente' o 'taquilla' (CHECK); el correo no se repite (UNIQUE).
-- UNIQUE (id_usuario, rol) permite que Boleta valide el rol con una FK compuesta
CREATE TABLE usuario (
    id_usuario SERIAL PRIMARY KEY,
    nombre     VARCHAR(100) NOT NULL,
    correo     VARCHAR(100) NOT NULL UNIQUE,
    rol        VARCHAR(10)  NOT NULL CHECK (rol IN ('cliente', 'taquilla')),
    UNIQUE (id_usuario, rol)
);

-- CLASIFICACION: catálogo de edades (Todo público, +7, +12, +15, +18).
-- Sirve para el filtro "para niños / familia" del asistente (edad_minima <= X).
CREATE TABLE clasificacion (
    id_clasificacion SERIAL PRIMARY KEY,
    nombre           VARCHAR(30) NOT NULL UNIQUE,
    edad_minima      INT NOT NULL CHECK (edad_minima >= 0)
);

-- DIRECTOR: quién dirigió cada película (una película tiene un director: relación 1 a N).
CREATE TABLE director (
    id_director  SERIAL PRIMARY KEY,
    nombre       VARCHAR(100) NOT NULL,
    nacionalidad VARCHAR(50)
);

-- GENERO: catálogo de géneros (Comedia, Terror...). Se usa en los filtros.
CREATE TABLE genero (
    id_genero SERIAL PRIMARY KEY,
    nombre    VARCHAR(50) NOT NULL UNIQUE
);

-- ACTOR: actores del reparto (se unen con las películas por pelicula_actor).
CREATE TABLE actor (
    id_actor     SERIAL PRIMARY KEY,
    nombre       VARCHAR(100) NOT NULL,
    nacionalidad VARCHAR(50)
);

-- SALA: las salas del cine.
-- La capacidad de la sala ya no se guarda: es el número de asientos que tiene
CREATE TABLE sala (
    id_sala SERIAL PRIMARY KEY,
    nombre  VARCHAR(50) NOT NULL UNIQUE
);

-- ASIENTO: permite el mapa de asientos y que una boleta sea un puesto concreto.
-- NUEVO: cada asiento físico de una sala (fila + número)
CREATE TABLE asiento (
    id_asiento SERIAL PRIMARY KEY,
    id_sala    INT NOT NULL REFERENCES sala(id_sala),
    fila       CHAR(1) NOT NULL,
    numero     INT NOT NULL CHECK (numero > 0),
    UNIQUE (id_sala, fila, numero),   -- no se repite un puesto en la misma sala
    UNIQUE (id_asiento, id_sala)      -- para que Boleta valide que el asiento es de la sala de la función
);

-- METODO_PAGO: catálogo (Efectivo, Nequi, tarjeta...) usado en cada boleta.
CREATE TABLE metodo_pago (
    id_metodo_pago SERIAL PRIMARY KEY,
    nombre         VARCHAR(30) NOT NULL UNIQUE
);

-- PREGUNTA: el texto de lo que se preguntó (una pregunta puede tener muchas consultas).
-- NUEVO: preguntas que se le hacen al asistente.
-- Las preguntas del experimento tienen ground_truth (respuesta correcta escrita por el grupo);
-- las preguntas libres de los usuarios lo dejan en NULL.
CREATE TABLE pregunta (
    id_pregunta  SERIAL PRIMARY KEY,
    texto        TEXT NOT NULL,
    ground_truth TEXT
);

-- ---------- Películas ----------

-- PELICULA: tabla central. Cada película tiene UNA clasificación y UN director (FK obligatorias).
CREATE TABLE pelicula (
    id_pelicula      SERIAL PRIMARY KEY,
    titulo           VARCHAR(200) NOT NULL,
    idioma           VARCHAR(30)  NOT NULL,
    fecha_estreno    DATE NOT NULL,
    duracion_min     INT NOT NULL CHECK (duracion_min > 0),
    id_clasificacion INT NOT NULL REFERENCES clasificacion(id_clasificacion),
    id_director      INT NOT NULL REFERENCES director(id_director)
);

-- PELICULA_GENERO: una película tiene varios géneros y un género varias películas.
-- La llave primaria es la pareja (id_pelicula, id_genero): no se repite la misma pareja.
-- Tablas intermedias (relaciones N a M)
CREATE TABLE pelicula_genero (
    id_pelicula INT NOT NULL REFERENCES pelicula(id_pelicula),
    id_genero   INT NOT NULL REFERENCES genero(id_genero),
    PRIMARY KEY (id_pelicula, id_genero)
);

-- PELICULA_ACTOR: igual que la anterior, pero con actores (reparto).
CREATE TABLE pelicula_actor (
    id_pelicula INT NOT NULL REFERENCES pelicula(id_pelicula),
    id_actor    INT NOT NULL REFERENCES actor(id_actor),
    PRIMARY KEY (id_pelicula, id_actor)
);

-- IMAGEN: URL del afiche de la película (lo que CLIP convierte en vector).
-- Un afiche por película (UNIQUE = relación 1 a 1)
CREATE TABLE imagen (
    id_imagen   SERIAL PRIMARY KEY,
    id_pelicula INT NOT NULL UNIQUE REFERENCES pelicula(id_pelicula),
    url_imagen  TEXT NOT NULL
);

-- DOCUMENTO: todos los textos que usa el RAG. tipo dice qué es cada uno.
-- El CHECK final obliga a que las reseñas tengan cliente y calificación,
-- y a que sinopsis y críticas NO los tengan.
-- Sinopsis, reseñas y (NUEVO) críticas extensas
-- id_usuario y calificacion solo se llenan en las reseñas
CREATE TABLE documento (
    id_documento SERIAL PRIMARY KEY,
    id_pelicula  INT NOT NULL REFERENCES pelicula(id_pelicula),
    id_usuario   INT REFERENCES usuario(id_usuario),
    tipo         VARCHAR(10) NOT NULL CHECK (tipo IN ('sinopsis', 'resena', 'critica')),
    texto        TEXT NOT NULL,
    calificacion INT CHECK (calificacion BETWEEN 1 AND 5),
    fuente       VARCHAR(100),   -- de dónde salió el texto (TMDB, Wikipedia, blog de crítica, etc.)
    fecha        DATE NOT NULL,
    CHECK (
        (tipo IN ('sinopsis', 'critica') AND id_usuario IS NULL AND calificacion IS NULL) OR
        (tipo = 'resena' AND id_usuario IS NOT NULL AND calificacion IS NOT NULL)
    )
);

-- ---------- Funciones y boletas ----------

-- FUNCION: una proyección de una película en una sala a una fecha y hora, con su precio.
-- Es la base del RF-08 (solo recomendar películas con funciones y puestos libres).
CREATE TABLE funcion (
    id_funcion  SERIAL PRIMARY KEY,
    id_pelicula INT NOT NULL REFERENCES pelicula(id_pelicula),
    id_sala     INT NOT NULL REFERENCES sala(id_sala),
    fecha_hora  TIMESTAMP NOT NULL,
    precio      NUMERIC(10,2) NOT NULL CHECK (precio > 0),
    UNIQUE (id_sala, fecha_hora),   -- no hay dos funciones en la misma sala a la misma hora
    UNIQUE (id_funcion, id_sala)    -- para que Boleta valide la sala con una FK compuesta
);

-- BOLETA: cada venta de un asiento para una función (RF-07).
-- valor = precio pagado en ese momento (se guarda aparte por si el precio de la función cambia).
-- CORREGIDO: la boleta ahora tiene asiento y valida los roles.
--  * UNIQUE (id_funcion, id_asiento): un puesto no se vende dos veces en la misma función.
--  * Como solo hay boletas para asientos que existen, no se pueden vender más boletas
--    que asientos tiene la sala (control de capacidad).
--  * FK (id_asiento, id_sala) y (id_funcion, id_sala): el asiento es de la misma sala de la función.
--  * FK (id_usuario_cliente, rol_cliente): el comprador tiene que ser un usuario con rol 'cliente';
--    lo mismo para taquilla. Se hace con FK compuestas, sin triggers.
CREATE TABLE boleta (
    id_boleta           SERIAL PRIMARY KEY,
    id_funcion          INT NOT NULL,
    id_sala             INT NOT NULL,
    id_asiento          INT NOT NULL,
    id_usuario_cliente  INT NOT NULL,
    rol_cliente         VARCHAR(10) NOT NULL DEFAULT 'cliente'  CHECK (rol_cliente = 'cliente'),
    id_usuario_taquilla INT NOT NULL,
    rol_taquilla        VARCHAR(10) NOT NULL DEFAULT 'taquilla' CHECK (rol_taquilla = 'taquilla'),
    id_metodo_pago      INT NOT NULL REFERENCES metodo_pago(id_metodo_pago),
    fecha_compra        TIMESTAMP NOT NULL,
    valor               NUMERIC(10,2) NOT NULL CHECK (valor > 0),
    FOREIGN KEY (id_funcion, id_sala)               REFERENCES funcion(id_funcion, id_sala),
    FOREIGN KEY (id_asiento, id_sala)               REFERENCES asiento(id_asiento, id_sala),
    FOREIGN KEY (id_usuario_cliente, rol_cliente)   REFERENCES usuario(id_usuario, rol),
    FOREIGN KEY (id_usuario_taquilla, rol_taquilla) REFERENCES usuario(id_usuario, rol),
    UNIQUE (id_funcion, id_asiento)
);

-- =====================================================
-- Tablas vectoriales de los documentos y las imágenes
-- =====================================================

-- EMBEDDINGS_TEXTO: el texto del chunk y su vector de 384 números.
-- UNIQUE (documento, estrategia, chunk_id): no se repite el mismo pedazo.
-- ON DELETE CASCADE: si se borra un documento, se borran sus chunks.
-- Entidad Chunk: cada fragmento de un documento, según la estrategia de chunking.
-- CORREGIDO: modelo multilingüe (el corpus está en español), también de 384 dimensiones.
CREATE TABLE embeddings_texto (
    id_embedding        SERIAL PRIMARY KEY,
    id_documento        INT NOT NULL REFERENCES documento(id_documento) ON DELETE CASCADE,
    chunk_id            INT NOT NULL CHECK (chunk_id >= 0),   -- orden del chunk dentro del documento
    estrategia_chunking VARCHAR(20) NOT NULL
        CHECK (estrategia_chunking IN ('fixed-size', 'sentence-aware', 'semantic')),
    chunk_texto         TEXT NOT NULL,
    vector_embedding    VECTOR(384) NOT NULL,
    modelo              VARCHAR(100) NOT NULL DEFAULT 'paraphrase-multilingual-MiniLM-L12-v2',
    UNIQUE (id_documento, estrategia_chunking, chunk_id)
);

-- EMBEDDINGS_IMAGEN: vector CLIP (512 números) de cada afiche. Sirve para buscar afiches
-- con una frase (texto -> imagen) o con otra imagen (imagen -> imagen).
CREATE TABLE embeddings_imagen (
    id_embedding     SERIAL PRIMARY KEY,
    id_imagen        INT NOT NULL REFERENCES imagen(id_imagen) ON DELETE CASCADE,
    vector_embedding VECTOR(512) NOT NULL,
    modelo           VARCHAR(100) NOT NULL DEFAULT 'clip-ViT-B-32'
);

-- ---------- Consultas del asistente ----------

-- CONSULTA: cada vez que se le pregunta algo al asistente (o se busca un afiche).
-- tipo_consulta: 'rag' (texto + LLM), 'vectorial' (afiches/CLIP), 'sql' (rankings), 'hibrida'.
-- CORREGIDO: cada consulta es una ejecución de una pregunta y guarda
-- la estrategia de chunking, el k usado y la respuesta generada por el LLM.
CREATE TABLE consulta (
    id_consulta         SERIAL PRIMARY KEY,
    id_usuario          INT REFERENCES usuario(id_usuario),   -- opcional: la consulta puede ser anónima
    id_pregunta         INT NOT NULL REFERENCES pregunta(id_pregunta),
    tipo_consulta       VARCHAR(20) NOT NULL
        CHECK (tipo_consulta IN ('sql', 'vectorial', 'hibrida', 'rag')),
    estrategia_chunking VARCHAR(20)
        CHECK (estrategia_chunking IN ('fixed-size', 'sentence-aware', 'semantic')),
    k                   INT CHECK (k > 0),   -- cuántos resultados se recuperan
    respuesta           TEXT,                -- respuesta del LLM (solo en las consultas RAG)
    fecha_hora          TIMESTAMP NOT NULL,
    -- una consulta RAG siempre dice con qué estrategia y con qué k se hizo
    CHECK (tipo_consulta <> 'rag' OR (estrategia_chunking IS NOT NULL AND k IS NOT NULL))
);

-- QUERY_EMBEDDINGS: relación 1 a 1 con consulta (id_consulta UNIQUE).
-- NUEVO: vector de la pregunta, para poder auditar y repetir la búsqueda.
-- vector_texto: MiniLM multilingüe (384) para buscar en embeddings_texto.
-- vector_clip: codificador de texto de CLIP (512) para buscar en embeddings_imagen.
CREATE TABLE query_embeddings (
    id_query_embedding SERIAL PRIMARY KEY,
    id_consulta        INT NOT NULL UNIQUE REFERENCES consulta(id_consulta) ON DELETE CASCADE,
    vector_texto       VECTOR(384),
    vector_clip        VECTOR(512),
    CHECK (vector_texto IS NOT NULL OR vector_clip IS NOT NULL)
);

-- RESULTADO: lo que devolvió cada consulta, en orden (posicion 1, 2, 3...) y con su similitud.
-- UNIQUE (id_consulta, posicion): no hay dos resultados en la misma posición.
-- CORREGIDO: cada resultado es un CHUNK (fila de embeddings_texto) O una imagen.
-- Así se sabe exactamente qué fragmento y con qué estrategia se recuperó.
CREATE TABLE resultado (
    id_resultado SERIAL PRIMARY KEY,
    id_consulta  INT NOT NULL REFERENCES consulta(id_consulta),
    id_embedding INT REFERENCES embeddings_texto(id_embedding),
    id_imagen    INT REFERENCES imagen(id_imagen),
    posicion     INT NOT NULL CHECK (posicion > 0),
    similitud    NUMERIC(6,5) NOT NULL CHECK (similitud BETWEEN -1 AND 1),
    CHECK (
        (id_embedding IS NOT NULL AND id_imagen IS NULL) OR
        (id_embedding IS NULL AND id_imagen IS NOT NULL)
    ),
    UNIQUE (id_consulta, posicion)
);

-- EVALUACION: una por consulta del experimento (relación 1 a 1, id_consulta UNIQUE).
-- Guarda las 3 métricas RAGAS con las que se comparan las estrategias de chunking.
-- CORREGIDO: métricas RAGAS (valores entre 0 y 1).
-- context_recall necesita el ground_truth de la pregunta.
CREATE TABLE evaluacion (
    id_evaluacion       SERIAL PRIMARY KEY,
    id_consulta         INT NOT NULL UNIQUE REFERENCES consulta(id_consulta),
    faithfulness        NUMERIC(4,3) NOT NULL CHECK (faithfulness BETWEEN 0 AND 1),
    answer_relevancy    NUMERIC(4,3) NOT NULL CHECK (answer_relevancy BETWEEN 0 AND 1),
    context_recall      NUMERIC(4,3) NOT NULL CHECK (context_recall BETWEEN 0 AND 1),
    tiempo_respuesta_ms INT CHECK (tiempo_respuesta_ms >= 0)   -- dato extra para el requerimiento de rendimiento
);

-- =====================================================
-- Índices vectoriales (distancia coseno)
-- =====================================================
-- HNSW es un índice de "vecinos más cercanos": hace que ORDER BY vector <=> X LIMIT k
-- sea rápido sin comparar contra todas las filas. vector_cosine_ops = usa distancia coseno.
CREATE INDEX ON embeddings_texto  USING hnsw (vector_embedding vector_cosine_ops);
CREATE INDEX ON embeddings_imagen USING hnsw (vector_embedding vector_cosine_ops);
