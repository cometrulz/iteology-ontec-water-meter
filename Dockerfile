ARG BUILD_FROM=ghcr.io/hassio-addons/base-python:17.2.2
FROM ${BUILD_FROM}

RUN apk add --no-cache curl python3 py3-requests py3-beautifulsoup4 py3-flask

COPY run.sh /run.sh
COPY rootfs/app /app
RUN chmod a+x /run.sh

CMD [ "/run.sh" ]
