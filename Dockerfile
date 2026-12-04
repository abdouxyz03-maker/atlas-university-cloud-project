FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 5000

# Shell form is required so ${PORT} is expanded. Render injects PORT; Compose
# falls back to 5000.
CMD gunicorn --bind 0.0.0.0:${PORT:-5000} --workers 2 --access-logfile - app:app
