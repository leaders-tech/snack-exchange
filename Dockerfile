FROM python:3.12-slim
WORKDIR /app
COPY server.py index.html app.js style.css ./
# The platform requires a non-root user; /data must be writable by it.
RUN useradd --create-home app && mkdir /data && chown app /data
USER app
ENV PORT=8080 DB_PATH=/data/snacks3.sqlite3
EXPOSE 8080
CMD ["python", "server.py"]
