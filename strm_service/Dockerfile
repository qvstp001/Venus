FROM docker.io/library/python:3.14-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt
COPY pipeline.py web.py cloud.py offline.py automation.py media.py dav.py index.html console.js tools.js offline.js automation.js torrent.js console.css ./strm_service/
ENV PYTHONDONTWRITEBYTECODE=1
EXPOSE 8787
CMD ["python", "-m", "uvicorn", "strm_service.web:app", "--host", "0.0.0.0", "--port", "8787", "--no-access-log"]
