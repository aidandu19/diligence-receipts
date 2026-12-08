FROM python:3.12-slim
WORKDIR /app
COPY pyproject.toml ./
COPY receipts ./receipts
COPY data_room ./data_room
COPY evals ./evals
RUN pip install --no-cache-dir ".[api]"
# Claude backend: pass ANTHROPIC_API_KEY at run time. The baseline needs no key.
EXPOSE 8000
CMD ["uvicorn", "receipts.api:app", "--host", "0.0.0.0", "--port", "8000"]
