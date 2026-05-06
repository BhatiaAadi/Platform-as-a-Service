FROM python:3.11-slim

WORKDIR /app

COPY pyproject.toml ./pyproject.toml
COPY platform_sdk ./platform_sdk
RUN pip install --no-cache-dir -e .

COPY Platform/requirements.txt ./Platform/requirements.txt
RUN pip install --no-cache-dir -r Platform/requirements.txt

COPY Platform/ ./Platform/

EXPOSE 8000
ENV PORT=8000

CMD ["python", "-m", "Platform.daemons.master_supervisor"]
