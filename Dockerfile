FROM python:3.12-slim
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --system --no-create-home app

COPY server.py pipeline.py ./
COPY core/ core/
COPY glossary/ glossary/
COPY intake/ intake/
COPY ledger/ ledger/
COPY render/ render/
COPY review/ review/
COPY rules/ rules/

USER app
EXPOSE 8000
CMD ["python", "server.py"]
