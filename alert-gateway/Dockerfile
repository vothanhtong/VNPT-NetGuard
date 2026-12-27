FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY migrations ./migrations
COPY routing.yaml .
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
# Đúng 1 process (KHÔNG thêm --workers): bộ đếm alarm storm, cache NOC và trạng thái
# "đang gửi" nằm trong RAM; SQLite chỉ nên có một tiến trình ghi.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
