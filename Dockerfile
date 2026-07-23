FROM python:3.12-slim

RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

RUN useradd -m -u 1000 user

WORKDIR /app

COPY pyproject.toml .
RUN pip install --no-cache-dir .

COPY --chown=user . .

RUN mkdir -p /app/outputs && chown user:user /app/outputs

RUN mkdir -p /home/user/.cache && chown user:user /home/user/.cache

USER user

EXPOSE 7860

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "7860"]
