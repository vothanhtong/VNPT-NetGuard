FROM python:3.12-slim
WORKDIR /srv
COPY server.py index.html ./
RUN useradd -r -u 10001 sim
USER sim
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/health')"
CMD ["python", "-u", "server.py"]
