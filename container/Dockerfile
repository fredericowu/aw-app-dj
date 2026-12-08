FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/fredericowu/aw-app-dj" \
      org.opencontainers.image.licenses="GPL-3.0-or-later"
COPY server.py /app/server.py
USER 65534
EXPOSE 8080
CMD ["python", "/app/server.py"]
