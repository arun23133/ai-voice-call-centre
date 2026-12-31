FROM python:3.12-slim
WORKDIR /app
COPY voice_call_centre ./voice_call_centre
COPY pyproject.toml README.md ./
# Local/demo use only: the API has no authentication. Do not publish this
# port on an untrusted network.
ENV CALL_CENTRE_HOST=0.0.0.0 CALL_CENTRE_PORT=8775 CALL_CENTRE_DATA=/data/call-centre.json
RUN mkdir -p /data && useradd --system --no-create-home appuser \
    && chown -R appuser /app /data
USER appuser
VOLUME ["/data"]
EXPOSE 8775
HEALTHCHECK --interval=30s --timeout=3s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8775/health', timeout=2)"
CMD ["python","-m","voice_call_centre","serve","--seed-demo"]
