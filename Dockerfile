FROM python:3.11-slim

# Install system dependencies including mitmproxy
RUN apt-get update && apt-get install -y \
    mitmproxy \
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Copy and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Create required directories
RUN mkdir -p /app/flows /app/logs /root/.mitmproxy /app/staticfiles

# Collect static files
RUN python manage.py collectstatic --noinput

# Expose ports (8000 for Django, 8001-8020 for mitmproxy)
EXPOSE 8000 8001 8002 8003 8004 8005 8006 8007 8008 8009 8010 \
       8011 8012 8013 8014 8015 8016 8017 8018 8019 8020

# Run Django development server (for production, use gunicorn or daphne)
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]