FROM python:3.10-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD python -m gunicorn --bind 0.0.0.0:$PORT --workers 1 --timeout 0 app:app
