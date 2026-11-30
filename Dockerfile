FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV CLIPCUT_HOSTED=1 PYTHONUNBUFFERED=1
# One worker on purpose: download jobs are kept in memory, so every request
# must hit the same process. Threads handle several users at once.
CMD gunicorn -w 1 --threads 8 --timeout 600 -b 0.0.0.0:${PORT:-10000} app:app
