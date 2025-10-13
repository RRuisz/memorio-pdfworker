FROM python:3.12-slim

# Unbuffered logs: sofortige Ausgabe in Docker
ENV PYTHONUNBUFFERED=1

WORKDIR /usr/src/app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Wichtig: -u sorgt für unbuffered stdout/stderr
CMD ["python", "-u", "worker.py"]
