FROM python:3.11-slim

WORKDIR /app
RUN pip install --no-cache-dir \
    aiohttp==3.13.5 asyncpg==0.31.0 openai==2.30.0 pydantic==2.12.5 \
    && mkdir -p /app/app && touch /app/app/__init__.py
COPY . /app/app/mobile/
ENV PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
CMD ["python", "-m", "app.mobile.main"]
