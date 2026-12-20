FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    RETAIL_PULSE_DATA_DIR=/app/data

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY src ./src

# Run as an unprivileged user; /app/data is the (bind-)mounted data volume
RUN useradd --create-home --uid 1000 etl \
    && mkdir -p /app/data/raw /app/data/rejected /app/data/warehouse \
    && chown -R etl:etl /app
USER etl

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8501/_stcore/health', timeout=3)" || exit 1

# Default: serve the dashboard. Override the command to run the pipeline.
CMD ["streamlit", "run", "src/dashboard.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true", "--browser.gatherUsageStats=false"]
