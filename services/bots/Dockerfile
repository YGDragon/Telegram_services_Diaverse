FROM python:3.11-slim

# Security: create non-root user
RUN useradd -m -u 10001 appuser

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY src /app/src
COPY data /app/data

ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app/src
ENV KB_SOURCE_PATH=/app/data/qa_kb.md

USER appuser

CMD ["python", "-m", "diaverse_mvp.bots.main"]
