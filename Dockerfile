FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY data/rate_card.json data/rate_card.json
COPY eval eval
RUN useradd -m runner && mkdir -p data/audit && chown -R runner /srv
USER runner
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
