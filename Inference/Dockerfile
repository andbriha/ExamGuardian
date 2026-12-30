# Use a lightweight official Python image
FROM python:3.11-slim

# Set the working directory inside the container
WORKDIR /app

# Install system dependencies required for OpenCV and AI model processing
RUN apt-get update && apt-get install -y \
    libgl1 \
    libglib2.0-0 \
    libegl1 \
    libgles2 \
    gcc \
    g++ \
    make \
    && rm -rf /var/lib/apt/lists/*

# Copy only the requirements file first to leverage Docker layer caching
COPY requirements.txt requirements.lock ./

# Keep the locked versions and change only the PyTorch wheel variant.
ARG TORCH_BACKEND=cpu
RUN case "$TORCH_BACKEND" in cpu|cu126) ;; *) echo "Unsupported TORCH_BACKEND"; exit 1 ;; esac && \
    sed -i -E "/^(torch|torchvision)==/s/[+]cpu/+$TORCH_BACKEND/" requirements.lock && \
    grep -E '^(torch|torchvision)==' requirements.lock > /tmp/torch.txt && \
    pip install --no-cache-dir -r /tmp/torch.txt --index-url "https://download.pytorch.org/whl/$TORCH_BACKEND" && \
    pip install --no-cache-dir -r requirements.lock

COPY download_vad_model.py ./
RUN python download_vad_model.py
COPY download_motion_models.py ./
RUN python download_motion_models.py

# Copy the rest of the inference source code
COPY . .
RUN python download_speech_model.py
RUN python download_phoneme_model.py

# Expose the port that FastAPI will listen on
EXPOSE 8000

# Match Core's runtime UID on the shared evidence volume. Existing deployments
# must migrate volume ownership before switching to these images.
RUN groupadd --gid 1654 app && useradd --uid 1654 --gid 1654 --create-home app && \
    mkdir -p /app/state /app/images /home/app/.deepface && chown -R app:app /app /home/app
ENV HOME=/home/app
USER app

# Start the FastAPI application using Uvicorn
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
