FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    BOT_DATA_DIR=/data

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY assistant_bot/ ./assistant_bot/

# Google OAuth files and any JSON data live here, outside the image, so they
# survive rebuilds and updates.
VOLUME /data

CMD ["python", "-m", "assistant_bot"]
