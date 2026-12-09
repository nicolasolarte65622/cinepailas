# =====================================================
# Cinepailas - imagen de Docker
# Es una "caja" con Python y todas las librerías ya instaladas,
# para que la app corra igual en cualquier computador.
# =====================================================

# Imagen base: Python 3.11 en versión liviana (slim)
FROM python:3.11-slim

# Carpeta de trabajo dentro del contenedor
WORKDIR /app

# Evita que Python guarde archivos .pyc y hace que los print salgan de inmediato
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# PyTorch (lo usan los modelos de IA) en su versión SOLO CPU:
# pesa ~200 MB en vez de ~2 GB de la versión con tarjeta gráfica (que no usamos).
# Va en una capa aparte para que Docker no lo vuelva a descargar si cambia requirements.txt
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu

# Primero se copian solo los requisitos: así Docker reutiliza esta capa
# y no reinstala todo cada vez que cambiamos el código
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Reglas de NLTK para separar oraciones (incluye español)
# (punkt_tab es lo que usa nltk.sent_tokenize en chunking.py)
RUN python -m nltk.downloader -d /usr/local/share/nltk_data punkt_tab

# Luego se copia el resto del código del proyecto
# (en docker-compose la carpeta además se monta en /app, así los cambios se ven sin reconstruir)
COPY . .

# Streamlit escucha en el puerto 8501
EXPOSE 8501

# Comando que arranca la app. 0.0.0.0 permite abrirla desde el navegador de Windows
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501"]
