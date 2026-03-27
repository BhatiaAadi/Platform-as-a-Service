FROM python:3.11-slim

WORKDIR /app

# Install dependencies first (layer caching)
COPY Platform/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Copy platform source
COPY Platform/ ./Platform/

EXPOSE 8000

CMD ["python", "Platform/platform_service.py"]