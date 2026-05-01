FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY scrape.py web.py subscribers.py notify.py ./
EXPOSE 8080
CMD ["python", "web.py"]
