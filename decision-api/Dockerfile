FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY rules ./rules
COPY schema ./schema
ENV RULES_DIR=/app/rules DECISION_LOG_PATH=/data/decisions.jsonl
VOLUME /data
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/readyz')"
CMD ["uvicorn", "decision_api.app:app", "--host", "0.0.0.0", "--port", "8000"]
