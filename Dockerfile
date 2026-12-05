FROM python:3.13-alpine
WORKDIR /app
RUN mkdir /var/lib/qbit-explorer && chown 65534:65534 /var/lib/qbit-explorer
COPY api.py chain.py contract.py explorer.py ./
COPY web/ ./web/
USER 65534:65534
EXPOSE 8080
CMD ["python", "-B", "explorer.py", "--both-networks", "--port", "8080", "--bind", "0.0.0.0", "--data-dir", "/var/lib/qbit-explorer"]
