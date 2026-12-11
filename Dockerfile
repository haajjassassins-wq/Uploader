FROM python:3.10-slim

# Set working directory
WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the code
COPY . .

# Hugging Face runs containers as non-root (UID 1000). 
# We grant full read/write permissions to /app to avoid any Permission Denied issues.
RUN chmod -R 777 /app

# Set environment variable to make sure logs are flushed immediately
ENV PYTHONUNBUFFERED=1

# Expose port (Hugging Face uses port 7860 by default)
EXPOSE 7860

# Command to run the application
CMD ["python", "main.py"]
