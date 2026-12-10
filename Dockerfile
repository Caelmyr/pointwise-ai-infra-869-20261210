FROM python:3.11-slim
WORKDIR /opt/service
ENV PYTHONPATH=/opt/service/src PYTHONDONTWRITEBYTECODE=1
COPY src ./src
COPY fixtures ./fixtures
RUN mkdir -p /opt/service/var
CMD ["python3", "-m", "gaugefreight", "serve", "--host", "0.0.0.0"]
