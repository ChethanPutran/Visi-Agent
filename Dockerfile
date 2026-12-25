# The API only. Run the page on your machine: .venv/bin/python frontend/app.py
FROM python:3.11-slim

# ffmpeg reads the sound and pictures of videos
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# The CPU build of torch is far smaller than the default one, which brings the GPU libraries
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu

COPY pyproject.toml ./
COPY src ./src
COPY main.py ./
RUN pip install --no-cache-dir .

# Listen inside the container. Publish the port to 127.0.0.1 only: there is no login
ENV APP_HOST=0.0.0.0
EXPOSE 8000

CMD ["python", "main.py"]
